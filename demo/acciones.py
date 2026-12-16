"""Lógica del frontal de demo: lanza los dos hitos y lee su estado.

No importa Streamlit ni el código del callbot (en el contenedor solo está
`demo/`), así que se prueba con `Stubber` y un HTTP falso. Todo el SQL va con
parámetros de la Data API. Los errores que ve el usuario (`ErrorDemo`) no llevan
ARN, claves ni mensajes de la base.

Hito 1 (aviso urgente): crea una alerta nueva y llama a `POST {API}/avisos`.
Hito 2 (llamada de compañía): pone la hora de llamada de la persona en «ahora»,
deja a las demás personas de la demo en reposo, borra el check-in de hoy e
invoca el lanzador.
"""

import errno
import json
import logging
import re
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from datetime import time as hora_del_dia
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

import boto3
from botocore.config import Config as ConfigBoto
from botocore.exceptions import (
    BotoCoreError,
    ClientError,
    CredentialRetrievalError,
    NoCredentialsError,
    PartialCredentialsError,
    ProfileNotFound,
)
from personas import PERSONAS, Persona
from protocolos import PROPOSITOS_PROTOCOLO, PROTOCOLOS, Protocolo

__all__ = [
    "Config",
    "ConfigIncompleta",
    "Demo",
    "ErrorDemo",
    "EstadoLlamada",
    "EstadoProtocolo",
    "FichaNova",
    "TIPO_AUTOLESION",
    "ResultadoAviso",
    "ResultadoCompania",
    "Turno",
    "cargar_config",
    "crear_demo",
    "llamada_lanzada",
    "protocolo_terminado",
]

VARIABLES_OBLIGATORIAS = (
    "CALLBOT_API_URL",
    "CALLBOT_API_KEY",
    "DB_CLUSTER_ARN",
    "DB_SECRET_ARN",
    "DB_NAME",
    "LANZADOR_FUNCION",
    "AWS_REGION",
    "AWS_PROFILE",
)

TIPOS_ALERTA = ("sos", "fall")
ZONA_MADRID = ZoneInfo("Europe/Madrid")
# Misma franja por defecto que `core.lanzador` (un test lo comprueba): fuera de
# ella el lanzador no llama a nadie. Decisión 60: en el MVP son las 24 h; las
# variables `FRANJA_HORA_INICIO` y `FRANJA_HORA_FIN` (las mismas que lee el
# lanzador) la estrechan, por ejemplo a 09:00-20:45 en producción. Esta carpeta
# no importa `core/`, así que las reglas del valor se repiten aquí.
HORA_MINIMA = hora_del_dia(0, 0)
HORA_MAXIMA = hora_del_dia(23, 59)
_PATRON_HORA = re.compile(r"([01][0-9]|2[0-3]):[0-5][0-9]", re.ASCII)
logger = logging.getLogger(__name__)
# Reposo de las personas de la demo que no se han elegido: `call_time = NULL`.
# El lanzador solo lee y reserva perfiles con `call_time` (no es nulo), así que
# no las llama a ninguna hora, con cualquier franja (sin migraciones).
# Con la franja de 24 h del MVP (decisión 60) ya no sirve una hora «fuera de la
# franja». Margen del frontal alrededor de la medianoche: ver `_MARGEN_MEDIANOCHE`.
_MARGEN_MEDIANOCHE = (hora_del_dia(23, 45), hora_del_dia(0, 15))
TIMEOUT_HTTP = 10.0
ESPERAS_BASE_DESPIERTA = (5.0, 10.0, 15.0)
MENSAJE_SESION_CADUCADA = (
    "La sesión de AWS ha caducado: haz `aws sso login --profile vita-dev-callbot` "
    "y recarga la página."
)
# Fallos de botocore al llamar a AWS (incluye los de credenciales/SSO) y los
# del sistema de ficheros al guardar el token de SSO.
_ERRORES_AWS = (ClientError, BotoCoreError, OSError)
_ERRNO_SESION = (errno.EROFS, errno.EACCES)
FASES_SIN_RESULTADO = ("marcando", "en_curso", "sin_cerrar")
FASES_FINALES = ("terminada", "sin_respuesta", "fallida", "sin_cerrar")
_HTTPS = re.compile(r"^https://[^\s/]+")

