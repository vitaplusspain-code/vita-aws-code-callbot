"""Guion de la conversación diaria (`checkin-v2`, protocolo P7): preguntas y textos."""

from dataclasses import dataclass
from enum import StrEnum

__all__ = [
    "GUION",
    "TEXTOS",
    "VERSION_GUION_CHECKIN",
    "Paso",
    "Pregunta",
    "TextosTrato",
    "TipoRespuesta",
    "Trato",
]

# Se guarda en `callbot_call.script_version`: cambiarla al cambiar el guion.
VERSION_GUION_CHECKIN = "checkin-v2"


class Trato(StrEnum):
    """Forma de tratamiento (`callbot_profile.address_form`)."""

    USTED = "usted"
    TU = "tu"


class Paso(StrEnum):
    """Pregunta que espera respuesta, o `FIN` si la conversación terminó."""

    ANIMO_HOY = "animo_hoy"
    # Ya no está en el guion activo (checkin-v2); el indicador sigue soportado.
    ANIMO_SEMANA = "animo_semana"
    ANIMO_MOTIVO = "animo_motivo"
    SUENO = "sueno"
    SUENO_MOTIVO = "sueno_motivo"
    INCIDENTE = "incidente"
    QUE_INCIDENTE = "incidente_detalle"
    COMIDA = "comida_tomada"
    QUE_COMIDO = "que_ha_comido"
    FIN = "fin"


class TipoRespuesta(StrEnum):
    """Cómo se interpreta la respuesta a una pregunta."""

    ANIMO = "animo"
    SUENO = "sueno"
    INCIDENTE = "incidente"
    SI_NO = "si_no"
    TEXTO_LIBRE = "texto_libre"


@dataclass(frozen=True)
class Pregunta:
    """Una pregunta del guion.

    `solo_si` es `(indicador, valores)`: la pregunta solo se hace si la pregunta
    recién respondida fue ese indicador con uno de esos valores (un `str` o un
    conjunto de ellos).

    `seguimiento` marca las repreguntas del árbol de seguimiento (decisión 51):
    cuentan para el tope por llamada y llevan un `acuse` empático que se dice
    antes de seguir. Añadir una rama es añadir una `Pregunta` al guion.
    """

    paso: Paso
    tipo: TipoRespuesta
    texto_usted: str
    texto_tu: str
    solo_si: tuple[str, str | frozenset[str]] | None = None
    seguimiento: bool = False
    acuse_usted: str = ""
    acuse_tu: str = ""

    def aplica_tras(self, indicador: str, valor: str | None) -> bool:
        """Indica si la pregunta se hace tras responder `indicador` con `valor`."""
        if self.solo_si is None:
            return True
        esperado, valores = self.solo_si
        admitidos = {valores} if isinstance(valores, str) else valores
        return indicador == esperado and valor in admitidos

    def acuse(self, trato: Trato) -> str:
        """Acuse empático de la rama con el trato indicado (vacío si no tiene)."""
        return self.acuse_tu if trato is Trato.TU else self.acuse_usted

    def texto(self, trato: Trato) -> str:
        """Texto de la pregunta con el trato indicado."""
        return self.texto_tu if trato is Trato.TU else self.texto_usted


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


# Pendiente de validar con VitaPlus.
_ACUSE_SEGUIMIENTO = "Vaya, siento oír eso."
_MAL_O_REGULAR = frozenset({"regular", "mal"})

GUION: tuple[Pregunta, ...] = (
    Pregunta(
        Paso.ANIMO_HOY,
        TipoRespuesta.ANIMO,
        "¿Qué tal se encuentra hoy?",
        "¿Qué tal te encuentras hoy?",
    ),
    Pregunta(
        Paso.ANIMO_MOTIVO,
        TipoRespuesta.TEXTO_LIBRE,
        "¿Y eso? ¿Qué le pasa?",
        "¿Y eso? ¿Qué te pasa?",
        solo_si=(Paso.ANIMO_HOY.value, _MAL_O_REGULAR),
        seguimiento=True,
        acuse_usted=_ACUSE_SEGUIMIENTO,
        acuse_tu=_ACUSE_SEGUIMIENTO,
    ),
    Pregunta(
        Paso.SUENO,
        TipoRespuesta.SUENO,
        "¿Y qué tal ha dormido últimamente? ¿Ha descansado bien?",
        "¿Y qué tal has dormido últimamente? ¿Has descansado bien?",
    ),
    Pregunta(
        Paso.SUENO_MOTIVO,
        TipoRespuesta.TEXTO_LIBRE,
        "¿Y qué no le deja descansar?",
        "¿Y qué no te deja descansar?",
        solo_si=(Paso.SUENO.value, _MAL_O_REGULAR),
        seguimiento=True,
        acuse_usted=_ACUSE_SEGUIMIENTO,
        acuse_tu=_ACUSE_SEGUIMIENTO,
    ),
    Pregunta(
        Paso.INCIDENTE,
        TipoRespuesta.INCIDENTE,
        "¿Ha tenido algún susto, alguna caída o necesita ayuda con algo?",
        "¿Has tenido algún susto, alguna caída o necesitas ayuda con algo?",
    ),
    Pregunta(
        Paso.QUE_INCIDENTE,
        TipoRespuesta.TEXTO_LIBRE,
        "¿Qué ha pasado?",
        "¿Qué ha pasado?",
        solo_si=(Paso.INCIDENTE.value, "si"),
    ),
    Pregunta(
        Paso.COMIDA,
        TipoRespuesta.SI_NO,
        "¿Ha comido hoy?",
        "¿Has comido hoy?",
    ),
    Pregunta(
        Paso.QUE_COMIDO,
        TipoRespuesta.TEXTO_LIBRE,
        "¿Qué ha comido?",
        "¿Qué has comido?",
        solo_si=(Paso.COMIDA.value, "si"),
    ),
)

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
    "llame al 024. Hasta mañana."
)
_CIERRE_ERROR_TU = (
    "Lo siento, ha habido un problema y no puedo seguir hablando ahora. "
    "Si necesitas ayuda urgente, llama al 112. Si piensas en hacerte daño, "
    "llama al 024. Hasta mañana."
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
