"""Adaptador de Aurora del escalado al familiar (implementa `RepositorioEscalado`).

Hereda de `AuroraAdapter` lo que ya hace el aviso directo (consentimiento,
contacto de prioridad 1, guardar el contacto y marcar el fallo) y añade la
reclamación atómica del escalado, su compensación, el nombre de la persona, los
intentos de aviso y la reserva con `parent_call_id`. Para E2 añade saber si
el aviso ya salió, la edad de la reclamación y la retoma atómica de una
reclamación huérfana. Todo SQL va parametrizado
y en el esquema `callbot`; solo se escriben columnas con `UPDATE` concedido a
`callbot` (ver `propuesta-vistas-y-permisos.sql`). En los logs no va nunca un
identificador, un nombre ni un teléfono.
"""

from typing import Annotated, Any

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictFloat,
    StrictInt,
    StrictStr,
    model_validator,
)

from adapters.aurora import (
    ESQUEMA_CALLBOT,
    AuroraAdapter,
    condicion_aviso_salido,
    param_texto,
    param_uuid,
    validar,
)
from core.errores import DatosInvalidos, ErrorBaseDatos
from core.escalar import (
    CADUCIDAD_RECLAMACION_S,
    IntentosAviso,
    Reclamacion,
    ReservaEscalado,
)
from core.fin_llamada import PROPOSITOS_PROTOCOLO, NivelEscalado
from core.tipos import NombrePersona, Uuid

__all__ = ["AuroraEscalado"]

_MENSAJE_RESPUESTA = "Respuesta inesperada de la base de datos."
_MENSAJE_NIVEL = "Nivel de escalado no válido."
_UNA_FILA = 1
_NIVELES = frozenset(nivel.value for nivel in NivelEscalado)

# Los propósitos son constantes del código, nunca datos de entrada.
_PROTOCOLOS_SQL = ", ".join(f"'{p}'" for p in sorted(PROPOSITOS_PROTOCOLO))

# Fila de solo registro de la rama de alertas (inactividad de noche, decisión 50):
# no hay llamada y nunca se escala.
CODIGO_INACTIVIDAD_NOCTURNA = "inactividad_nocturna"

