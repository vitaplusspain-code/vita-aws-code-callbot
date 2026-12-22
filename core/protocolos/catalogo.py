"""Catálogo: qué protocolo atiende cada alerta y cómo se encuentra por versión."""

from collections.abc import Collection, Mapping
from types import MappingProxyType

from core.errores import EstadoInvalido
from core.protocolos.modelo import Protocolo
from core.protocolos.p2_caida import P2_CAIDA
from core.protocolos.p3_inactividad import P3_INACTIVIDAD
from core.protocolos.p4_geocerca import P4_GEOCERCA

__all__ = [
    "PROPOSITOS_CON_PROTOCOLO",
    "KIND_CAIDA",
    "KIND_SOS",
    "PROTOCOLOS",
    "REGLA_ALARMA_RELOJ",
    "REGLA_CAIDA_CONFIRMADA",
    "REGLA_INACTIVIDAD",
    "REGLA_SALIDA_INESPERADA",
    "protocolo_de_atributos",
    "protocolo_para_alerta",
]

# `rule_id` de las alertas: el único sitio donde se escriben.
REGLA_CAIDA_CONFIRMADA = "fall_confirmed"
REGLA_ALARMA_RELOJ = "watch_alarm"
REGLA_SALIDA_INESPERADA = "unexpected_exit"
# Provisional: falta acordar con VitaPlus el `rule_id` definitivo.
REGLA_INACTIVIDAD = "inactivity"

KIND_CAIDA = "fall"
KIND_SOS = "sos"

_CLAVE_VERSION = "protocolo_version"

# Por `callbot_call.purpose`.
PROTOCOLOS: Mapping[str, Protocolo] = MappingProxyType(
    {p.proposito: p for p in (P2_CAIDA, P3_INACTIVIDAD, P4_GEOCERCA)}
)
# Los `purpose` que atiende el motor (no incluye `protocol_watch`: sin guion).
PROPOSITOS_CON_PROTOCOLO = frozenset(PROTOCOLOS)
_POR_VERSION = {p.version: p for p in PROTOCOLOS.values()}


def _candidato(rule_id: str, kind: str | None) -> Protocolo | None:
    """Protocolo de la alerta, activo o no. El SOS no tiene: va directo."""
    if rule_id in (REGLA_CAIDA_CONFIRMADA, REGLA_ALARMA_RELOJ):
        es_caida_confirmada = rule_id == REGLA_CAIDA_CONFIRMADA
        es_caida_reloj = (kind or "").strip().lower() == KIND_CAIDA
        return P2_CAIDA if es_caida_confirmada or es_caida_reloj else None
    return {
        REGLA_INACTIVIDAD: P3_INACTIVIDAD,
        REGLA_SALIDA_INESPERADA: P4_GEOCERCA,
    }.get(rule_id)


def protocolo_para_alerta(
    rule_id: str, kind: str | None, activos: Collection[str]
) -> Protocolo | None:
    """Protocolo que atiende la alerta si está activo (`P2`, `P3`, `P4`).

    `None` si la alerta no tiene protocolo (por ejemplo `watch_alarm` con
    `kind=sos`, que sigue yendo directa al familiar) o si no está activo.
    """
    protocolo = _candidato(rule_id, kind)
    if protocolo is None or protocolo.codigo not in activos:
        return None
    return protocolo


def protocolo_de_atributos(atributos: Mapping[str, str]) -> Protocolo:
    """Protocolo de los `sessionAttributes`; `EstadoInvalido` si no se conoce."""
    protocolo = _POR_VERSION.get(atributos.get(_CLAVE_VERSION, ""))
    if protocolo is None:
        raise EstadoInvalido("Estado de la conversación no válido.")
    return protocolo