_SQL_ALERTA = (
    "INSERT INTO callbot.callbot_open_alert "
    "(id, person_id, rule_id, severity, opened_at, explanation, detail) "
    "VALUES (CAST(:id AS uuid), CAST(:person_id AS uuid), 'watch_alarm', "
    "'critical', now(), CAST(:explanation AS jsonb), CAST(:detail AS jsonb))"
)
_SQL_ALERTA_PROTOCOLO = (
    "INSERT INTO callbot.callbot_open_alert "
    "(id, person_id, rule_id, severity, opened_at, explanation, detail) "
    "VALUES (CAST(:id AS uuid), CAST(:person_id AS uuid), :rule_id, :severity, "
    "now(), CAST(:explanation AS jsonb), CAST(:detail AS jsonb))"
)
# La hora sale de la base (no del portátil), un minuto antes para absorber el
# desfase; `GREATEST` evita caer por debajo del inicio de la franja (el
# lanzador la descartaría). La hora es un `time` ya validado.


def _sql_perfil_elegida(hora_minima: hora_del_dia) -> str:
    """Sentencia que deja a la persona elegida llamable ahora mismo."""
    return (
        "UPDATE callbot.callbot_profile SET call_time = GREATEST("
        "CAST(date_trunc('minute', now() AT TIME ZONE 'Europe/Madrid') "
        f"- interval '1 minute' AS time), TIME '{hora_minima:%H:%M}'), "
        "call_days = NULL, active = true, updated_at = now() "
        "WHERE person_id = CAST(:person_id AS uuid)"
    )


_SQL_PERFIL_ELEGIDA = _sql_perfil_elegida(HORA_MINIMA)
_SQL_REPOSO_ELEGIDA = (
    "UPDATE callbot.callbot_profile SET call_time = NULL, "
    "updated_at = now() WHERE person_id = CAST(:person_id AS uuid)"
)
_HOY_MADRID = (
    "CAST(requested_at AT TIME ZONE 'Europe/Madrid' AS date) = "
    "CAST(now() AT TIME ZONE 'Europe/Madrid' AS date)"
)
_CHECKINS_DE_HOY = (
    "SELECT id FROM callbot.callbot_call WHERE purpose = 'checkin' "
    f"AND {_HOY_MADRID} AND person_id = CAST(:person_id AS uuid)"
)
# Igual que `reiniciar-checkin-prueba.sql`: primero lo que cuelga de la llamada.
_SQL_BORRAR_CHECKIN = (
    *(
        f"DELETE FROM callbot.{tabla} WHERE call_id IN ({_CHECKINS_DE_HOY})"
        for tabla in ("callbot_observation", "callbot_risk_signal", "callbot_checkin")
    ),
    "DELETE FROM callbot.callbot_call WHERE purpose = 'checkin' "
    f"AND {_HOY_MADRID} AND person_id = CAST(:person_id AS uuid)",
)
# Una llamada sin `ended_at` pasado este tiempo se da por «sin cerrar»: el flujo
# de Connect pudo fallar antes de llegar a la Lambda y nadie la cerrará. Si se
# descolgó, cuenta desde `answered_at`, para no dar por cerrada una conversación
# que sigue en curso. La antigüedad se calcula en la base (`now()`, `answered_at`
# y `requested_at` son `timestamptz`), así que no depende de zonas horarias ni
# del reloj del portátil.
MINUTOS_SIN_CERRAR = 10
_CAMPOS_LLAMADA = (
    "id, outcome, error_code, answered_at, ended_at, acknowledged_at, "
    "(ended_at IS NULL AND COALESCE(answered_at, requested_at) < now() - "
    f"interval '{MINUTOS_SIN_CERRAR} minutes') AS sin_cerrar"
)
_COLUMNAS_LLAMADA = f"SELECT {_CAMPOS_LLAMADA} FROM callbot.callbot_call WHERE "
# El aviso al familiar y la llamada a la persona comparten `alert_id`: cada
# consulta filtra por `purpose` para no confundirlas.
_SQL_LLAMADA_ALERTA = (
    _COLUMNAS_LLAMADA
    + "alert_id = CAST(:alert_id AS uuid) AND purpose = 'alert_notice' "
    + "ORDER BY requested_at DESC LIMIT 1"
)
_PROPOSITOS_SQL = ", ".join(f"'{p}'" for p in PROPOSITOS_PROTOCOLO)
_SQL_LLAMADA_PROTOCOLO = (
    f"SELECT {_CAMPOS_LLAMADA}, purpose, protocol_exit, escalation, escalated_at, "
    "human_validation_required, emergency_recommended "
    "FROM callbot.callbot_call WHERE alert_id = CAST(:alert_id AS uuid) "
    f"AND purpose IN ({_PROPOSITOS_SQL}) ORDER BY requested_at DESC LIMIT 1"
)
_SQL_LLAMADA_HIJA = (
    _COLUMNAS_LLAMADA
    + "parent_call_id = CAST(:parent_call_id AS uuid) AND purpose = 'alert_notice' "
    + "ORDER BY requested_at DESC LIMIT 1"
)
_SQL_LLAMADA_CHECKIN = (
    _COLUMNAS_LLAMADA
    + "purpose = 'checkin' AND person_id = CAST(:person_id AS uuid) "
    + f"AND {_HOY_MADRID} ORDER BY requested_at DESC LIMIT 1"
)
_SQL_OBSERVACIONES = (
    "SELECT indicator_code, value_code, value_number, value_text, verbatim "
    "FROM callbot.callbot_observation WHERE call_id = CAST(:call_id AS uuid) "
    "ORDER BY created_at"
)
_SQL_SENALES = (
    "SELECT kind, verbatim, action_taken "
    "FROM callbot.callbot_risk_signal WHERE call_id = CAST(:call_id AS uuid) "
    "ORDER BY detected_at"
)
_SQL_RESUMEN = (
    "SELECT summary FROM callbot.callbot_checkin WHERE call_id = CAST(:call_id AS uuid)"
)