# Reclamación atómica: solo una de las llamadas concurrentes se lleva la fila.
# `escalated_at` se escribe aquí y no en la reserva del aviso para que dos
# disparadores (turno final y fin de llamada) no avisen a la vez.
SQL_RECLAMAR = (
    f"UPDATE {ESQUEMA_CALLBOT}.callbot_call "
    "SET escalated_at = now(), escalation = :nivel "
    f"WHERE id = :call_id AND purpose IN ({_PROTOCOLOS_SQL}) "
    "AND escalated_at IS NULL "
    f"AND error_code IS DISTINCT FROM '{CODIGO_INACTIVIDAD_NOCTURNA}' "
    "RETURNING alert_id, person_id, alert_rule_id, alert_severity"
)
# Retoma de una reclamación huérfana (solo E2): mismas condiciones que la
# reclamación y además `escalated_at` anterior a la caducidad. Es un solo UPDATE,
# así que si dos E2 coinciden solo una se la lleva. Sin `::`: la Data API los
# leería como parámetros.
SQL_RETOMAR = (
    f"UPDATE {ESQUEMA_CALLBOT}.callbot_call "
    "SET escalated_at = now(), escalation = :nivel "
    f"WHERE id = :call_id AND purpose IN ({_PROTOCOLOS_SQL}) "
    "AND escalated_at < now() - "
    "make_interval(secs => CAST(:caducidad AS double precision)) "
    f"AND error_code IS DISTINCT FROM '{CODIGO_INACTIVIDAD_NOCTURNA}' "
    "RETURNING alert_id, person_id, alert_rule_id, alert_severity"
)
# ¿Salió ya el aviso hijo? (con contacto de Connect y sin `failed`).
SQL_AVISO_SALIDO = f"SELECT EXISTS ({condicion_aviso_salido(':call_id')}) AS salido"
# Segundos desde la reclamación (0 si está suelta). Sin fila: no se escala nunca.
SQL_EDAD_RECLAMACION = (
    "SELECT GREATEST(COALESCE(CAST(EXTRACT(EPOCH FROM (now() - escalated_at)) "
    "AS double precision), 0), 0) AS segundos "
    f"FROM {ESQUEMA_CALLBOT}.callbot_call "
    f"WHERE id = :call_id AND purpose IN ({_PROTOCOLOS_SQL}) "
    f"AND error_code IS DISTINCT FROM '{CODIGO_INACTIVIDAD_NOCTURNA}'"
)
# Compensación: solo si el aviso no salió. Deja la llamada como estaba.
SQL_LIBERAR = (
    f"UPDATE {ESQUEMA_CALLBOT}.callbot_call "
    "SET escalated_at = NULL, escalation = NULL "
    f"WHERE id = :call_id AND purpose IN ({_PROTOCOLOS_SQL}) "
    "AND escalated_at IS NOT NULL"
)
SQL_NOMBRE_PERSONA = (
    f"SELECT given_name AS nombre FROM {ESQUEMA_CALLBOT}.callbot_person "
    "WHERE id = :person_id"
)
SQL_INTENTOS_AVISO = (
    "SELECT count(*) AS total, "
    # Fallido: el que acabó `failed` o la reserva huérfana (la Lambda murió antes
    # de llamar: sin contacto ni resultado y más vieja que la caducidad). Cuentan
    # en el total y en el último intento, así que el tope de intentos se mantiene.
    "count(*) FILTER (WHERE outcome = 'failed' "
    "OR (outcome IS NULL AND connect_contact_id IS NULL "
    "AND requested_at < now() - "
    "make_interval(secs => CAST(:caducidad AS double precision)))) AS fallidos, "
    "COALESCE(max(attempt), 0) AS ultimo "
    f"FROM {ESQUEMA_CALLBOT}.callbot_call "
    "WHERE alert_id = :alert_id AND alert_contact_id = :contact_id "
    "AND purpose = 'alert_notice'"
)
SQL_RESERVAR_AVISO = (
    f"INSERT INTO {ESQUEMA_CALLBOT}.callbot_call (id, purpose, person_id, alert_id, "
    "alert_contact_id, alert_rule_id, alert_severity, phone_e164, phone_kind, "
    "script_version, attempt, parent_call_id) "
    "VALUES (:call_id, 'alert_notice', :person_id, :alert_id, :contact_id, "
    ":rule_id, :severity, :phone, 'contact', :script_version, "
    "CAST(:attempt AS smallint), :parent_call_id) "
    # Solo el índice del aviso cuenta como «ya avisada»; cualquier otro conflicto
    # (PK, `parent_call_id`) es un error y no debe silenciar una caída.
    "ON CONFLICT (alert_id, alert_contact_id, attempt) "
    "WHERE purpose = 'alert_notice' DO NOTHING"
)


class _FilaReclamacion(BaseModel):
    """Fila del `RETURNING` de la reclamación."""

    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    alert_id: Uuid | None
    person_id: Uuid
    alert_rule_id: StrictStr | None
    alert_severity: StrictStr | None


class _FilaSalido(BaseModel):
    """Fila de `SQL_AVISO_SALIDO`."""

    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    salido: StrictBool


class _FilaEdad(BaseModel):
    """Fila de `SQL_EDAD_RECLAMACION`."""

    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    segundos: Annotated[StrictInt | StrictFloat, Field(ge=0)]


class _FilaNombre(BaseModel):
    """Fila con el nombre de la persona."""

    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    nombre: NombrePersona


_Contador = Annotated[int, Field(strict=True, ge=0)]


class _FilaIntentos(BaseModel):
    """Fila de los contadores de avisos de una alerta y un contacto."""

    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    total: _Contador
    fallidos: _Contador
    ultimo: _Contador

    @model_validator(mode="after")
    def _coherente(self) -> "_FilaIntentos":
        if self.fallidos > self.total:
            raise ValueError("más fallidos que avisos")
        return self


def _param_entero(nombre: str, valor: int) -> dict[str, Any]:
    """Parámetro entero con nombre."""
    return {"name": nombre, "value": {"longValue": valor}}


def _una_fila(filas: list[dict[str, Any]]) -> dict[str, Any] | None:
    """La única fila, `None` si no hay ninguna y error si hay más de una."""
    if not filas:
        return None
    if len(filas) > _UNA_FILA:
        raise DatosInvalidos(_MENSAJE_RESPUESTA)
    return filas[0]


def _reclamacion(filas: list[dict[str, Any]]) -> Reclamacion | None:
    """`Reclamacion` del `RETURNING` de un UPDATE; `None` si no tocó ninguna fila."""
    fila = _una_fila(filas)
    if fila is None:
        return None
    datos = validar(_FilaReclamacion, fila)
    return Reclamacion(
        datos.alert_id, datos.person_id, datos.alert_rule_id, datos.alert_severity
    )


