"""Motivo que la persona da junto a su respuesta («regular, me duele la rodilla»)."""

import re

from core.normalizar import limpiar_texto

__all__ = ["detalle_motivo"]

_MINIMO_PALABRAS_MOTIVO = 3
_PALABRA = re.compile(r"[^\W_]+")
# El motivo es lo que va tras la primera coma o tras «porque», «pero», «es que».
_SEPARADOR = re.compile(r"\s*[,;.]\s*|\s+(?:porque|pero|es que|ya que)\s+")


def detalle_motivo(texto: str) -> str | None:
    """Motivo ya dicho tras la respuesta; `None` si no hay o es muy corto.

    Con menos de tres palabras («mal, la verdad») no basta y se hace la
    repregunta de seguimiento.
    """
    partes = _SEPARADOR.split(limpiar_texto(texto), maxsplit=1)
    if len(partes) < 2:
        return None
    palabras = _PALABRA.findall(partes[1])
    if len(palabras) < _MINIMO_PALABRAS_MOTIVO:
        return None
    return partes[1].strip(" ,;.")
