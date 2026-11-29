"""Adaptador de Aurora de la extracción posterior a la llamada (Nova).

Al revés que `aurora_checkin.py`, aquí la llamada ya está cerrada: no se exige
`ended_at IS NULL`. Lo que ata cada escritura a su llamada es el par
`call_id` + `connect_contact_id` y que sea de check-in. Todo SQL va parametrizado
y se puede repetir sin duplicar: los UNIQUE de la 0013 (`call_id, indicator_code`
y `call_id, kind`) y la clave de `callbot_checkin` (`call_id`). En los logs no
va nunca texto de la persona.
"""

import json
import logging
import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, StrictBool

from adapters.aurora import (
    ESQUEMA_CALLBOT,
    ClienteDataApi,
    param_texto,
    param_texto_o_nulo,
    param_uuid,
    validar,
)
from core.errores import DatosInvalidos, ErrorBaseDatos
from core.extraccion import (
    TIPOS_ADMITIDOS,
    Indicador,
    ObservacionExtraida,
    ResultadoExtraccion,
)
from core.puertos_checkin import PROPOSITO_CHECKIN
from core.puertos_extraccion import LlamadaExtraccion
from core.riesgo import SenalRiesgo, TipoRiesgo
from core.tipos import PATRON_UUID

__all__ = [
    "ACCION_REVISION_TRANSCRIPCION",
    "VERSION_EXTRACCION",
    "AuroraExtraccion",
]

logger = logging.getLogger(__name__)

# `question_version` de lo que escribe la extracción de Nova.
VERSION_EXTRACCION = "nova-v1"
# `action_taken` de una señal detectada sobre la transcripción: aún no se ha
# hecho nada con ella (el escalado lo conecta otra rama).
ACCION_REVISION_TRANSCRIPCION = "transcript_review"

_UUID = re.compile(PATRON_UUID)
_UNA_FILA = 1
_NINGUNA_O_UNA = (0, _UNA_FILA)
_MENSAJE_LLAMADA = "La llamada no es un check-in de ese contacto."
_MENSAJE_RESPUESTA = "Respuesta inesperada de la base de datos."
_MENSAJE_IDENTIFICADOR = "El identificador de la llamada no es válido."

_TIPOS_SQL = ", ".join(f"'{t}'" for t in TIPOS_ADMITIDOS)
# La llamada de check-in de ese contacto, cerrada o no. Con alias `c.`.
_DE_LA_LLAMADA_C = (
    f"c.id = :call_id AND c.connect_contact_id = :contacto_id "
    f"AND c.purpose = '{PROPOSITO_CHECKIN}'"
)