# Llamada de la conversación libre con Nova: lo guarda el procesado posterior.
VERSION_NOVA = "nova-v1"
ACCION_REVISION = "transcript_review"
TIPO_AUTOLESION = "self_harm"
ROL_MAYOR = "CUSTOMER"
MAX_BYTES_TRANSCRIPCION = 5_000_000
PREFIJO_CLAVE_TRANSCRIPCION = "Analysis/Voice/"


def _clave_valida(clave: object) -> bool:
    """Solo se lee de S3 lo que cuelga de Analysis/Voice/ y acaba en .json."""
    return (
        isinstance(clave, str)
        and clave.startswith(PREFIJO_CLAVE_TRANSCRIPCION)
        and clave.endswith(".json")
        and ".." not in clave
    )


_SQL_FICHA_NOVA = (
    "SELECT c.transcript_s3_key, k.summary, k.explanation, k.follow_up_topics, "
    "(EXISTS (SELECT 1 FROM callbot.callbot_observation o WHERE o.call_id = c.id "
    f"AND o.question_version = '{VERSION_NOVA}') "
    "OR EXISTS (SELECT 1 FROM callbot.callbot_risk_signal r WHERE r.call_id = c.id "
    f"AND r.action_taken = '{ACCION_REVISION}')) AS es_nova, "
    "EXISTS (SELECT 1 FROM callbot.callbot_risk_signal s WHERE s.call_id = c.id "
    f"AND s.kind = '{TIPO_AUTOLESION}') AS autolesion "
    "FROM callbot.callbot_call c LEFT JOIN callbot.callbot_checkin k "
    "ON k.call_id = c.id WHERE c.id = CAST(:call_id AS uuid)"
)

_EXPLICACION = {
    "sos": "El reloj ha enviado una alarma SOS (demo).",
    "fall": "El reloj ha detectado una caída (demo).",
}


class ErrorDemo(Exception):  # noqa: N818
    """Error que se puede enseñar tal cual: nunca lleva secretos ni ARN."""


class ConfigIncompleta(ErrorDemo):
    """Faltan variables de entorno al arrancar."""


@dataclass(frozen=True)
class Config:
    """Configuración leída del entorno; los secretos no salen en `repr`."""

    api_url: str = field(repr=False)
    api_key: str = field(repr=False)
    cluster_arn: str = field(repr=False)
    secret_arn: str = field(repr=False)
    db_name: str
    lanzador: str
    region: str
    profile: str
    # Opcional: sin él, la demo no enseña la transcripción de las llamadas Nova.
    bucket_transcripciones: str = ""
    hora_maxima: hora_del_dia = HORA_MAXIMA
    hora_minima: hora_del_dia = HORA_MINIMA


def _hora_de_entorno(
    entorno: Mapping[str, str], variable: str, defecto: hora_del_dia, aviso: str
) -> hora_del_dia:
    """Lee `HH:MM`; ausente, el valor por defecto; inválida, igual y con aviso."""
    texto = entorno.get(variable, "").strip()
    if not texto:
        return defecto
    if _PATRON_HORA.fullmatch(texto):
        return hora_del_dia(int(texto[:2]), int(texto[3:]))
    logger.warning(aviso)
    return defecto


def _franja(entorno: Mapping[str, str]) -> tuple[hora_del_dia, hora_del_dia]:
    """Inicio y fin de la franja; si no son coherentes, las 24 h del MVP."""
    inicio = _hora_de_entorno(
        entorno, "FRANJA_HORA_INICIO", HORA_MINIMA, "franja_hora_inicio_invalida"
    )
    fin = _hora_de_entorno(
        entorno, "FRANJA_HORA_FIN", HORA_MAXIMA, "franja_hora_fin_invalida"
    )
    if inicio >= fin:
        logger.warning("franja_horas_incoherentes")
        return HORA_MINIMA, HORA_MAXIMA
    return inicio, fin


