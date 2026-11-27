"""Fin de llamada: decide cómo acabó una llamada saliente que Connect cerró.

Connect publica en EventBridge un evento `DISCONNECTED` por contacto. En una
llamada lanzada por API (`StartOutboundVoiceContact`) el evento solo trae
`connectedToSystemTimestamp` si la persona descolgó; el motivo de desconexión
(`disconnectReason`) la doc de AWS lo da para campañas, así que aquí es opcional:
si viene se usa, y si no manda la marca de conexión. Ver
`docs/llamada-no-contestada.md`. Este módulo no importa AWS.

En una llamada de protocolo, E2 (este módulo) recoge lo que el turno final (E1)
no hizo: sin salida guardada escala como urgente («no responde»); con salida,
escala solo si el catálogo (`core/protocolos/`) lo pide para esa salida, con su
nivel y su texto. Si E1 ya escaló, la reclamación atómica del escalador evita
el doble aviso.
"""

import logging
import re
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Protocol, runtime_checkable

from core.errores import EventoInvalido, PropositoDesconocido
from core.protocolos.catalogo import PROTOCOLOS
from core.protocolos.modelo import Escalado
from core.tipos import PATRON_UUID

__all__ = [
    "CierreLlamada",
    "Escalada",
    "Escalador",
    "EscaladorRegistro",
    "EstadoFin",
    "NivelEscalado",
    "PROPOSITOS_CONOCIDOS",
    "PROPOSITOS_PROTOCOLO",
    "FinContacto",
    "RepositorioFinLlamada",
    "Resultado",
    "ServicioFinLlamada",
    "decidir_resultado",
    "parsear_evento",
]

logger = logging.getLogger(__name__)

_UUID = re.compile(PATRON_UUID)
_MOTIVO = re.compile(r"[A-Za-z_]{1,64}")
# Fecha UTC de Connect (yyyy-MM-ddTHH:mm:ss.SSSZ; los milisegundos varían).
_FECHA = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,6})?Z")
_MENSAJE = "El evento de fin de contacto no es válido."
_TIPO_FIN = "DISCONNECTED"
_CANAL_VOZ = "VOICE"
# `API` es lo que Connect da a StartOutboundVoiceContact; `OUTBOUND` es la doc.
_METODOS_SALIENTES = frozenset({"API", "OUTBOUND"})
_PROPOSITO_CHECKIN = "checkin"
_PROPOSITO_AVISO = "alert_notice"
# Purposes de la migración 0015: llaman a la persona y no son un aviso a familiar.
PROPOSITOS_PROTOCOLO = frozenset(
    {
        "protocol_fall",
        "protocol_inactivity",
        "protocol_geofence",
        "protocol_watch",
    }
)
PROPOSITOS_CONOCIDOS = frozenset(
    {_PROPOSITO_CHECKIN, _PROPOSITO_AVISO, *PROPOSITOS_PROTOCOLO}
)
CODIGO_SIN_RESPUESTA = "no_response"


class Resultado(StrEnum):
    """Valores de `callbot_call.outcome` (restricción CHECK de la base)."""

    ANSWERED = "answered"
    NO_ANSWER = "no_answer"
    BUSY = "busy"
    FAILED = "failed"


class EstadoFin(StrEnum):
    """Qué pasó con un evento: ajeno, sin llamada abierta o llamada cerrada."""

    IGNORADO = "ignorado"
    SIN_CAMBIOS = "sin_cambios"
    CERRADA = "cerrada"
    REESCALADA = "reescalada"


class NivelEscalado(StrEnum):
    """Valores de `callbot_call.escalation` que se pueden pedir (sin `none`)."""

    FAMILY = "family"
    FAMILY_URGENT = "family_urgent"


# Motivos de la doc de AWS (DisconnectReason) que fijan el resultado por sí solos.
_POR_MOTIVO: Mapping[str, Resultado] = {
    "TELECOM_BUSY": Resultado.BUSY,
    "TELECOM_UNANSWERED": Resultado.NO_ANSWER,
    "TELECOM_TIMEOUT": Resultado.NO_ANSWER,
    "TELECOM_ORIGINATOR_CANCEL": Resultado.NO_ANSWER,
    "TELECOM_NUMBER_INVALID": Resultado.FAILED,
    "TELECOM_POTENTIAL_BLOCKING": Resultado.FAILED,
    "TELECOM_PROBLEM": Resultado.FAILED,
    "OUTBOUND_ATTEMPT_FAILED": Resultado.FAILED,
    "OUTBOUND_RESOURCE_ERROR": Resultado.FAILED,
    "OUTBOUND_DESTINATION_ENDPOINT_ERROR": Resultado.FAILED,
    "EXPIRED": Resultado.FAILED,
}


