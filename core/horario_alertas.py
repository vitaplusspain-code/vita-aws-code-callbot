"""Horario de las llamadas por alerta con protocolo (decisión 50).

De 21:00 a 09:00 (hora de Madrid) la caída y la geocerca siguen llamando a la
persona; la inactividad solo se registra, porque casi siempre es sueño. El
inicio de la noche se puede mover pasándolo como argumento (los handlers lo
leen de `INICIO_NOCHE`); sin él se usa `HORA_INICIO_NOCHE`.
"""

from datetime import datetime, time
from zoneinfo import ZoneInfo

from core.lanzador import ZONA_HORARIA

__all__ = [
    "HORA_FIN_NOCHE",
    "HORA_INICIO_NOCHE",
    "PROTOCOLOS_SOLO_DE_DIA",
    "es_noche",
    "llamar_a_la_persona",
]

# Por defecto la noche empieza a las 21:00 (incluida) y acaba a las 09:00 (excluida).
HORA_INICIO_NOCHE = time(21, 0)
HORA_FIN_NOCHE = time(9, 0)
# Códigos de protocolo que de noche no llaman a la persona (P3 inactividad).
PROTOCOLOS_SOLO_DE_DIA = frozenset({"P3"})

_MADRID = ZoneInfo(ZONA_HORARIA)


def es_noche(ahora: datetime, inicio_noche: time = HORA_INICIO_NOCHE) -> bool:
    """Indica si `ahora` cae entre `inicio_noche` (21:00) y las 09:00 de Madrid."""
    if ahora.tzinfo is None:
        raise ValueError("`ahora` necesita zona horaria.")
    hora = ahora.astimezone(_MADRID).time()
    return hora >= inicio_noche or hora < HORA_FIN_NOCHE


def llamar_a_la_persona(
    codigo_protocolo: str,
    ahora: datetime,
    inicio_noche: time = HORA_INICIO_NOCHE,
) -> bool:
    """Indica si el protocolo (`P2`, `P3`, `P4`) llama a la persona a esta hora."""
    solo_de_dia = codigo_protocolo in PROTOCOLOS_SOLO_DE_DIA
    return not (solo_de_dia and es_noche(ahora, inicio_noche))