SQL_LLAMADA = (
    f"SELECT c.id AS call_id FROM {ESQUEMA_CALLBOT}.callbot_call c "
    f"WHERE c.connect_contact_id = :contacto_id AND c.purpose = '{PROPOSITO_CHECKIN}'"
)
# `allowed_values` sale como texto JSON: la Data API no entrega arrays de forma
# fiable en formato JSON.
SQL_CATALOGO = (
    "SELECT i.code, i.description, i.value_type, "
    "CAST(array_to_json(i.allowed_values) AS text) AS allowed_values "
    f"FROM {ESQUEMA_CALLBOT}.callbot_indicator i "
    f"WHERE i.active AND i.value_type IN ({_TIPOS_SQL}) ORDER BY i.code"
)
# La extracción está completa si la ficha tiene `summary` (se escribe la última).
SQL_YA_EXTRAIDA = (
    "SELECT EXISTS (SELECT 1 "
    f"FROM {ESQUEMA_CALLBOT}.callbot_checkin k "
    "WHERE k.call_id = :call_id AND k.summary IS NOT NULL) AS ya"
)
SQL_TRANSCRIPCION = (
    f"UPDATE {ESQUEMA_CALLBOT}.callbot_call SET transcript_s3_key = :clave "
    f"WHERE id = :call_id AND connect_contact_id = :contacto_id "
    f"AND purpose = '{PROPOSITO_CHECKIN}'"
)
# Una señal por tipo y llamada.
SQL_RIESGO = (
    f"INSERT INTO {ESQUEMA_CALLBOT}.callbot_risk_signal (call_id, person_id, kind, "
    "verbatim, action_taken) "
    "SELECT c.id, c.person_id, :kind, :verbatim, :action_taken "
    f"FROM {ESQUEMA_CALLBOT}.callbot_call c "
    f"WHERE {_DE_LA_LLAMADA_C} "
    "AND NOT EXISTS (SELECT 1 "
    f"FROM {ESQUEMA_CALLBOT}.callbot_risk_signal r "
    "WHERE r.call_id = c.id AND r.kind = :kind)"
)
# Crea la ficha o, si ya existe, la completa: 1 fila = llamada de ese contacto.
SQL_FICHA = (
    f"INSERT INTO {ESQUEMA_CALLBOT}.callbot_checkin (call_id, person_id, summary, "
    "explanation, follow_up_topics) "
    "SELECT c.id, c.person_id, :summary, CAST(:explanation AS jsonb), "
    "ARRAY(SELECT jsonb_array_elements_text(CAST(:temas AS jsonb))) "
    f"FROM {ESQUEMA_CALLBOT}.callbot_call c "
    f"WHERE {_DE_LA_LLAMADA_C} "
    "ON CONFLICT (call_id) DO UPDATE SET summary = EXCLUDED.summary, "
    "explanation = EXCLUDED.explanation, "
    "follow_up_topics = EXCLUDED.follow_up_topics, updated_at = now()"
)
# Una observación por indicador y llamada: repetir no duplica.
SQL_OBSERVACION = (
    f"INSERT INTO {ESQUEMA_CALLBOT}.callbot_observation (person_id, indicator_code, "
    "observed_at, value_code, value_text, verbatim, source, question_version, "
    "call_id) "
    "SELECT c.person_id, :indicator_code, now(), CAST(:value_code AS text), "
    "CAST(:value_text AS text), :verbatim, 'self_reported', :question_version, "
    "c.id "
    f"FROM {ESQUEMA_CALLBOT}.callbot_call c "
    f"WHERE {_DE_LA_LLAMADA_C} "
    "AND NOT EXISTS (SELECT 1 "
    f"FROM {ESQUEMA_CALLBOT}.callbot_observation o "
    "WHERE o.call_id = c.id AND o.indicator_code = :indicator_code)"
)


