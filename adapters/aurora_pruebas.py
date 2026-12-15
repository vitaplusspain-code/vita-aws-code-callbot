"""Adaptador de Aurora de `POST /pruebas`.

Hereda de `AuroraAdapter` (contacto de prioridad 1, registro del contacto y del
fallo) y añade lo propio de las pruebas: leer la persona y su móvil, mirar si
tiene una llamada abierta, abrir una alerta de reloj simulada y reservar la
compañía de prueba. Todo SQL va parametrizado; en los logs no va ningún
teléfono.
"""

import json
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, StrictBool

from adapters.aurora import (
    ESQUEMA_CALLBOT,
    AuroraAdapter,
    ErrorUnicidad,
    param_texto,
    param_uuid,
    validar,
)
from adapters.aurora_lanzador import INDICE_CHECKIN_DIA
from core.errores import CompaniaYaHechaHoy, DatosInvalidos, ErrorBaseDatos
from core.pruebas import KIND_CAIDA, KIND_SOS, VERSION_NOVA_PRUEBA, PersonaPrueba
from core.telefono import TelefonoE164
from core.tipos import Uuid

__all__ = [
    "MINUTOS_LLAMADA_EN_CURSO",
    "SQL_ALERTA_SIMULADA",
    "SQL_LLAMADA_EN_CURSO",
    "SQL_PERSONA_PRUEBA",
    "SQL_RESERVAR_COMPANIA",
    "AuroraPruebas",
]

_MENSAJE_RESPUESTA = "Respuesta inesperada de la base de datos."
_UNA_FILA = 1
# Una llamada abierta más antigua que esto se da por perdida (la regla de fin
# de llamada no la cerró): no bloquea nuevas pruebas.
MINUTOS_LLAMADA_EN_CURSO = 10
_EXPLICACION = {
    KIND_SOS: "El reloj ha enviado una alarma SOS (prueba).",
    KIND_CAIDA: "El reloj ha detectado una caída (prueba).",
}

SQL_PERSONA_PRUEBA = (
    "SELECT p.id AS person_id, cp.mobile_e164 AS telefono "
    f"FROM {ESQUEMA_CALLBOT}.callbot_person p "
    f"LEFT JOIN {ESQUEMA_CALLBOT}.callbot_profile cp "
    "ON cp.person_id = p.id AND cp.active "
    "WHERE p.id = :person_id"
)
SQL_LLAMADA_EN_CURSO = (
    "SELECT EXISTS (SELECT 1 "
    f"FROM {ESQUEMA_CALLBOT}.callbot_call c "
    "WHERE c.person_id = :person_id AND c.ended_at IS NULL "
    f"AND c.requested_at > now() - interval '{MINUTOS_LLAMADA_EN_CURSO} minutes') "
    "AS en_curso"
)
SQL_ALERTA_SIMULADA = (
    f"INSERT INTO {ESQUEMA_CALLBOT}.callbot_open_alert "
    "(id, person_id, rule_id, severity, opened_at, explanation, detail) "
    "VALUES (CAST(:id AS uuid), CAST(:person_id AS uuid), 'watch_alarm', "
    "'critical', now(), CAST(:explanation AS jsonb), CAST(:detail AS jsonb))"
)
# Una sola sentencia: la fila nace solo si el móvil sigue siendo el del perfil
# activo. 0 filas = ya no procede. El índice del día (0017) no cuenta esta
# versión de prueba.
SQL_RESERVAR_COMPANIA = (
    f"INSERT INTO {ESQUEMA_CALLBOT}.callbot_call (id, purpose, person_id, "
    "phone_e164, phone_kind, script_version) "
    "SELECT CAST(:call_id AS uuid), 'checkin', cp.person_id, cp.mobile_e164, "
    "'mobile', :script_version "
    f"FROM {ESQUEMA_CALLBOT}.callbot_profile cp "
    "WHERE cp.person_id = :person_id AND cp.mobile_e164 = :phone AND cp.active"
)


class _FilaPersona(BaseModel):
    """Fila de `SQL_PERSONA_PRUEBA`; el teléfono no se refleja en los errores."""

    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    person_id: Uuid
    telefono: TelefonoE164 | None = Field(repr=False)


class _FilaEnCurso(BaseModel):
    """Fila de `SQL_LLAMADA_EN_CURSO`."""

    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    en_curso: StrictBool


class AuroraPruebas(AuroraAdapter):
    """Lecturas y escrituras de `/pruebas` (implementa `RepositorioPruebas`)."""

    def persona_de_prueba(self, person_id: str) -> PersonaPrueba | None:
        """La persona y el móvil de su perfil activo; `None` si no existe."""
        filas = self._leer(SQL_PERSONA_PRUEBA, [param_uuid("person_id", person_id)])
        if not filas:
            return None
        if len(filas) > 1:
            raise DatosInvalidos(_MENSAJE_RESPUESTA)
        fila = validar(_FilaPersona, filas[0])
        return PersonaPrueba(fila.person_id, fila.telefono)

    def hay_llamada_en_curso(self, person_id: str) -> bool:
        """Indica si la persona tiene una llamada abierta y reciente."""
        filas = self._leer(SQL_LLAMADA_EN_CURSO, [param_uuid("person_id", person_id)])
        if len(filas) != _UNA_FILA:
            raise DatosInvalidos(_MENSAJE_RESPUESTA)
        return validar(_FilaEnCurso, filas[0]).en_curso

    def crear_alerta_simulada(self, person_id: str, tipo: str) -> str:
        """Abre una alerta de reloj (`fall` o `sos`) y devuelve su `alert_id`."""
        if tipo not in _EXPLICACION:
            raise ValueError("El tipo de alerta no es válido.")
        alert_id = str(uuid4())
        parametros = [
            param_uuid("id", alert_id),
            param_uuid("person_id", person_id),
            param_texto("explanation", json.dumps({"reason": _EXPLICACION[tipo]})),
            # `simulada` la distingue de un SOS real; solo se lee `kind`.
            param_texto("detail", json.dumps({"kind": tipo, "simulada": True})),
        ]
        if self._escribir(SQL_ALERTA_SIMULADA, parametros) != _UNA_FILA:
            raise ErrorBaseDatos(_MENSAJE_RESPUESTA)
        return alert_id

    def reservar_compania(self, call_id: str, person_id: str, telefono: str) -> bool:
        """Crea la fila de la compañía de prueba; `False` si ya no procede.

        Lanza `CompaniaYaHechaHoy` si el índice del día rechaza la fila.
        """
        parametros = [
            param_uuid("call_id", call_id),
            param_uuid("person_id", person_id),
            param_texto("phone", telefono),
            param_texto("script_version", VERSION_NOVA_PRUEBA),
        ]
        try:
            escritas = self._escribir(SQL_RESERVAR_COMPANIA, parametros)
        except ErrorUnicidad as error:
            if error.restriccion == INDICE_CHECKIN_DIA:
                raise CompaniaYaHechaHoy("Ya hay una compañía hoy.") from None
            raise
        if escritas not in (0, _UNA_FILA):
            raise ErrorBaseDatos(_MENSAJE_RESPUESTA)
        return escritas == _UNA_FILA
