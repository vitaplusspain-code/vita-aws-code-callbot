"""P3 Inactividad: la persona lleva un rato sin moverse.

Preguntas: ¿está bien?, ¿puede moverse?, ¿necesita ayuda? El árbol no tiene
memoria: la ayuda y el movimiento tienen un nodo distinto según haya dicho que
está bien o mal.
"""

from core.conversacion_comun import TipoRespuesta
from core.protocolos.construccion import (
    AVISO_FAMILIA_LLAMA,
    AVISO_URGENTE,
    AVISO_URGENTE_MAL,
    BIEN_APUNTADO,
    FRASES_AYUDA_NO,
    FRASES_AYUDA_SI,
    SIN_RESPUESTA,
    salida,
)
from core.protocolos.modelo import Escalado, Nodo, Protocolo
from core.protocolos.validacion import validar
from core.riesgo import TipoRiesgo

__all__ = ["P3_INACTIVIDAD"]

_CODIGO = "p3"
_FRASES_MOVER_SI = ("puedo moverme", "me puedo mover", "me muevo")
_FRASES_MOVER_NO = (
    "no puedo moverme",
    "no me puedo mover",
    "no consigo moverme",
    "no me muevo",
    "no puedo levantarme",
)


def _moverse(id_: str, destino_si: str) -> Nodo:
    return Nodo(
        id=id_,
        indicador="puede_moverse",
        tipo=TipoRespuesta.SI_NO,
        texto_tu="¿Puedes moverte con normalidad?",
        texto_usted="¿Puede moverse con normalidad?",
        transiciones={"si": destino_si, "no": "cannot_move"},
        si_no_entiende="no_response",
        riesgos_absorbidos=frozenset({TipoRiesgo.FALL}),
        frases_si=_FRASES_MOVER_SI,
        frases_no=_FRASES_MOVER_NO,
    )


def _ayuda(id_: str, destino_no: str, destino_si: str) -> Nodo:
    return Nodo(
        id=id_,
        indicador="necesita_ayuda",
        tipo=TipoRespuesta.SI_NO,
        texto_tu="¿Necesitas ayuda?",
        texto_usted="¿Necesita ayuda?",
        transiciones={"si": destino_si, "no": destino_no},
        si_no_entiende="no_response",
        riesgos_absorbidos=frozenset({TipoRiesgo.OTHER}),
        frases_si=FRASES_AYUDA_SI,
        frases_no=FRASES_AYUDA_NO,
    )


_NODOS = (
    Nodo(
        id="p3_bien",
        indicador="inactividad_esta_bien",
        tipo=TipoRespuesta.SI_NO,
        texto_tu="¿Estás bien?",
        texto_usted="¿Está bien?",
        transiciones={"si": "p3_moverse_tras_bien", "no": "p3_moverse_tras_mal"},
        si_no_entiende="no_response",
        frases_si=("estoy bien", "me encuentro bien"),
        frases_no=(
            "no estoy bien",
            "no me encuentro bien",
            "estoy mal",
            "me encuentro mal",
        ),
    ),
    _moverse("p3_moverse_tras_bien", "p3_ayuda_tras_bien"),
    _moverse("p3_moverse_tras_mal", "p3_ayuda_tras_mal"),
    _ayuda("p3_ayuda_tras_bien", destino_no="ok", destino_si="needs_help"),
    _ayuda("p3_ayuda_tras_mal", destino_no="needs_help", destino_si="urgent"),
)

_SALIDAS = (
    salida(_CODIGO, "ok", Escalado.NONE, BIEN_APUNTADO),
    salida(_CODIGO, "needs_help", Escalado.FAMILY, AVISO_FAMILIA_LLAMA),
    salida(_CODIGO, "cannot_move", Escalado.FAMILY_URGENT, AVISO_URGENTE),
    salida(
        _CODIGO,
        "urgent",
        Escalado.FAMILY_URGENT,
        AVISO_URGENTE_MAL,
        validacion_humana=True,
    ),
    salida(
        _CODIGO,
        "no_response",
        Escalado.FAMILY_URGENT,
        SIN_RESPUESTA,
        validacion_humana=True,
    ),
)

P3_INACTIVIDAD = validar(
    Protocolo(
        codigo="P3",
        proposito="protocol_inactivity",
        version="p3-inactividad-v1",
        intro_tu=(
            "Gracias, {nombre}. Hemos detectado un periodo largo sin movimiento."
        ),
        intro_usted=(
            "Gracias, {nombre}. Hemos detectado un periodo largo sin movimiento."
        ),
        inicial="p3_bien",
        nodos=_NODOS,
        salidas=_SALIDAS,
        salida_riesgo="urgent",
        salida_error="no_response",
    )
)
