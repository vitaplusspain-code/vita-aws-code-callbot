"""Incidentes que cuenta la persona sin que sea una urgencia.

El detector de riesgo manda siempre y primero: aquí solo se llega con lo que
él no ha marcado. Un golpe leve o una petición de ayuda sin urgencia («necesito
que me traigan el pan») se registran como señal `needs_help`: la llamada sigue.
"""

import re

from core.normalizar import limpiar_texto, normalizar, normalizar_con_posiciones
from core.riesgo import LONGITUD_MAXIMA_VERBATIM, SenalRiesgo, TipoRiesgo

__all__ = [
    "detalle_incidente",
    "quitar_negaciones",
    "senal_de_ayuda",
]

_MINIMO_PALABRAS_DETALLE = 3
_PALABRA = re.compile(r"[^\W_]+")
# Arranque que solo afirma: no es parte de lo que ha pasado.
_AFIRMACION = frozenset({"si", "claro", "pues", "bueno", "ay", "verdad", "mire"})
_PATRONES_AYUDA = re.compile(
    "|".join(
        (
            r"\bnecesito (?:que )?(?:alguien|me|algo|una mano|compania)\b",
            r"\bme hace falta\b",
            r"\bme vendria bien\b",
            r"\bno (?:puedo|consigo|logro) (?:hacer|con|salir|bajar|subir|cocinar"
            r"|limpiar|comprar)\b",
            r"\bno llego a\b",
            r"\bme gustaria que (?:alguien|vengan|vinieran|me)\b",
            r"\bque me (?:ayude|ayuden|acompane\w*|traiga\w*|lleve\w*)\b",
            r"\bme (?:he )?golpe\w+\b",
            r"\bse me (?:ha )?(?:cayo|caido)\b",
            r"\bme (?:he )?(?:hecho dano|quemado|cortado)\b",
        )
    )
)


# La pregunta de incidentes invita a decir «no necesito ayuda» o «no me he
# caído», y el detector de riesgo no entiende negaciones: esas frases darían un
# 112 en falso. Lista cerrada (más larga primero) que solo se quita en el paso
# `incidente`, antes del detector; no es un análisis de negación general. Lo que
# quede («no me he caído, socorro») pasa por el detector como siempre.
_NEGACIONES_INCIDENTE = re.compile(
    "|".join(
        (
            r"\bno me he caido ni nada\b",
            r"\bno me he caido\b",
            r"\bno me cai\b",
            r"\bno he tenido ninguna caida\b",
            r"\bninguna caida\b",
            r"\bni caidas\b",
            r"\bno necesito ayuda\b",
            r"\bno me hace falta ayuda\b",
            r"\bno necesito nada\b",
        )
    )
)


def quitar_negaciones(texto: str) -> str:
    """Texto sin las negaciones exactas de ayuda y de caída (paso `incidente`)."""
    limpio = limpiar_texto(texto)
    normalizado, posiciones = normalizar_con_posiciones(limpio)
    for acierto in reversed(list(_NEGACIONES_INCIDENTE.finditer(normalizado))):
        inicio = posiciones[acierto.start()]
        fin = posiciones[acierto.end() - 1] + 1
        limpio = f"{limpio[:inicio]} {limpio[fin:]}"
    return " ".join(limpio.split())


def senal_de_ayuda(texto: str) -> SenalRiesgo | None:
    """Señal `needs_help` si cuenta un golpe leve o pide algo sin urgencia.

    La frase se guarda literal, con el máximo de cualquier `verbatim` (1000).
    TODO(producción): minimización y retención según el consentimiento
    (decisión 52: en el MVP la frase se guarda entera).
    """
    # «No me hace falta ayuda» no es una petición: se miran sin las negaciones.
    if _PATRONES_AYUDA.search(normalizar(quitar_negaciones(texto))) is None:
        return None
    frase = limpiar_texto(texto)[:LONGITUD_MAXIMA_VERBATIM]
    return SenalRiesgo(TipoRiesgo.NEEDS_HELP, frase)


def detalle_incidente(texto: str) -> str | None:
    """Lo que ha pasado si la respuesta ya lo cuenta; `None` si es solo «sí».

    Quita el «sí, claro…» del principio. Con menos de tres palabras («sí, un
    susto») no basta y se pregunta «¿Qué ha pasado?».
    """
    palabras = _PALABRA.findall(texto)
    while palabras and normalizar(palabras[0]) in _AFIRMACION:
        palabras.pop(0)
    if len(palabras) < _MINIMO_PALABRAS_DETALLE:
        return None
    return " ".join(palabras)
