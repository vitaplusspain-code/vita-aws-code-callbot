"""Interpretación de las respuestas del mayor: puerto y versión por reglas.

El MVP interpreta con palabras clave. Más adelante entrará un intérprete con
Bedrock detrás del mismo puerto, sin tocar el resto.
"""

import re
from collections.abc import Sequence
from functools import lru_cache
from typing import Protocol

from core.checkin_guion import Pregunta, TipoRespuesta, Trato
from core.normalizar import limpiar_texto, normalizar

__all__ = [
    "LONGITUD_MAXIMA_TEXTO",
    "Interprete",
    "InterpreteDeTipo",
    "InterpreteReglas",
    "interpretar_frases",
    "interpretar_tipo",
]

LONGITUD_MAXIMA_TEXTO = 200


class Interprete(Protocol):
    """Convierte lo que dijo la persona en un valor del guion."""

    def interpretar(self, pregunta: Pregunta, texto: str, trato: Trato) -> str | None:
        """Devuelve el valor (`bien`, `si`, un texto...) o `None` si no entiende.

        No debe lanzar excepciones (si lanza, se trata como no entendido) y
        nunca devuelve texto que se vaya a hablar: solo valores del guion o
        texto libre para guardar.
        """
        ...


# ---- Ánimo -----------------------------------------------------------------

_AUX = r"(?:(?:estoy|me|encuentro|siento|muy|tan|del|todo|demasiado|nada) ){0,3}"
_SIN_QUEJA = re.compile(
    r"\b(?:no me puedo quejar|no me quejo|no puedo quejarme|no hay quejas)\b"
)
_NEGACION_MAL = re.compile(rf"\bno {_AUX}mal\b")
_NEGACION_BIEN = re.compile(rf"\bno {_AUX}bien\b")
_REGULAR = re.compile(
    r"\b(?:regular|mas o menos|asi asi|normal|tirando|ni bien ni mal)\b"
)
_MAL = re.compile(r"\b(?:mal|muy mal|fatal|fatales|horrible|pesimo)\b")
_BIEN = re.compile(
    r"\b(?:bien|estupendo|estupenda|estupendamente|genial|fenomenal|perfecto|"
    r"perfectamente|de maravilla)\b"
)
# En este orden: las negaciones antes que las palabras sueltas.
_REGLAS_ANIMO = (
    ("bien", _SIN_QUEJA),
    ("regular", _NEGACION_MAL),
    ("mal", _NEGACION_BIEN),
    ("regular", _REGULAR),
    ("mal", _MAL),
    ("bien", _BIEN),
)
_CLAUSULAS = re.compile(r"[,;.]+")


def _animo_de_clausula(clausula: str) -> str | None:
    return next((v for v, patron in _REGLAS_ANIMO if patron.search(clausula)), None)


def _interpretar_animo(texto: str) -> str | None:
    """Evalúa por cláusulas (`,;.`): la primera con valor decide."""
    clausulas = (normalizar(c) for c in _CLAUSULAS.split(texto))
    return next((v for c in clausulas if (v := _animo_de_clausula(c))), None)


# ---- Sí / no ---------------------------------------------------------------

_AMBIGUO = re.compile(
    r"\b(?:no se(?! preocup)|no lo se|no me acuerdo|no estoy segur[oa]|"
    r"no sabria decir)\b"
)
_SI_NO = re.compile(
    r"\b(?:(?P<neutro>no (?:se|te) preocup\w*)"
    r"|(?P<no>claro que no|por supuesto que no|que va|ya no|no he comido"
    r"|no ha comido|no comi|no)"
    r"|(?P<si>claro que si|por supuesto|ya he comido|he comido|ha comido"
    r"|comi|si))\b"
)


def _interpretar_si_no(texto: str) -> str | None:
    normalizado = normalizar(texto)
    if _AMBIGUO.search(normalizado):
        return None
    grupos = {m.lastgroup for m in _SI_NO.finditer(normalizado)} - {"neutro"}
    return grupos.pop() if len(grupos) == 1 else None