def cargar_config(entorno: Mapping[str, str]) -> Config:
    """Lee la configuración; error claro si falta algo o la URL no es https."""
    valores = {n: entorno.get(n, "").strip() for n in VARIABLES_OBLIGATORIAS}
    faltan = [n for n, v in valores.items() if not v]
    if faltan:
        raise ConfigIncompleta(
            "Faltan variables de entorno (revisa demo/.env.local): " + ", ".join(faltan)
        )
    if not _HTTPS.match(valores["CALLBOT_API_URL"]):
        raise ConfigIncompleta("CALLBOT_API_URL debe empezar por https://")
    minima, maxima = _franja(entorno)
    return Config(
        api_url=valores["CALLBOT_API_URL"].rstrip("/"),
        api_key=valores["CALLBOT_API_KEY"],
        cluster_arn=valores["DB_CLUSTER_ARN"],
        secret_arn=valores["DB_SECRET_ARN"],
        db_name=valores["DB_NAME"],
        lanzador=valores["LANZADOR_FUNCION"],
        region=valores["AWS_REGION"],
        profile=valores["AWS_PROFILE"],
        bucket_transcripciones=entorno.get("TRANSCRIPCIONES_BUCKET", "").strip(),
        hora_maxima=maxima,
        hora_minima=minima,
    )


@dataclass(frozen=True)
class ResultadoAviso:
    """Resultado del hito 1: la alerta creada y la respuesta de la API."""

    alert_id: str
    estado_http: int


@dataclass(frozen=True)
class ResultadoCompania:
    """Resultado del hito 2; `lanzada` es False si no se pudo empezar."""

    lanzada: bool
    mensaje: str
    fuera_de_franja: bool = False


@dataclass(frozen=True)
class EstadoLlamada:
    """Última llamada de una persona o alerta, lista para enseñar."""

    call_id: str
    # marcando | en_curso | terminada | sin_respuesta | fallida | sin_cerrar
    fase: str
    reconocida: bool
    duracion_s: int | None
    codigo_error: str | None


@dataclass(frozen=True)
class EstadoProtocolo:
    """Llamada a la persona en un protocolo: estado, salida y aviso decidido."""

    llamada: EstadoLlamada
    proposito: str
    salida: str | None
    escalado: str | None
    escalado_ya: bool
    validacion_humana: bool
    emergencias: bool


@dataclass(frozen=True)
class FichaNova:
    """Lo que guarda la conversación libre con Nova tras colgar."""

    resumen: str | None
    explicacion: str | None
    temas: tuple[str, ...]
    clave_transcripcion: str | None
    # Falla cerrado: True salvo que la base diga expresamente que no hay.
    autolesion: bool = True


@dataclass(frozen=True)
class Turno:
    """Una intervención de la transcripción; `es_mayor` solo para CUSTOMER."""

    es_mayor: bool
    texto: str


def _json_o_valor(crudo: object) -> object:
    """La Data API puede devolver un jsonb ya decodificado o como texto."""
    if isinstance(crudo, str):
        try:
            return json.loads(crudo)
        except ValueError:
            return crudo
    return crudo


def _explicacion(crudo: object) -> str | None:
    valor = _json_o_valor(crudo)
    if isinstance(valor, dict):
        valor = valor.get("texto")
    return valor if isinstance(valor, str) and valor else None


def _temas(crudo: object) -> tuple[str, ...]:
    valor = _json_o_valor(crudo)
    if not isinstance(valor, list):
        return ()
    return tuple(t for t in valor if isinstance(t, str) and t)


def _turnos(documento: object) -> list[Turno]:
    """Turnos del JSON de Contact Lens; solo CUSTOMER cuenta como la persona mayor."""
    if not isinstance(documento, dict):
        raise ErrorDemo("La transcripción tiene un formato inesperado.")
    roles = {
        str(p.get("ParticipantId")): p.get("ParticipantRole")
        for p in documento.get("Participants") or []
        if isinstance(p, dict)
    }
    turnos = []
    for item in documento.get("Transcript") or []:
        if not isinstance(item, dict) or not item.get("Content"):
            continue
        participante = str(item.get("ParticipantId", ""))
        rol = item.get("ParticipantRole") or roles.get(participante) or participante
        turnos.append(Turno(rol == ROL_MAYOR, str(item["Content"])))
    return turnos


def _fase(fila: Mapping[str, Any]) -> str:
    """Traduce las columnas de `callbot_call` a una fase legible."""
    resultado = fila.get("outcome")
    if resultado == "failed" or fila.get("error_code"):
        return "fallida"
    if resultado in ("no_answer", "busy"):
        return "sin_respuesta"
    if resultado == "answered" or fila.get("ended_at"):
        return "terminada"
    if fila.get("sin_cerrar") is True:
        return "sin_cerrar"
    return "en_curso" if fila.get("answered_at") else "marcando"


