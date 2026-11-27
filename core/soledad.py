"""Soledad que cuenta la persona: observación, nunca urgencia ni 112.

Criterio conservador: solo frases claras («estoy muy sola», «mis hijos no me
han llamado», «no viene nadie»). Un falso positivo solo añade una observación
y un acuse amable; el detector de riesgo no interviene.

TODO(producción): la frase se guarda literal en el MVP (decisión 52);
minimización y retención según el consentimiento.
"""

import re

from core.normalizar import normalizar

__all__ = ["expresa_soledad"]

_MUY = r"(?:(?:muy|tan|mas|bastante|un poco|demasiado|siempre) )?"
_FAMILIA = r"(?:hij[oa]s?|niet[oa]s?|famili\w+|sobrin\w+|herman\w+|amig\w+|vecin\w+)"
_NO_ESTA_SOLA = re.compile(
    r"\bno (?:estoy|me siento|me encuentro|vivo) (?:\w+ )?sol[oa]s?\b"
)
_PATRONES = re.compile(
    "|".join(
        (
            rf"\b(?:estoy|me siento|me encuentro|vivo|me quedo) {_MUY}sol[oa]s?\b",
            rf"\b{_FAMILIA}(?: \w+){{0,3}} no (?:me )?(?:ha |han )?"
            r"(?:llam\w+|visit\w+|escrib\w+|vien\w+|acuerd\w+|hacen caso)\b",
            r"\bnadie (?:me )?(?:ha )?"
            r"(?:llama|llamo|llamado|visita|viene|escribe|se acuerda|hace caso)\b",
            r"\bno (?:me )?(?:llama|visita|escribe|viene) nadie\b",
            r"\bno (?:tengo a nadie|hablo con nadie)\b",
            r"\bme siento abandonad[oa]\b",
            r"\bse (?:han|ha) olvidado de mi\b",
            r"\bsin compania\b",
            r"\bsoledad\b",
        )
    )
)


def expresa_soledad(texto: str) -> bool:
    """Indica si la frase dice con claridad que la persona se siente sola."""
    normalizado = normalizar(texto)
    if _NO_ESTA_SOLA.search(normalizado):
        return False
    return _PATRONES.search(normalizado) is not None