@dataclass(frozen=True)
class FinContacto:
    """Lo que interesa del evento: contacto, si hubo conexión, motivo y fin."""

    contacto_id: str
    conectado: bool
    motivo: str | None
    fin: str | None


@dataclass(frozen=True)
class CierreLlamada:
    """Llamada abierta que se cerró: su id, su propósito y si no hubo habla."""

    call_id: str
    proposito: str
    sin_conversacion: bool
    protocol_exit: str | None = None


@dataclass(frozen=True)
class Escalada:
    """Una llamada que acabó sin conversación y puede exigir escalar.

    El motor de protocolos usa el mismo puerto: `nivel` dice cuánta urgencia y
    `codigo_salida` el código de salida que corresponde (`no_response` aquí).
    `codigo_texto_familiar` es la clave del texto para el familiar que trae la
    `Salida` del motor (el bloque de la conversación la rellena); sin ella, el
    escalador la deriva del propósito y de `codigo_salida`. `desde_fin_llamada`
    lo pone E2: si la reclamación ya existe y el aviso no salió, el escalador
    espera (reintento de Lambda) o la retoma si caducó; E1 nunca lo pone.
    """

    call_id: str
    proposito: str
    resultado: Resultado
    sin_conversacion: bool
    nivel: NivelEscalado = NivelEscalado.FAMILY
    codigo_salida: str | None = None
    codigo_texto_familiar: str | None = None
    desde_fin_llamada: bool = False


@runtime_checkable
class RepositorioFinLlamada(Protocol):
    """Cierra la llamada de un contacto de Connect, una sola vez."""

    def cerrar(
        self, contacto_id: str, resultado: Resultado, fin: str | None
    ) -> CierreLlamada | None:
        """Pone fin y resultado si la llamada sigue abierta.

        Devuelve `None` si no existe o ya estaba cerrada (no se pisa). Lanza
        `PropositoDesconocido` (sin cerrar nada) si el propósito no es de los
        conocidos. Puede lanzar `ErrorBaseDatos`; un reintento es seguro.
        """
        ...

    def pendiente_escalado(self, contacto_id: str) -> CierreLlamada | None:
        """Llamada ya cerrada de ese contacto con el escalado sin reclamar.

        Solo protocolos y check-ins con `escalated_at IS NULL`. `None` si no hay.
        """
        ...


@runtime_checkable
class Escalador(Protocol):
    """Gancho del motor de protocolos: «no responde» pasa al familiar."""

    def escalar(self, escalada: Escalada) -> None:
        """Atiende una llamada sin conversación (debe ser idempotente)."""
        ...


class EscaladorRegistro:
    """Escalador provisional: solo deja constancia en el log, sin datos."""

    def escalar(self, escalada: Escalada) -> None:
        """Registra el propósito y el resultado, nunca el `call_id` ni nombres."""
        logger.info(
            "escalada_pendiente",
            extra={
                "proposito": escalada.proposito,
                "resultado": escalada.resultado.value,
                "sin_conversacion": escalada.sin_conversacion,
            },
        )


def _texto(valor: object) -> str | None:
    return valor.strip() if isinstance(valor, str) else None


def _detalle(evento: object) -> Mapping[str, Any]:
    detalle = evento.get("detail") if isinstance(evento, Mapping) else None
    if not isinstance(detalle, Mapping):
        raise EventoInvalido(_MENSAJE)
    return detalle


def parsear_evento(
    evento: object, instancia_arn: str | None = None
) -> FinContacto | None:
    """Lee el evento de EventBridge; `None` si no es un fin de llamada saliente.

    Lanza `EventoInvalido` (sin reflejar su contenido) si falta el detalle o
    el `contactId` no es un UUID. Con `instancia_arn`, un evento de otra
    instancia (o sin `instanceArn`) también es `None`: defensa en profundidad
    además del filtro de la regla.
    """
    detalle = _detalle(evento)
    if _texto(detalle.get("eventType")) != _TIPO_FIN:
        return None
    if (
        instancia_arn is not None
        and _texto(detalle.get("instanceArn")) != instancia_arn
    ):
        return None
    canal = (_texto(detalle.get("channel")) or "").upper()
    metodo = (_texto(detalle.get("initiationMethod")) or "").upper()
    if canal != _CANAL_VOZ or metodo not in _METODOS_SALIENTES:
        return None
    contacto = _texto(detalle.get("contactId")) or ""
    if not _UUID.fullmatch(contacto):
        raise EventoInvalido(_MENSAJE)
    motivo = _texto(detalle.get("disconnectReason")) or ""
    fin = _texto(detalle.get("disconnectTimestamp")) or ""
    return FinContacto(
        contacto_id=contacto,
        conectado=bool(_texto(detalle.get("connectedToSystemTimestamp"))),
        motivo=motivo.upper() if _MOTIVO.fullmatch(motivo) else None,
        fin=fin if _FECHA.fullmatch(fin) else None,
    )