class _FilaLlamada(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    call_id: str = Field(pattern=PATRON_UUID)


class _FilaYa(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    ya: StrictBool


class _FilaIndicador(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    code: str
    description: str
    value_type: str
    allowed_values: str | None = None


def _param_json(nombre: str, valor: object) -> dict[str, Any]:
    return {
        "name": nombre,
        "typeHint": "JSON",
        "value": {"stringValue": json.dumps(valor, ensure_ascii=False)},
    }


def _valores_permitidos(crudo: str | None) -> tuple[str, ...]:
    if crudo is None:
        return ()
    try:
        valores = json.loads(crudo)
    except ValueError:
        raise DatosInvalidos(_MENSAJE_RESPUESTA) from None
    if not isinstance(valores, list) or not all(isinstance(v, str) for v in valores):
        raise DatosInvalidos(_MENSAJE_RESPUESTA)
    return tuple(valores)


class AuroraExtraccion(ClienteDataApi):
    """Implementa `RepositorioExtraccion` sobre la Data API."""

    def llamada_por_contacto(self, contacto_id: str) -> LlamadaExtraccion | None:
        """La llamada de check-in de ese contacto, o `None` si no existe."""
        if not _UUID.fullmatch(contacto_id):
            return None
        filas = self._leer(SQL_LLAMADA, [param_texto("contacto_id", contacto_id)])
        if not filas:
            return None
        if len(filas) > 1:
            raise DatosInvalidos(_MENSAJE_RESPUESTA)
        return LlamadaExtraccion(validar(_FilaLlamada, filas[0]).call_id, contacto_id)

    def catalogo(self) -> tuple[Indicador, ...]:
        """Indicadores activos de tipo enum o texto."""
        filas = (validar(_FilaIndicador, f) for f in self._leer(SQL_CATALOGO, []))
        return tuple(
            Indicador(
                f.code,
                f.description,
                f.value_type,
                _valores_permitidos(f.allowed_values),
            )
            for f in filas
        )

    def ya_extraida(self, llamada: LlamadaExtraccion) -> bool:
        """Indica si la ficha de la llamada ya tiene el resumen de la extracción."""
        filas = self._leer(SQL_YA_EXTRAIDA, [param_uuid("call_id", llamada.call_id)])
        if len(filas) != 1:
            raise DatosInvalidos(_MENSAJE_RESPUESTA)
        return validar(_FilaYa, filas[0]).ya

    def guardar_transcripcion(self, llamada: LlamadaExtraccion, clave: str) -> None:
        """Guarda `transcript_s3_key` de la llamada."""
        parametros = [*_parametros(llamada), param_texto("clave", clave)]
        self._exigir_filas(SQL_TRANSCRIPCION, parametros, _UNA_FILA)

    def guardar_riesgo(
        self, llamada: LlamadaExtraccion, senales: tuple[SenalRiesgo, ...]
    ) -> None:
        """Inserta una señal por tipo; la autolesión, solo por tipo."""
        for senal in senales:
            frase = "" if senal.kind is TipoRiesgo.SELF_HARM else senal.verbatim
            parametros = [
                *_parametros(llamada),
                param_texto("kind", senal.kind.value),
                param_texto("verbatim", frase),
                param_texto("action_taken", ACCION_REVISION_TRANSCRIPCION),
            ]
            self._exigir_filas(SQL_RIESGO, parametros, *_NINGUNA_O_UNA)

    def guardar_extraccion(
        self,
        llamada: LlamadaExtraccion,
        resultado: ResultadoExtraccion,
        *,
        sin_frases: bool,
    ) -> None:
        """Escribe las observaciones y, la última, la ficha.

        La ficha con `summary` es la marca de «extracción completa» (ver
        `ya_extraida`): si algo falla antes, el reintento repite todo sin
        duplicar. Sin la frase si `sin_frases`.
        """
        parametros = _parametros(llamada)
        for observacion in resultado.observaciones:
            self._guardar_observacion(parametros, observacion, sin_frases)
        explicacion = (
            _param_json("explanation", {"texto": resultado.explicacion})
            if resultado.explicacion
            else {"name": "explanation", "value": {"isNull": True}}
        )
        ficha = [
            *parametros,
            param_texto("summary", resultado.resumen),
            explicacion,
            _param_json("temas", list(resultado.temas_seguimiento)),
        ]
        self._exigir_filas(SQL_FICHA, ficha, _UNA_FILA)

    def _guardar_observacion(
        self,
        llamada: list[dict[str, Any]],
        observacion: ObservacionExtraida,
        sin_frase: bool,
    ) -> None:
        parametros = [
            *llamada,
            param_texto("indicator_code", observacion.indicator_code),
            param_texto_o_nulo("value_code", observacion.value_code),
            param_texto_o_nulo("value_text", observacion.value_text),
            param_texto("verbatim", "" if sin_frase else observacion.verbatim),
            param_texto("question_version", VERSION_EXTRACCION),
        ]
        self._exigir_filas(SQL_OBSERVACION, parametros, *_NINGUNA_O_UNA)

    def _exigir_filas(
        self, sql: str, parametros: list[dict[str, Any]], *admitidas: int
    ) -> None:
        """Ejecuta la escritura y exige un número admitido de filas."""
        filas = self._escribir(sql, parametros)
        if filas == 0 and _UNA_FILA in admitidas and 0 not in admitidas:
            logger.warning("extraccion_llamada_no_encontrada")
            raise ErrorBaseDatos(_MENSAJE_LLAMADA)
        if filas not in admitidas:
            raise ErrorBaseDatos(_MENSAJE_RESPUESTA)


def _parametros(llamada: LlamadaExtraccion) -> list[dict[str, Any]]:
    if not _UUID.fullmatch(llamada.call_id) or not _UUID.fullmatch(llamada.contacto_id):
        raise DatosInvalidos(_MENSAJE_IDENTIFICADOR)
    return [
        param_uuid("call_id", llamada.call_id),
        param_texto("contacto_id", llamada.contacto_id),
    ]