def _segundos(inicio: object, fin: object) -> int | None:
    """Segundos entre dos marcas de la Data API (`AAAA-MM-DD HH:MM:SS[.ffff]`)."""
    if not isinstance(inicio, str) or not isinstance(fin, str):
        return None
    try:
        delta = datetime.fromisoformat(fin) - datetime.fromisoformat(inicio)
    except ValueError:
        return None
    return max(0, int(delta.total_seconds()))


def _ahora_madrid() -> datetime:
    return datetime.now(ZONA_MADRID)


def _protocolo(codigo: str) -> Protocolo:
    for protocolo in PROTOCOLOS:
        if protocolo.codigo == codigo:
            return protocolo
    raise ErrorDemo("Protocolo no válido.")


def _estado_de(filas: list[dict[str, Any]]) -> EstadoLlamada | None:
    """Primera fila de `callbot_call` convertida en estado para enseñar."""
    if not filas:
        return None
    fila = filas[0]
    return EstadoLlamada(
        call_id=str(fila.get("id", "")),
        fase=_fase(fila),
        reconocida=bool(fila.get("acknowledged_at")),
        duracion_s=_segundos(fila.get("answered_at"), fila.get("ended_at")),
        codigo_error=fila.get("error_code"),
    )


def _param(nombre: str, valor: str, *, uuid: bool = False) -> dict[str, Any]:
    parametro: dict[str, Any] = {"name": nombre, "value": {"stringValue": valor}}
    if uuid:
        parametro["typeHint"] = "UUID"
    return parametro


def _codigo(error: ClientError | BotoCoreError | OSError) -> str:
    if isinstance(error, ClientError):
        return str(error.response.get("Error", {}).get("Code", "ClientError"))
    return type(error).__name__


def _traducir_error(error: ClientError | BotoCoreError | OSError) -> ErrorDemo:
    """Mensaje seguro: solo el código del error, sin ARN ni texto de AWS.

    Un `OSError` de solo lectura o sin permisos (`EROFS`, `EACCES`) viene de
    botocore al guardar el token de SSO, así que se trata como sesión caducada.
    """
    codigo = _codigo(error)
    if (
        isinstance(error, NoCredentialsError | PartialCredentialsError)
        or isinstance(error, CredentialRetrievalError)
        or (isinstance(error, OSError) and error.errno in _ERRNO_SESION)
        or "Token" in codigo
        or "SSO" in codigo
        or codigo == "UnrecognizedClientException"
    ):
        return ErrorDemo(MENSAJE_SESION_CADUCADA)
    if codigo == "AccessDeniedException":
        return ErrorDemo("AWS ha denegado el permiso necesario (AccessDenied).")
    return ErrorDemo(f"Ha fallado una llamada a AWS (código {codigo}).")


def _interpretar_resumen(resumen: object) -> ResultadoCompania:
    """Convierte el resumen del lanzador (solo contadores) en un mensaje."""
    if not isinstance(resumen, dict):
        raise ErrorDemo("El lanzador devolvió una respuesta inesperada.")
    if resumen.get("estado") == "desactivado":
        return ResultadoCompania(
            False, "Las llamadas están desactivadas (LLAMADAS_ACTIVAS=false)."
        )
    if resumen.get("llamadas") or resumen.get("llamadas_sin_registro"):
        return ResultadoCompania(True, "Llamada lanzada: el teléfono va a sonar.")
    if resumen.get("fallos") or resumen.get("fallos_sin_registro"):
        return ResultadoCompania(False, "Amazon Connect no pudo iniciar la llamada.")
    if resumen.get("fuera_lista_blanca"):
        return ResultadoCompania(
            False, "El móvil no está en la lista blanca (ListaBlanca) del despliegue."
        )
    if resumen.get("ya_reservadas"):
        return ResultadoCompania(False, "Ya había una llamada de hoy reservada.")
    return ResultadoCompania(
        False,
        "El lanzador no encontró a nadie a quien llamar: revisa que la persona "
        "esté cargada, activa y con el consentimiento de llamadas.",
    )


