"""Actividad que se propone al despedirse (protocolo P7).

En el MVP es una constante de actividades genéricas y seguras, elegida de forma
determinista por (persona, fecha): la misma persona oye la misma el mismo día
(si Lex reintenta no cambia) y otra distinta al día siguiente.
"""

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

from core.checkin_guion import Trato

__all__ = ["ACTIVIDADES", "Actividad", "elegir_actividad"]


@dataclass(frozen=True)
class Actividad:
    """Una actividad con su frase en cada trato.

    `exige_estar_bien` marca las que no se proponen si la persona está mal,
    ha dormido mal o ha tenido un incidente (por ejemplo, salir a caminar).
    """

    codigo: str
    texto_usted: str
    texto_tu: str
    exige_estar_bien: bool = False

    def texto(self, trato: Trato) -> str:
        """Frase de la actividad con el trato indicado."""
        return self.texto_tu if trato is Trato.TU else self.texto_usted


# Pendiente de validar con VitaPlus.
ACTIVIDADES: tuple[Actividad, ...] = (
    Actividad(
        "regar_plantas",
        "Si le apetece, hoy podría regar las plantas.",
        "Si te apetece, hoy podrías regar las plantas.",
    ),
    Actividad(
        "leer",
        "Si le apetece, hoy podría leer un rato.",
        "Si te apetece, hoy podrías leer un rato.",
    ),
    Actividad(
        "paseo",
        "Si se encuentra bien, hoy podría dar un paseo corto.",
        "Si te encuentras bien, hoy podrías dar un paseo corto.",
        exige_estar_bien=True,
    ),
    Actividad(
        "radio",
        "Si le apetece, hoy podría escuchar la radio un rato.",
        "Si te apetece, hoy podrías escuchar la radio un rato.",
    ),
    Actividad(
        "llamar",
        "Si le apetece, hoy podría llamar a alguien querido.",
        "Si te apetece, hoy podrías llamar a alguien querido.",
    ),
)


def _indice(persona: str, fecha: date, total: int) -> int:
    clave = f"{persona.strip().casefold()}|{fecha.isoformat()}"
    resumen = hashlib.sha256(clave.encode("utf-8")).digest()
    return int.from_bytes(resumen[:8], "big") % total


def elegir_actividad(
    persona: str,
    fecha: date,
    *,
    evitar_esfuerzo: bool = False,
    aficiones: Sequence[Actividad] = (),
) -> Actividad:
    """Actividad del día para la persona; pura y repetible.

    `evitar_esfuerzo` descarta las que exigen estar bien. `aficiones` es el
    punto donde, más adelante, entrarán las aficiones de la persona leídas de
    la base de datos: si trae alguna, se elige entre ellas (con el mismo filtro)
    y, si el filtro las descarta todas, entre las genéricas.
    """
    for origen in (aficiones, ACTIVIDADES):
        candidatas = [a for a in origen if not (evitar_esfuerzo and a.exige_estar_bien)]
        if candidatas:
            return candidatas[_indice(persona, fecha, len(candidatas))]
    raise ValueError("no hay actividades disponibles")
