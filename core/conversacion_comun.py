"""Tipos y textos comunes de la conversación con la persona mayor.

Los usan los protocolos (P2, P3, P4), el handler de Lex y los adaptadores sin
depender del guion de la conversación diaria: quien sustituya ese guion no
toca este módulo.
"""

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Protocol

from core.errores import TratoInvalido
from core.riesgo import SenalRiesgo

__all__ = [
    "TEXTOS",
    "EstadoConversacion",
    "Observacion",
    "TextosTrato",
    "TipoRespuesta",
    "Trato",
    "Turno",
    "trato_o_usted",
    "trato_valido",
]


class Trato(StrEnum):
    """Forma de tratamiento (`callbot_profile.address_form`)."""

    USTED = "usted"
    TU = "tu"


class TipoRespuesta(StrEnum):
    """Cómo se interpreta la respuesta a una pregunta."""

    ANIMO = "animo"
    SUENO = "sueno"
    INCIDENTE = "incidente"
    SI_NO = "si_no"
    TEXTO_LIBRE = "texto_libre"


@dataclass(frozen=True)
class TextosTrato:
    """Textos fijos de un trato; `{nombre}` se rellena al decirlos.

    `urgencia` y `autolesion` son cierres completos (sin despedida normal).
    `cierre_error` se dice, sin nombre, si algo falla y no se puede seguir.
    """

    saludo: str
    no_entendido: str
    despedida: str
    urgencia: str
    autolesion: str
    cierre_error: str


# Pendiente de validar con VitaPlus (criterio clínico)
_URGENCIA_USTED = (
    "Si es una urgencia, cuelgue y llame al 112 ahora mismo. "
    "Repito: llame al 112. Gracias, {nombre}."
)
_URGENCIA_TU = (
    "Si es una urgencia, cuelga y llama al 112 ahora mismo. "
    "Repito: llama al 112. Gracias, {nombre}."
)
_AUTOLESION_USTED = (
    "Siento mucho que se sienta así. Puede llamar ahora al 024, donde le "
    "atenderán a cualquier hora. Si está en peligro, llame al 112. "
    "Gracias por contármelo, {nombre}."
)
_AUTOLESION_TU = (
    "Siento mucho que te sientas así. Puedes llamar ahora al 024, donde te "
    "atenderán a cualquier hora. Si estás en peligro, llama al 112. "
    "Gracias por contármelo, {nombre}."
)

# Pendiente de validar con VitaPlus
_CIERRE_ERROR_USTED = (
    "Lo siento, ha habido un problema y no puedo seguir hablando ahora. "
    "Si necesita ayuda urgente, llame al 112. Si piensa en hacerse daño, "
    "llame al 024. Hasta luego."
)
_CIERRE_ERROR_TU = (
    "Lo siento, ha habido un problema y no puedo seguir hablando ahora. "
    "Si necesitas ayuda urgente, llama al 112. Si piensas en hacerte daño, "
    "llama al 024. Hasta luego."
)

TEXTOS: dict[Trato, TextosTrato] = {
    Trato.USTED: TextosTrato(
        saludo="Qué bien oírle, {nombre}. Le llamo para saber qué tal está.",
        no_entendido="Perdone, no le he entendido.",
        despedida="Muchas gracias, {nombre}. Que tenga un buen día. Hasta mañana.",
        urgencia=_URGENCIA_USTED,
        autolesion=_AUTOLESION_USTED,
        cierre_error=_CIERRE_ERROR_USTED,
    ),
    Trato.TU: TextosTrato(
        saludo="Qué bien oírte, {nombre}. Te llamo para saber qué tal estás.",
        no_entendido="Perdona, no te he entendido.",
        despedida="Muchas gracias, {nombre}. Que tengas un buen día. Hasta mañana.",
        urgencia=_URGENCIA_TU,
        autolesion=_AUTOLESION_TU,
        cierre_error=_CIERRE_ERROR_TU,
    ),
}


class EstadoConversacion(Protocol):
    """Lo que un `Turno` necesita saber del estado de cada conversación."""

    @property
    def terminado(self) -> bool:
        """Indica si la conversación ya acabó."""
        ...

    @property
    def intentos(self) -> int:
        """Fallos seguidos en la pregunta actual."""
        ...

    def a_atributos(self) -> dict[str, str]:
        """Serializa el estado a `sessionAttributes` de Lex."""
        ...


@dataclass(frozen=True)
class Observacion:
    """Dato a guardar; lleva lo que dijo la persona, que es dato de salud."""

    indicator_code: str
    value_code: str | None = field(repr=False)
    value_text: str | None = field(repr=False)
    verbatim: str = field(repr=False)


@dataclass(frozen=True)
class Turno:
    """Resultado de un turno: qué decir, nuevo estado y qué guardar.

    `senal_riesgo` con el turno sin terminar es una señal sin urgencia
    (`needs_help`): se registra y la conversación sigue.
    """

    estado: EstadoConversacion
    texto_a_decir: str = field(repr=False)
    observaciones: tuple[Observacion, ...] = ()
    senal_riesgo: SenalRiesgo | None = None

    @property
    def terminado(self) -> bool:
        """Indica si la conversación acabó con este turno."""
        return self.estado.terminado


def trato_valido(trato: Trato | str) -> Trato:
    """Trato válido o `TratoInvalido`."""
    try:
        return Trato(trato)
    except ValueError:
        raise TratoInvalido("El trato no es válido.") from None


def trato_o_usted(trato: Trato | str) -> Trato:
    """Trato válido o, si no lo es, usted."""
    try:
        return trato_valido(trato)
    except TratoInvalido:
        return Trato.USTED