class Demo:
    """Acciones y lecturas de la demo contra el AWS real (o contra dobles)."""

    def __init__(
        self,
        config: Config,
        rds: Any,
        lambda_: Any,
        *,
        s3: Any = None,
        abrir_url: Callable[..., Any] = urllib.request.urlopen,
        ahora: Callable[[], datetime] = _ahora_madrid,
        esperar: Callable[[float], None] = time.sleep,
        nuevo_id: Callable[[], str] | None = None,
    ) -> None:
        """Guarda los clientes y los relojes (inyectables para los tests)."""
        self._config = config
        self._rds = rds
        self._lambda = lambda_
        self._s3 = s3
        self._abrir_url = abrir_url
        self._ahora = ahora
        self._esperar = esperar
        self._nuevo_id = nuevo_id or (lambda: str(uuid4()))

    # -- Base de datos -----------------------------------------------------

    def _sql(self, sql: str, parametros: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Ejecuta una sentencia parametrizada; devuelve las filas como dicts."""
        esperas = iter(ESPERAS_BASE_DESPIERTA)
        while True:
            try:
                respuesta = self._rds.execute_statement(
                    resourceArn=self._config.cluster_arn,
                    secretArn=self._config.secret_arn,
                    database=self._config.db_name,
                    sql=sql,
                    parameters=parametros,
                    formatRecordsAs="JSON",
                )
                break
            except _ERRORES_AWS as error:
                espera = next(esperas, None)
                if _codigo(error) != "DatabaseResumingException" or espera is None:
                    raise _traducir_error(error) from None
                self._esperar(espera)
        crudo = respuesta.get("formattedRecords")
        try:
            filas = json.loads(crudo) if isinstance(crudo, str) else []
        except ValueError:
            raise ErrorDemo("La base devolvió una respuesta ilegible.") from None
        return [f for f in filas if isinstance(f, dict)]

    # -- Hito 1 ------------------------------------------------------------

    def avisar_urgente(self, persona: Persona, tipo: str) -> ResultadoAviso:
        """Crea una alerta nueva (`sos` o `fall`) y pide el aviso a la API."""
        if tipo not in TIPOS_ALERTA:
            raise ErrorDemo("Tipo de alerta no válido.")
        alert_id = self._nuevo_id()
        self._sql(
            _SQL_ALERTA,
            [
                _param("id", alert_id, uuid=True),
                _param("person_id", persona.mayor_id, uuid=True),
                _param("explanation", json.dumps({"reason": _EXPLICACION[tipo]})),
                _param("detail", json.dumps({"kind": tipo})),
            ],
        )
        return ResultadoAviso(alert_id, self._post_aviso(alert_id))

    def lanzar_protocolo(self, persona: Persona, codigo: str) -> ResultadoAviso:
        """Abre la alerta simulada de P2, P3 o P4 y pide el aviso a la API."""
        protocolo = _protocolo(codigo)
        alert_id = self._nuevo_id()
        self._sql(
            _SQL_ALERTA_PROTOCOLO,
            [
                _param("id", alert_id, uuid=True),
                _param("person_id", persona.mayor_id, uuid=True),
                _param("rule_id", protocolo.rule_id),
                _param("severity", protocolo.severity),
                _param("explanation", json.dumps({"reason": protocolo.motivo})),
                _param("detail", json.dumps(dict(protocolo.detail))),
            ],
        )
        return ResultadoAviso(alert_id, self._post_aviso(alert_id))

    def _post_aviso(self, alert_id: str) -> int:
        """`POST {API}/avisos`; devuelve el estado HTTP (202 si se aceptó)."""
        peticion = urllib.request.Request(
            f"{self._config.api_url}/avisos",
            data=json.dumps({"alert_id": alert_id}).encode(),
            headers={
                "Content-Type": "application/json",
                "x-api-key": self._config.api_key,
            },
            method="POST",
        )
        try:
            with self._abrir_url(peticion, timeout=TIMEOUT_HTTP) as respuesta:
                estado = int(respuesta.status)
        except urllib.error.HTTPError as error:
            estado = error.code
        except (urllib.error.URLError, TimeoutError, OSError):
            raise ErrorDemo("No se pudo contactar con la API de avisos.") from None
        if estado == 403:
            raise ErrorDemo("La API ha rechazado la clave (403): revisa la clave.")
        if estado == 429:
            raise ErrorDemo("La API pide esperar un poco (429): vuelve a probar.")
        if not 200 <= estado < 300:
            raise ErrorDemo(f"La API ha respondido con un error (HTTP {estado}).")
        return estado

    # -- Hito 2 ------------------------------------------------------------

    def llamar_compania(self, persona: Persona) -> ResultadoCompania:
        """Prepara la hora y el check-in de hoy e invoca el lanzador."""
        ahora = self._ahora().astimezone(ZONA_MADRID)
        minuto = ahora.time().replace(second=0, microsecond=0)
        minima, maxima = self._config.hora_minima, self._config.hora_maxima
        if not minima <= minuto <= maxima:
            return ResultadoCompania(
                False,
                f"Fuera de franja: solo se llama de {minima:%H:%M} a {maxima:%H:%M} "
                "(hora de Madrid). "
                "Prueba dentro de ese horario.",
                fuera_de_franja=True,
            )
        if minuto >= _MARGEN_MEDIANOCHE[0] or minuto <= _MARGEN_MEDIANOCHE[1]:
            return ResultadoCompania(
                False,
                "Cerca de la medianoche (de 23:45 a 00:15, hora de Madrid) no se "
                "puede lanzar: la hora de llamada caería en el día anterior. "
                "Prueba pasadas las 00:15.",
                fuera_de_franja=True,
            )
        actual = self.estado_llamada(persona)
        if actual is not None and actual.fase in ("marcando", "en_curso"):
            return ResultadoCompania(
                False,
                "Ya hay una llamada en marcha con esta persona: espera a que acabe.",
            )
        elegida = _param("person_id", persona.mayor_id, uuid=True)
        try:
            self._sql(_sql_perfil_elegida(minima), [elegida])
            self._dejar_en_reposo(persona)
            for sql in _SQL_BORRAR_CHECKIN:
                self._sql(sql, [elegida])
            return self._invocar_lanzador()
        finally:
            self._devolver_a_reposo(elegida)

    def _devolver_a_reposo(self, elegida: dict[str, Any]) -> None:
        """Deja la hora de la elegida fuera de la franja; no tapa el error previo."""
        try:
            self._sql(_SQL_REPOSO_ELEGIDA, [elegida])
        except ErrorDemo:
            pass

    def _dejar_en_reposo(self, elegida: Persona) -> None:
        """Saca de la ventana a las demás personas de la demo."""
        otras = [p for p in PERSONAS if p.mayor_id != elegida.mayor_id]
        if not otras:
            return
        marcas = ", ".join(f"CAST(:o{i} AS uuid)" for i in range(len(otras)))
        sql = (
            "UPDATE callbot.callbot_profile SET call_time = NULL, "
            f"updated_at = now() WHERE person_id IN ({marcas})"
        )
        parametros = [
            _param(f"o{i}", p.mayor_id, uuid=True) for i, p in enumerate(otras)
        ]
        self._sql(sql, parametros)

    def _invocar_lanzador(self) -> ResultadoCompania:
        """Invoca la Lambda del lanzador y traduce su resumen."""
        try:
            respuesta = self._lambda.invoke(
                FunctionName=self._config.lanzador,
                InvocationType="RequestResponse",
                Payload=json.dumps({"origen": "demo-frontal"}).encode(),
            )
            cuerpo = respuesta["Payload"].read()
        except _ERRORES_AWS as error:
            raise _traducir_error(error) from None
        if respuesta.get("FunctionError"):
            raise ErrorDemo("El lanzador ha fallado: mira sus logs en CloudWatch.")
        try:
            resumen = json.loads(cuerpo)
        except ValueError:
            raise ErrorDemo("El lanzador devolvió una respuesta ilegible.") from None
        return _interpretar_resumen(resumen)

    # -- Estado ------------------------------------------------------------

    def estado_llamada(
        self, persona: Persona, *, alert_id: str | None = None
    ) -> EstadoLlamada | None:
        """Última llamada del aviso (con `alert_id`) o del check-in de hoy."""
        if alert_id is not None:
            filas = self._sql(
                _SQL_LLAMADA_ALERTA, [_param("alert_id", alert_id, uuid=True)]
            )
        else:
            filas = self._sql(
                _SQL_LLAMADA_CHECKIN, [_param("person_id", persona.mayor_id, uuid=True)]
            )
        return _estado_de(filas)

    def estado_protocolo(self, alert_id: str) -> EstadoProtocolo | None:
        """Llamada a la persona del protocolo de esa alerta, si ya existe."""
        filas = self._sql(
            _SQL_LLAMADA_PROTOCOLO, [_param("alert_id", alert_id, uuid=True)]
        )
        llamada = _estado_de(filas)
        if llamada is None:
            return None
        fila = filas[0]
        return EstadoProtocolo(
            llamada=llamada,
            proposito=str(fila.get("purpose", "")),
            salida=fila.get("protocol_exit") or None,
            escalado=fila.get("escalation") or None,
            escalado_ya=bool(fila.get("escalated_at")),
            validacion_humana=bool(fila.get("human_validation_required")),
            emergencias=bool(fila.get("emergency_recommended")),
        )

    def estado_aviso_familiar(
        self, alert_id: str, llamada_madre: str | None
    ) -> EstadoLlamada | None:
        """Aviso al familiar: la fila hija de la llamada a la persona o, si no la
        hubo (aviso directo), el aviso de la alerta."""
        if llamada_madre is None:
            filas = self._sql(
                _SQL_LLAMADA_ALERTA, [_param("alert_id", alert_id, uuid=True)]
            )
        else:
            filas = self._sql(
                _SQL_LLAMADA_HIJA, [_param("parent_call_id", llamada_madre, uuid=True)]
            )
        return _estado_de(filas)

    def observaciones(self, call_id: str) -> list[dict[str, Any]]:
        """Observaciones guardadas en la llamada (indicador y valor)."""
        return self._sql(_SQL_OBSERVACIONES, [_param("call_id", call_id, uuid=True)])

    def senales_de_riesgo(self, call_id: str) -> list[dict[str, Any]]:
        """Señales de riesgo detectadas en la llamada."""
        return self._sql(_SQL_SENALES, [_param("call_id", call_id, uuid=True)])

    def resumen(self, call_id: str) -> str | None:
        """Resumen de la conversación, si ya se guardó."""
        filas = self._sql(_SQL_RESUMEN, [_param("call_id", call_id, uuid=True)])
        return filas[0].get("summary") if filas else None

    def ficha_nova(self, call_id: str) -> FichaNova | None:
        """Ficha de una llamada `nova-v1`; None si la llamada es de otra versión."""
        filas = self._sql(_SQL_FICHA_NOVA, [_param("call_id", call_id, uuid=True)])
        if not filas or filas[0].get("es_nova") is not True:
            return None
        fila = filas[0]
        return FichaNova(
            resumen=fila.get("summary") or None,
            explicacion=_explicacion(fila.get("explanation")),
            temas=_temas(fila.get("follow_up_topics")),
            clave_transcripcion=fila.get("transcript_s3_key") or None,
            autolesion=fila.get("autolesion") is not False,
        )

    @property
    def transcripcion_disponible(self) -> bool:
        """True si hay bucket configurado (si no, se oculta el desplegable)."""
        return bool(self._config.bucket_transcripciones) and self._s3 is not None

    def transcripcion(self, clave: str) -> list[Turno] | None:
        """Turnos del JSON de Contact Lens; None si todavía no está en S3."""
        if not self.transcripcion_disponible:
            raise ErrorDemo("No hay bucket de transcripciones configurado.")
        if not _clave_valida(clave):
            raise ErrorDemo("La clave de la transcripción no es válida.")
        try:
            respuesta = self._s3.get_object(
                Bucket=self._config.bucket_transcripciones, Key=clave
            )
            cuerpo = respuesta["Body"].read(MAX_BYTES_TRANSCRIPCION + 1)
        except _ERRORES_AWS as error:
            if _codigo(error) in ("NoSuchKey", "404"):
                return None
            raise _traducir_error(error) from None
        if len(cuerpo) > MAX_BYTES_TRANSCRIPCION:
            raise ErrorDemo("La transcripción es demasiado grande para enseñarla.")
        try:
            documento = json.loads(cuerpo)
        except ValueError:
            raise ErrorDemo("La transcripción es ilegible.") from None
        return _turnos(documento)


def llamada_lanzada(
    *, es_aviso: bool, estado: EstadoLlamada | None, caducado: bool
) -> bool:
    """Hito 1: sin resultado registrado, pasado el plazo se da por lanzada.

    El flujo de aviso no guarda el resultado; si ni siquiera hay fila en la
    base (`estado is None`), el plazo caducado basta para darla por lanzada.
    """
    if not es_aviso:
        return False
    if estado is None:
        return caducado
    return estado.fase in FASES_SIN_RESULTADO and (
        estado.fase == "sin_cerrar" or caducado
    )


def protocolo_terminado(estado: EstadoProtocolo | None, familiar_lanzado: bool) -> bool:
    """True si ya no queda nada que ver: persona atendida y aviso hecho (o sin él)."""
    if estado is None or estado.llamada.fase not in FASES_FINALES:
        return False
    if estado.escalado == "none":
        return True
    return estado.escalado_ya and familiar_lanzado


def crear_demo(config: Config) -> Demo:
    """Crea los clientes reales de AWS con el perfil SSO configurado."""
    try:
        sesion = boto3.Session(profile_name=config.profile, region_name=config.region)
        # Sin reintentos en la invocación: reintentar podría llamar dos veces.
        lambda_ = sesion.client(
            "lambda",
            config=ConfigBoto(read_timeout=130, retries={"max_attempts": 0}),
        )
        rds = sesion.client("rds-data")
        s3 = sesion.client("s3") if config.bucket_transcripciones else None
    except ProfileNotFound:
        raise ErrorDemo(
            f"No encuentro el perfil `{config.profile}`: ¿está montado `~/.aws` "
            "en el contenedor? Haz `aws sso login --profile vita-dev-callbot` "
            "y recarga la página."
        ) from None
    except BotoCoreError as error:
        traducido = _traducir_error(error)
        if str(traducido) == MENSAJE_SESION_CADUCADA:
            raise traducido from None
        raise ErrorDemo(
            f"No he podido preparar la conexión con AWS (código {_codigo(error)})."
        ) from None
    return Demo(config, rds, lambda_, s3=s3)