class AuroraEscalado(AuroraAdapter):
    """Escalado en Aurora; reutiliza las lecturas del aviso directo."""

    def reclamar(self, call_id: str, nivel: str) -> Reclamacion | None:
        """Reclama la llamada de forma atómica; `None` si ya estaba reclamada.

        Un nivel que no sea `family` o `family_urgent` se rechaza antes de
        tocar la base (la columna admite también `none`, que no se pide aquí).
        """
        if nivel not in _NIVELES:
            raise DatosInvalidos(_MENSAJE_NIVEL)
        filas = self._leer(
            SQL_RECLAMAR, [param_texto("nivel", nivel), param_uuid("call_id", call_id)]
        )
        return _reclamacion(filas)

    def retomar(self, call_id: str, nivel: str, caducidad_s: int) -> Reclamacion | None:
        """Retoma de forma atómica una reclamación de más de `caducidad_s`.

        `None` si no caducó, no es elegible o ya la retomó otro. Un nivel o una
        caducidad no válidos se rechazan antes de tocar la base.
        """
        if nivel not in _NIVELES or caducidad_s <= 0:
            raise DatosInvalidos(_MENSAJE_NIVEL)
        parametros = [
            param_texto("nivel", nivel),
            param_uuid("call_id", call_id),
            _param_entero("caducidad", caducidad_s),
        ]
        return _reclamacion(self._leer(SQL_RETOMAR, parametros))

    def aviso_salido(self, call_id: str) -> bool:
        """Indica si ya hay un aviso hijo con contacto y sin `failed`."""
        fila = _una_fila(self._leer(SQL_AVISO_SALIDO, [param_uuid("call_id", call_id)]))
        if fila is None:
            raise DatosInvalidos(_MENSAJE_RESPUESTA)
        return validar(_FilaSalido, fila).salido

    def segundos_reclamada(self, call_id: str) -> float | None:
        """Segundos desde la reclamación; `None` si esa llamada no se escala."""
        fila = _una_fila(
            self._leer(SQL_EDAD_RECLAMACION, [param_uuid("call_id", call_id)])
        )
        return None if fila is None else float(validar(_FilaEdad, fila).segundos)

    def liberar(self, call_id: str) -> None:
        """Deshace la reclamación de esa llamada (exige tocar una fila)."""
        self._exigir_una_fila(SQL_LIBERAR, [param_uuid("call_id", call_id)])

    def nombre_persona(self, person_id: str) -> str | None:
        """Nombre de la persona mayor, o `None` si no existe."""
        fila = _una_fila(
            self._leer(SQL_NOMBRE_PERSONA, [param_uuid("person_id", person_id)])
        )
        return None if fila is None else validar(_FilaNombre, fila).nombre

    def intentos_aviso(self, alert_id: str, contacto_id: str) -> IntentosAviso:
        """Avisos ya reservados para esa alerta y ese contacto."""
        filas = self._leer(
            SQL_INTENTOS_AVISO,
            [
                param_uuid("alert_id", alert_id),
                param_uuid("contact_id", contacto_id),
                _param_entero("caducidad", CADUCIDAD_RECLAMACION_S),
            ],
        )
        fila = _una_fila(filas)
        if fila is None:
            raise DatosInvalidos(_MENSAJE_RESPUESTA)
        datos = validar(_FilaIntentos, fila)
        return IntentosAviso(datos.total, datos.fallidos, datos.ultimo)

    def reservar_aviso(self, reserva: ReservaEscalado) -> bool:
        """Crea la fila del aviso; `False` si ese intento ya existía."""
        parametros = [
            param_uuid("call_id", reserva.call_id),
            param_uuid("person_id", reserva.person_id),
            param_uuid("alert_id", reserva.alert_id),
            param_uuid("contact_id", reserva.destinatario.contacto_id),
            param_texto("rule_id", reserva.rule_id),
            param_texto("severity", reserva.severity),
            param_texto("phone", reserva.destinatario.telefono),
            param_texto("script_version", reserva.version_guion),
            _param_entero("attempt", reserva.intento),
            param_uuid("parent_call_id", reserva.parent_call_id),
        ]
        escritas = self._escribir(SQL_RESERVAR_AVISO, parametros)
        if escritas not in (0, _UNA_FILA):
            raise ErrorBaseDatos(_MENSAJE_RESPUESTA)
        return escritas == _UNA_FILA
