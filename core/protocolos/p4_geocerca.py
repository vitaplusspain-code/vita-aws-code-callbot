"""P4 Geocerca: la persona ha salido de su zona habitual.

La ubicación no se lee en voz: el familiar la consulta en la app. Preguntas:
¿está todo bien?, ¿sabe dónde está?, ¿necesita ayuda para volver? Si dice que
está bien, sabe dónde está y no necesita ayuda, `expected_ok`; si no está
bien pero lo tiene controlado, `unexpected_controlled` (se informa a la
familia). Pendiente de J1 y J2 (datos de la alerta) para distinguir una salida
prevista de una inesperada.
"""

from core.conversacion_comun import TipoRespuesta
from core.protocolos.construccion import (
    AVISO_URGENTE,
    AVISO_URGENTE_MAL,
    FRASES_AYUDA_NO,
    FRASES_AYUDA_SI,
    SIN_RESPUESTA,
    Cierre,
    salida,
)
from core.protocolos.modelo import Escalado, Nodo, Protocolo
from core.protocolos.validacion import validar
from core.riesgo import TipoRiesgo

__all__ = ["P4_GEOCERCA"]

_CODIGO = "p4"
_TODO_BIEN = Cierre(
    tu="Me alegro de que todo vaya bien, {nombre}. Lo dejo apuntado. Hasta luego.",
    usted="Me alegro de que todo vaya bien, {nombre}. Lo dejo apuntado. Hasta luego.",
)
_AVISO_INFORMATIVO = Cierre(
    tu=(
        "De acuerdo, {nombre}. Aviso a tu familia para que lo sepa. "
        "Si necesitas ayuda, llama al 112. Hasta luego."
    ),
    usted=(
        "De acuerdo, {nombre}. Aviso a su familia para que lo sepa. "
        "Si necesita ayuda, llame al 112. Hasta luego."
    ),
)


_FRASES_AVISAR = (
    "que avisemos a alguien",
    "que avisen a alguien",
    "avisad a alguien",
    "avisad a mi familia",
    "que avisen a mi familia",
)


def _sabe_donde(id_: str, destino_si: str) -> Nodo:
    return Nodo(
        id=id_,
        indicador="sabe_donde_esta",
        tipo=TipoRespuesta.SI_NO,
        texto_tu="¿Sabes dónde estás?",
        texto_usted="¿Sabe dónde está?",
        transiciones={"si": destino_si, "no": "disoriented"},
        si_no_entiende="no_response",
        frases_si=("sé dónde estoy",),
        frases_no=("no se donde estoy", "estoy perdido", "estoy perdida"),
    )


def _ayuda(id_: str, destino_no: str) -> Nodo:
    return Nodo(
        id=id_,
        indicador="pide_ayuda_volver",
        tipo=TipoRespuesta.SI_NO,
        texto_tu="¿Necesitas ayuda para volver o que avisemos a alguien?",
        texto_usted="¿Necesita ayuda para volver o que avisemos a alguien?",
        transiciones={"si": "asks_help", "no": destino_no},
        si_no_entiende="no_response",
        riesgos_absorbidos=frozenset({TipoRiesgo.OTHER}),
        frases_si=(*FRASES_AYUDA_SI, *_FRASES_AVISAR, "quiero volver a casa"),
        frases_no=FRASES_AYUDA_NO,
    )


_NODOS = (
    Nodo(
        id="p4_todo_bien",
        indicador="geocerca_todo_bien",
        tipo=TipoRespuesta.SI_NO,
        texto_tu="¿Está todo bien?",
        texto_usted="¿Está todo bien?",
        transiciones={"si": "p4_sabe_donde_tras_bien", "no": "p4_sabe_donde_tras_mal"},
        si_no_entiende="no_response",
        frases_si=("todo bien", "estoy bien"),
        frases_no=("no estoy bien", "estoy mal", "todo mal"),
    ),
    _sabe_donde("p4_sabe_donde_tras_bien", "p4_ayuda_tras_bien"),
    _sabe_donde("p4_sabe_donde_tras_mal", "p4_ayuda_tras_mal"),
    _ayuda("p4_ayuda_tras_bien", destino_no="expected_ok"),
    _ayuda("p4_ayuda_tras_mal", destino_no="unexpected_controlled"),
)

_SALIDAS = (
    salida(_CODIGO, "expected_ok", Escalado.NONE, _TODO_BIEN),
    salida(_CODIGO, "unexpected_controlled", Escalado.FAMILY, _AVISO_INFORMATIVO),
    salida(
        _CODIGO,
        "disoriented",
        Escalado.FAMILY_URGENT,
        AVISO_URGENTE_MAL,
        validacion_humana=True,
    ),
    salida(_CODIGO, "asks_help", Escalado.FAMILY_URGENT, AVISO_URGENTE),
    salida(
        _CODIGO,
        "risk",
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

P4_GEOCERCA = validar(
    Protocolo(
        codigo="P4",
        proposito="protocol_geofence",
        version="p4-geocerca-v1",
        intro_tu=(
            "Gracias, {nombre}. Hemos detectado que estás fuera de tu zona habitual."
        ),
        intro_usted=(
            "Gracias, {nombre}. Hemos detectado que está fuera de su zona habitual."
        ),
        inicial="p4_todo_bien",
        nodos=_NODOS,
        salidas=_SALIDAS,
        salida_riesgo="risk",
        salida_error="no_response",
    )
)