# ---- Sueño -----------------------------------------------------------------

_DORMIR = r"(?:dormido|descansado|duermo|duerma|dormi)"
# Orden: negaciones y «ni bien ni mal» primero; «mal» fuerte gana a «regular».
_SUENO_ANTES = (
    ("regular", re.compile(r"\bni bien ni mal\b")),
    ("regular", re.compile(rf"\bno (?:he )?{_DORMIR} (?:nada |muy |tan )?mal\b")),
    ("regular", re.compile(r"\bnada mal\b")),
    (
        "mal",
        re.compile(
            r"\bno (?:he |he podido |puedo |consigo |logro )?(?:dormir|dormido|dormi"
            r"|descansar|descansado|descanso|duermo|pegado ojo|conciliar)\b"
        ),
    ),
)
_POCO_BIEN = re.compile(r"\b(?:nada|poco) bien\b")
_SUENO_DESPUES = (
    ("mal", re.compile(r"\b(?:mal|fatal\w*|horrible|pesim\w+)\b")),
    (
        "regular",
        re.compile(
            r"\b(?:regular|mas o menos|asi asi|a ratos|normal|tirando|"
            r"me despert\w+|despiert\w+|interrump\w+)\b"
        ),
    ),
    ("mal", re.compile(r"\b(?:poco|poca|insomnio|desvel\w+)\b")),
    (
        "bien",
        re.compile(
            r"\b(?:bien|genial|estupendamente|perfectamente|de maravilla|"
            r"como un (?:tronco|liron|bebe)|profundamente|del tiron|"
            r"de un tiron|descansad[oa]|toda la noche)\b"
        ),
    ),
)


def _niega_bien(texto: str) -> bool:
    """«No muy bien», «nada bien»: la negación no cruza la coma («no, bien»)."""
    clausulas = [normalizar(c) for c in _CLAUSULAS.split(texto)]
    return any(_NEGACION_BIEN.search(c) or _POCO_BIEN.search(c) for c in clausulas)


def _interpretar_sueno(texto: str) -> str | None:
    """Reglas propias del sueño; si no encaja, las del ánimo («no hay quejas»)."""
    normalizado = normalizar(texto)
    for valor, patron in _SUENO_ANTES:
        if patron.search(normalizado):
            return valor
    if _niega_bien(texto):
        return "mal"
    for valor, patron in _SUENO_DESPUES:
        if patron.search(normalizado):
            return valor
    return _interpretar_animo(texto)


# ---- Incidentes ------------------------------------------------------------

_NADA = re.compile(
    r"\b(?:nada|ninguno|ninguna|ningun\w*|todo bien|todo tranquilo|sin novedad|"
    r"tranquil[oa])\b"
)


def _interpretar_incidente(texto: str) -> str | None:
    """`si`/`no` como el sí/no; «nada» o «todo bien» también cuentan como `no`."""
    valor = _interpretar_si_no(texto)
    if valor is None and _NADA.search(normalizar(texto)):
        return "no"
    return valor


# ---- Texto libre -----------------------------------------------------------


def _interpretar_texto(texto: str) -> str | None:
    """Texto libre: lo no vacío, sin caracteres de control y recortado."""
    return limpiar_texto(texto)[:LONGITUD_MAXIMA_TEXTO].rstrip() or None


# ---- Vocabulario propio de un nodo ----------------------------------------


@lru_cache(maxsize=256)
def _patron_frase(frase: str) -> re.Pattern[str]:
    palabras = normalizar(frase).split()
    cuerpo = " ".join(re.escape(p) for p in palabras)
    return re.compile(rf"\b{cuerpo}\b")


# «todavía no» y «aún no» ya terminan en «no».
_NEGACION_PREVIA = re.compile(r"\bno (?:ya )?$")
_SEPARADOR_CLAUSULAS = re.compile(r"[,;.]+")


