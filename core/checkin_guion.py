"""Guion de la conversación diaria (`checkin-v2`, protocolo P7): preguntas y textos."""

from dataclasses import dataclass
from enum import StrEnum

from core.conversacion_comun import (
    TEXTOS,
    TextosTrato,
    TipoRespuesta,
    Trato,
)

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
