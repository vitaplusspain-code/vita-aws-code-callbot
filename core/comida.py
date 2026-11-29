"""Qué ha comido la persona: quita el relleno de la respuesta y deja el plato."""

import re

from core.normalizar import normalizar

__all__ = [
    "ALIMENTOS",
    "NEGACIONES",
    "NEXOS",
    "PALABRAS_VACIAS",
    "VOCATIVOS",
    "comio_poco",
    "limpiar_comida",
    "plato_claro",
]

# Relleno que se quita en cualquier posición (minúsculas y sin tildes).
PALABRAS_VACIAS = frozenset(
    {
        "si",
        "supuesto",
        "he",
        "ha",
        "comi",
        "comido",
        "hoy",
        "ya",
        "pues",
        "le",
        "digo",
        "verdad",
        "gracias",
        "muy",
        "poquito",
        "poquita",
    }
)
# Trato cariñoso al final o al principio de la frase («lentejas, hija»): no es plato.
VOCATIVOS = frozenset(
    {
        "hija", "hijo", "hijita", "hijito", "carino", "mujer", "hombre", "guapa",
        "guapo", "bonita", "bonito", "maja", "majo", "chica", "chico", "amor",
        "nena", "nene", "senor", "senora", "cielo",
    }
)  # fmt: skip
_POSESIVOS = frozenset({"mia", "mio"})  # «hija mía»
# Relleno que solo se quita al principio, porque al final o dentro es contenido
# («sopa poco», «caldo claro»).
INICIALES = frozenset({"claro", "que", "poco", "bueno"})
# Relleno que se quita en cualquiera de los dos extremos.
EXTREMOS = frozenset({"justo"})
# Arranques que son contenido («lo de siempre», «a la plancha»): no se recortan.
_ARRANQUES_CONTENIDO = (("lo", "de"), ("a", "la"))
# Artículos y nexos: solo se quitan en los extremos, porque dentro del plato
# importan («sopa y fruta», «arroz con pollo»).
NEXOS = frozenset(
    {
        "de",
        "y",
        "a",
        "el",
        "la",
        "lo",
        "los",
        "las",
        "un",
        "una",
        "unos",
        "unas",
        "por",
        "pero",
    }
)
NEGACIONES = frozenset({"no", "nada", "nunca", "tampoco", "ni"})
# Alimentos comunes (minúsculas, sin tildes, singular). Solo con alguno de ellos
# se da por contestada «¿Qué ha comido?»; ante la duda se pregunta.
ALIMENTOS = frozenset(
    {
        "fabada", "pollo", "sopa", "lenteja", "pescado", "ensalada", "pure",
        "tortilla", "arroz", "pasta", "verdura", "fruta", "carne", "caldo",
        "cocido", "garbanzo", "macarron", "filete", "huevo", "yogur", "pan",
        "paella", "merluza", "patata", "chorizo", "jamon", "queso", "cerdo",
        "ternera", "salmon", "judia", "espagueti", "fideo", "crema", "guiso",
        "potaje", "empanada", "croqueta", "manzana", "platano", "naranja",
        "tostada", "galleta", "bocadillo", "sandwich", "pizza", "hamburguesa",
    }
)  # fmt: skip
_PALABRA = re.compile(r"[^\W_]+")


def _sin_repetidas(palabras: list[str]) -> list[str]:
    """Quita las palabras repetidas seguidas, sin distinguir mayúsculas."""
    resultado: list[str] = []
    for palabra in palabras:
        if not resultado or normalizar(resultado[-1]) != normalizar(palabra):
            resultado.append(palabra)
    return resultado


def limpiar_comida(texto: str) -> str | None:
    """Plato que queda tras quitar relleno y repeticiones; `None` si no queda nada.

    Conserva las mayúsculas y tildes originales de las palabras que se quedan.
    """
    palabras = [
        p for p in _PALABRA.findall(texto) if normalizar(p) not in PALABRAS_VACIAS
    ]
    palabras = _sin_repetidas(palabras)
    palabras = _sin_vocativos(palabras)
    if not _empieza_con_contenido(palabras):
        while palabras and normalizar(palabras[0]) in NEXOS | INICIALES | EXTREMOS:
            palabras.pop(0)
    while palabras and normalizar(palabras[-1]) in NEXOS | EXTREMOS:
        palabras.pop()
    return " ".join(palabras) or None


def _sin_vocativos(palabras: list[str]) -> list[str]:
    """Quita los vocativos de los extremos («hija», «hija mía»)."""
    resultado = list(palabras)
    while resultado and normalizar(resultado[0]) in VOCATIVOS:
        resultado.pop(0)
    while resultado and normalizar(resultado[-1]) in VOCATIVOS | _POSESIVOS:
        resultado.pop()
    return resultado


def _empieza_con_contenido(palabras: list[str]) -> bool:
    inicio = tuple(normalizar(p) for p in palabras[:2])
    return inicio in _ARRANQUES_CONTENIDO


# «un poco de sopa» es una forma de hablar, no un matiz de cantidad.
# «Hace poco» (tiempo) tampoco lo es: lo filtran los lookbehind.
_POCO = re.compile(
    r"\b(?:(?<!hace )(?<!hace un )(?<!hace muy )(?:poquit[oa]|poco)(?! de\b)"
    r"|poca cosa|casi nada|apenas)\b"
)


def comio_poco(texto: str) -> bool:
    """Indica si dice que ha comido poco («muy poquito», «casi nada»)."""
    return _POCO.search(normalizar(texto)) is not None


def _singular(palabra: str) -> str:
    """Singular aproximado: quita «s» o «es» finales («lentejas», «macarrones»)."""
    if palabra.endswith("es") and palabra[:-2] in ALIMENTOS:
        return palabra[:-2]
    return palabra[:-1] if palabra.endswith("s") else palabra


def plato_claro(texto: str) -> str | None:
    """Plato si la respuesta lo dice con claridad; `None` ante la duda.

    Exige que quede contenido, que no haya negaciones y que aparezca algún
    alimento conocido: «sí, no mucho» o «sí, a las dos» no cuentan.
    """
    plato = limpiar_comida(texto)
    if plato is None:
        return None
    palabras = [normalizar(p) for p in _PALABRA.findall(plato)]
    if any(p in NEGACIONES for p in palabras):
        return None
    if not any(p in ALIMENTOS or _singular(p) in ALIMENTOS for p in palabras):
        return None
    return plato