def _aciertos(
    texto: str, frases: Sequence[str], valor: str
) -> list[tuple[int, int, str]]:
    """Aciertos de las frases; un «sí» precedido por «no» no cuenta."""
    return [
        (m.start(), m.end(), valor)
        for frase in frases
        if normalizar(frase)
        for m in _patron_frase(frase).finditer(texto)
        if valor != "si" or not _NEGACION_PREVIA.search(texto[: m.start()])
    ]


def _contenido(menor: tuple[int, int, str], mayor: tuple[int, int, str]) -> bool:
    cabe = mayor[0] <= menor[0] and menor[1] <= mayor[1]
    return cabe and (mayor[1] - mayor[0]) > (menor[1] - menor[0])


def interpretar_frases(
    texto: str, frases_si: Sequence[str], frases_no: Sequence[str]
) -> str | None:
    """Sí/no solo por las frases propias del nodo (sin «sí» ni «no» sueltos).

    Gana la frase más larga: «no me puedo levantar» manda sobre «me puedo
    levantar». Se mira cláusula a cláusula (`,;.`): una frase de «sí» precedida
    por «no», «todavía no» o «aún no» en la misma cláusula no cuenta. Si quedan
    frases de los dos valores, o ninguna, devuelve `None`.
    """
    validos: set[str] = set()
    for clausula in _SEPARADOR_CLAUSULAS.split(texto):
        normalizado = normalizar(clausula)
        aciertos = _aciertos(normalizado, frases_si, "si") + _aciertos(
            normalizado, frases_no, "no"
        )
        validos |= {
            a[2] for a in aciertos if not any(_contenido(a, otro) for otro in aciertos)
        }
    return validos.pop() if len(validos) == 1 else None


def interpretar_tipo(
    tipo: TipoRespuesta,
    texto: str,
    trato: Trato,
    *,
    frases_si: Sequence[str] = (),
    frases_no: Sequence[str] = (),
) -> str | None:
    """Valor de la respuesta según el tipo; `None` si no se entiende.

    Con frases propias del nodo, estas mandan; si no encajan, se usa el
    vocabulario general. `trato` no cambia la interpretación (reservado para un
    intérprete con modelo).
    """
    del trato
    if tipo == TipoRespuesta.ANIMO:
        return _interpretar_animo(texto)
    if tipo == TipoRespuesta.SUENO:
        return _interpretar_sueno(texto)
    if tipo == TipoRespuesta.INCIDENTE:
        return _interpretar_incidente(texto)
    if tipo == TipoRespuesta.SI_NO:
        propio = interpretar_frases(texto, frases_si, frases_no)
        return propio or _interpretar_si_no(texto)
    if tipo == TipoRespuesta.TEXTO_LIBRE:
        return _interpretar_texto(texto)
    raise ValueError("tipo de respuesta desconocido")


class InterpreteDeTipo(Protocol):
    """Interpreta por tipo de respuesta y vocabulario del nodo (protocolos)."""

    def interpretar_tipo(
        self,
        tipo: TipoRespuesta,
        texto: str,
        trato: Trato,
        *,
        frases_si: Sequence[str] = (),
        frases_no: Sequence[str] = (),
    ) -> str | None:
        """Como `interpretar_tipo`; si lanza, el motor lo trata como no entendido."""
        ...


class InterpreteReglas:
    """Interpreta con reglas y palabras clave, sin red ni modelos."""

    def interpretar(self, pregunta: Pregunta, texto: str, trato: Trato) -> str | None:
        """Devuelve el valor de la respuesta o `None` si no se entiende."""
        return interpretar_tipo(pregunta.tipo, texto, trato)

    def interpretar_tipo(
        self,
        tipo: TipoRespuesta,
        texto: str,
        trato: Trato,
        *,
        frases_si: Sequence[str] = (),
        frases_no: Sequence[str] = (),
    ) -> str | None:
        """Valor de la respuesta por tipo, con el vocabulario del nodo."""
        return interpretar_tipo(
            tipo, texto, trato, frases_si=frases_si, frases_no=frases_no
        )
