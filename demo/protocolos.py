"""Los protocolos de la demo (P2 caída, P3 inactividad, P4 salida de zona).

Solo datos y textos: qué alerta simulada se abre para cada uno y cómo se
traducen a lenguaje llano los códigos que guarda el callbot. No importa nada
del callbot (en el contenedor solo está `demo/`).
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any

__all__ = [
    "ESCALADOS",
    "HITO_AVISO",
    "HITO_COMPANIA",
    "HITOS",
    "PROPOSITOS_PROTOCOLO",
    "PROTOCOLOS",
    "REGLA_CAIDA_RELOJ",
    "REGLA_INACTIVIDAD",
    "REGLA_SALIDA_INESPERADA",
    "Protocolo",
    "protocolo_por_hito",
    "texto_escalado",
    "texto_salida",
]

# Los `rule_id` deben coincidir con `core/protocolos/catalogo.py` (el core está
# en otra rama): un test lo comprueba en cuanto el módulo esté integrado.
REGLA_CAIDA_RELOJ = "watch_alarm"
# Provisional: depende de la respuesta de Jaime (J1) sobre el `rule_id` real.
REGLA_INACTIVIDAD = "inactivity"
REGLA_SALIDA_INESPERADA = "unexpected_exit"

PROPOSITO_CAIDA = "protocol_fall"
PROPOSITO_INACTIVIDAD = "protocol_inactivity"
PROPOSITO_GEOCERCA = "protocol_geofence"
PROPOSITOS_PROTOCOLO = (PROPOSITO_CAIDA, PROPOSITO_INACTIVIDAD, PROPOSITO_GEOCERCA)

HITO_AVISO = "Hito 1 · Aviso urgente al familiar (SOS)"
HITO_COMPANIA = "Hito 2 · Llamada del abuelit@"


@dataclass(frozen=True)
class Protocolo:
    """Un protocolo: la alerta simulada que lo dispara y su texto en pantalla."""

    codigo: str
    hito: str
    explicacion: str
    proposito: str
    rule_id: str
    severity: str
    detail: Mapping[str, Any] = field(hash=False)
    motivo: str

    def __post_init__(self) -> None:
        """Copia el detalle en una vista de solo lectura."""
        object.__setattr__(self, "detail", MappingProxyType(dict(self.detail)))


PROTOCOLOS: tuple[Protocolo, ...] = (
    Protocolo(
        codigo="P2",
        hito="P2 · Posible caída",
        explicacion=(
            "El reloj detecta una posible caída: llamamos a la persona mayor, le "
            "preguntamos cómo está y, según lo que conteste, avisamos al familiar."
        ),
        proposito=PROPOSITO_CAIDA,
        rule_id=REGLA_CAIDA_RELOJ,
        severity="critical",
        detail={"kind": "fall"},
        motivo="El reloj ha detectado una caída (demo).",
    ),
    Protocolo(
        codigo="P3",
        hito="P3 · Inactividad prolongada",
        explicacion=(
            "No hay movimiento en casa desde hace tres horas: llamamos a la persona "
            "mayor para comprobar que está bien y avisamos al familiar si hace falta."
        ),
        proposito=PROPOSITO_INACTIVIDAD,
        rule_id=REGLA_INACTIVIDAD,
        severity="high",
        detail={"inactive_minutes": 180},
        motivo="No se detecta actividad desde hace 180 minutos (demo).",
    ),
    Protocolo(
        codigo="P4",
        hito="P4 · Salida de la zona habitual",
        explicacion=(
            "La persona mayor sale de su zona habitual sin que estuviera prevista: "
            "la llamamos para saber si está bien y avisamos al familiar si hace falta."
        ),
        proposito=PROPOSITO_GEOCERCA,
        rule_id=REGLA_SALIDA_INESPERADA,
        severity="high",
        detail={"zone": "casa"},
        motivo="La persona ha salido de su zona habitual (demo).",
    ),
)

HITOS: dict[str, str] = {
    HITO_AVISO: (
        "El reloj detecta un SOS o una caída y llamamos al familiar para contárselo."
    ),
    **{p.hito: p.explicacion for p in PROTOCOLOS},
    HITO_COMPANIA: (
        "Llamamos a la persona mayor, charla con ella y guardamos cómo está."
    ),
}

_SALIDAS: dict[str, dict[str, str]] = {
    PROPOSITO_CAIDA: {
        "no_fall": "No se ha caído",
        "fall_ok": "Se ha caído, pero está bien y no necesita ayuda",
        "fall_help": "Se ha caído y pide ayuda",
        "fall_cannot_get_up": "Se ha caído y no puede levantarse",
        "fall_unwell": "Se ha caído y se encuentra mal",
        "no_response": "No ha respondido",
    },
    PROPOSITO_INACTIVIDAD: {
        "ok": "Está bien",
        "needs_help": "Necesita ayuda",
        "cannot_move": "No puede moverse",
        "urgent": "Situación urgente",
        "no_response": "No ha respondido",
    },
    PROPOSITO_GEOCERCA: {
        "expected_ok": "La salida estaba prevista y está bien",
        "unexpected_controlled": "Salida no prevista, pero la tiene controlada",
        "disoriented": "Muestra desorientación",
        "asks_help": "Pide ayuda para volver",
        "risk": "Señal de urgencia durante la llamada",
        "no_response": "No ha respondido",
    },
}

ESCALADOS = {
    "none": "Sin aviso al familiar",
    "family": "Aviso al familiar",
    "family_urgent": "Aviso urgente al familiar",
}


def protocolo_por_hito(hito: str) -> Protocolo | None:
    """El protocolo de esa opción del desplegable; `None` si es un hito."""
    for protocolo in PROTOCOLOS:
        if protocolo.hito == hito:
            return protocolo
    return None


def texto_salida(proposito: str | None, codigo: str | None) -> str:
    """Salida del protocolo en lenguaje llano (el código tal cual si es nuevo)."""
    if not codigo:
        return "Todavía sin salida"
    return _SALIDAS.get(proposito or "", {}).get(codigo, codigo)


def texto_escalado(codigo: str | None) -> str:
    """Nivel de aviso al familiar en lenguaje llano."""
    if not codigo:
        return "Pendiente de decidir"
    return ESCALADOS.get(codigo, codigo)