def decidir_resultado(fin: FinContacto) -> Resultado:
    """Resultado de la llamada: el motivo de red manda; si no, la conexión."""
    por_motivo = _POR_MOTIVO.get(fin.motivo or "")
    if por_motivo is not None:
        return por_motivo
    return Resultado.ANSWERED if fin.conectado else Resultado.NO_ANSWER


@dataclass(frozen=True)
class _Decision:
    """Cómo escalar: nivel, código de salida y clave del texto del familiar."""

    nivel: NivelEscalado
    codigo_salida: str
    codigo_texto_familiar: str | None = None


_SIN_RESPUESTA_URGENTE = _Decision(NivelEscalado.FAMILY_URGENT, CODIGO_SIN_RESPUESTA)
_NIVELES = {
    Escalado.FAMILY: NivelEscalado.FAMILY,
    Escalado.FAMILY_URGENT: NivelEscalado.FAMILY_URGENT,
}


def _decision_de_protocolo(cierre: CierreLlamada) -> _Decision | None:
    """Decisión de una llamada de protocolo según su salida guardada.

    Sin salida no hubo conversación: «no responde» es urgente. Con salida se
    lee del catálogo (E1 pudo fallar o diferirse, así que aquí no se supone que
    ya escaló). Una salida que el catálogo no conoce es un dato raro: se escala
    como urgente sin reflejar el código en el log.
    """
    if cierre.protocol_exit is None:
        return _SIN_RESPUESTA_URGENTE
    protocolo = PROTOCOLOS.get(cierre.proposito)
    if protocolo is None or not protocolo.tiene_salida(cierre.protocol_exit):
        logger.warning(
            "fin_llamada_salida_desconocida", extra={"proposito": cierre.proposito}
        )
        return _SIN_RESPUESTA_URGENTE
    salida = protocolo.salida(cierre.protocol_exit)
    if salida.escalado is Escalado.NONE:
        return None
    return _Decision(
        _NIVELES[salida.escalado], salida.codigo, salida.codigo_texto_familiar
    )


def _decision_de_escalado(
    resultado: Resultado, cierre: CierreLlamada
) -> _Decision | None:
    """Cómo escalar, o `None` si no hace falta."""
    if cierre.proposito in PROPOSITOS_PROTOCOLO:
        return _decision_de_protocolo(cierre)
    if resultado is not Resultado.ANSWERED:
        return _Decision(NivelEscalado.FAMILY, CODIGO_SIN_RESPUESTA)
    # Contestó pero nunca habló. Solo el check-in marca `answered_at`.
    if cierre.proposito == _PROPOSITO_CHECKIN and cierre.sin_conversacion:
        return _Decision(NivelEscalado.FAMILY, CODIGO_SIN_RESPUESTA)
    return None


class ServicioFinLlamada:
    """Cierra la llamada según el evento y, si no hubo conversación, escala."""

    def __init__(
        self,
        repositorio: RepositorioFinLlamada,
        escalador: Escalador,
        instancia_arn: str | None = None,
    ) -> None:
        """Recibe el repositorio, el escalador y el ARN de la instancia esperada."""
        self._repositorio = repositorio
        self._escalador = escalador
        self._instancia_arn = instancia_arn

    def procesar(self, evento: object) -> EstadoFin:
        """Procesa un evento de EventBridge; seguro de repetir.

        Cerrar y escalar van separados: si el evento llega repetido y la llamada
        ya estaba cerrada, se vuelve a mirar si queda un escalado sin reclamar
        (así un fallo del escalador tras cerrar no pierde el aviso).
        """
        fin = parsear_evento(evento, self._instancia_arn)
        if fin is None:
            return EstadoFin.IGNORADO
        resultado = decidir_resultado(fin)
        try:
            cierre = self._repositorio.cerrar(fin.contacto_id, resultado, fin.fin)
        except PropositoDesconocido:
            logger.warning("fin_llamada_proposito_desconocido")
            return EstadoFin.IGNORADO
        estado = EstadoFin.CERRADA
        if cierre is None:
            cierre = self._repositorio.pendiente_escalado(fin.contacto_id)
            if cierre is None:
                return EstadoFin.SIN_CAMBIOS
            estado = EstadoFin.REESCALADA
        self._escalar(resultado, cierre)
        return estado

    def _escalar(self, resultado: Resultado, cierre: CierreLlamada) -> None:
        decision = _decision_de_escalado(resultado, cierre)
        if decision is None:
            return
        self._escalador.escalar(
            Escalada(
                cierre.call_id,
                cierre.proposito,
                resultado,
                cierre.sin_conversacion,
                nivel=decision.nivel,
                codigo_salida=decision.codigo_salida,
                codigo_texto_familiar=decision.codigo_texto_familiar,
                desde_fin_llamada=True,
            )
        )
