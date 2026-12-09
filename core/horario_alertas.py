"""Horario de las llamadas por alerta con protocolo (decisiones 50 y 60).

En producción, de 21:00 a 09:00 (hora de Madrid) la caída y la geocerca siguen
llamando a la persona; la inactividad (P3) solo se registra, porque casi
siempre es sueño. Decisión 60: en el MVP esa regla está apagada y P3 llama a
cualquier hora. Se enciende con `noche_activa=True` (los handlers lo leen de
`NOCHE_P3_ACTIVA`); entonces se aplican `inicio_noche` e `fin_noche` (de
`INICIO_NOCHE` y `FIN_NOCHE`). Sin ellos se usan `HORA_INICIO_NOCHE` y
`HORA_FIN_NOCHE`.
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


def es_noche(
    ahora: datetime,
    inicio_noche: time = HORA_INICIO_NOCHE,
    fin_noche: time = HORA_FIN_NOCHE,
) -> bool:
    """Indica si `ahora` cae entre `inicio_noche` y `fin_noche` de Madrid.

    La noche suele cruzar la medianoche (21:00 a 09:00); si el inicio es
    anterior al fin (01:00 a 06:00) no la cruza. Con inicio igual al fin no hay
    noche.
    """
    if ahora.tzinfo is None:
        raise ValueError("`ahora` necesita zona horaria.")
    hora = ahora.astimezone(_MADRID).time()
    if inicio_noche < fin_noche:
        return inicio_noche <= hora < fin_noche
    if inicio_noche == fin_noche:
        return False
    return hora >= inicio_noche or hora < fin_noche


def llamar_a_la_persona(
    codigo_protocolo: str,
    ahora: datetime,
    inicio_noche: time = HORA_INICIO_NOCHE,
    fin_noche: time = HORA_FIN_NOCHE,
    *,
    noche_activa: bool = False,
) -> bool:
    """Indica si el protocolo (`P2`, `P3`, `P4`) llama a la persona a esta hora.

    Con `noche_activa=False` (MVP) siempre llama; con `True`, P3 no llama de
    noche.
    """
    if not noche_activa:
        return True
    solo_de_dia = codigo_protocolo in PROTOCOLOS_SOLO_DE_DIA
    return not (solo_de_dia and es_noche(ahora, inicio_noche, fin_noche))
