"""P2 Caída: preguntas literales del documento de VitaPlus como árbol de datos.

Hay seis salidas: `no_fall` y `fall_ok` no escalan; `fall_help` avisa a la
familia; `fall_cannot_get_up`, `fall_unwell` y `no_response` avisan con
urgencia (las dos últimas piden validación humana y emergencias si procede).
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
    Cierre,
    salida,
)
from core.protocolos.modelo import Escalado, Nodo, Protocolo
from core.protocolos.validacion import validar
from core.riesgo import TipoRiesgo

__all__ = ["P2_CAIDA"]

_CODIGO = "p2"
_FALL_OK = Cierre(
    tu=(
        "De acuerdo, {nombre}. Me alegro de que no necesites ayuda. Lo dejo "
        "apuntado. Si te encuentras peor, llama al 112. Hasta luego."
    ),
    usted=(
        "De acuerdo, {nombre}. Me alegro de que no necesite ayuda. Lo dejo "
        "apuntado. Si se encuentra peor, llame al 112. Hasta luego."
    ),
)

_NODOS = (
    Nodo(
        id="p2_caido",
        indicador="caida_confirmada",
        tipo=TipoRespuesta.SI_NO,
        texto_tu="¿Te has caído?",
        texto_usted="¿Se ha caído?",
        transiciones={"si": "p2_levantarse", "no": "no_fall"},
        si_no_entiende="no_response",
        riesgos_absorbidos=frozenset({TipoRiesgo.FALL}),
        frases_si=(
            "me he caído",
            "me caí",
            "me he vuelto a caer",
            "me he resbalado",
            "me he tropezado",
            "me he dado un golpe",
        ),
        frases_no=("no me he caído", "no me caí", "no me he resbalado"),
    ),
    Nodo(
        id="p2_levantarse",
        indicador="puede_levantarse",
        tipo=TipoRespuesta.SI_NO,
        texto_tu="¿Puedes levantarte?",
        texto_usted="¿Puede levantarse?",
        transiciones={"si": "p2_como", "no": "fall_cannot_get_up"},
        si_no_entiende="fall_cannot_get_up",
        riesgos_absorbidos=frozenset({TipoRiesgo.FALL}),
        frases_si=(
            "puedo levantarme",
            "me puedo levantar",
            "ya me he levantado",
            "me he levantado",
        ),
        frases_no=(
            "no puedo levantarme",
            "no me puedo levantar",
            "no consigo levantarme",
            "no puedo moverme",
            "no me he levantado",
            "no me he podido levantar",
            "no he podido levantarme",
            "no me he movido",
            "no me puedo mover",
            "estoy en el suelo",
            "sigo en el suelo",
        ),
    ),
    Nodo(
        id="p2_como",
        indicador="estado_tras_caida",
        tipo=TipoRespuesta.ANIMO,
        texto_tu="¿Cómo te encuentras?",
        texto_usted="¿Cómo se encuentra?",
        transiciones={"bien": "p2_ayuda", "regular": "p2_ayuda", "mal": "fall_unwell"},
        si_no_entiende="p2_ayuda",
    ),
    Nodo(
        id="p2_ayuda",
        indicador="necesita_ayuda",
        tipo=TipoRespuesta.SI_NO,
        texto_tu="¿Necesitas ayuda?",
        texto_usted="¿Necesita ayuda?",
        transiciones={"si": "fall_help", "no": "fall_ok"},
        si_no_entiende="no_response",
        riesgos_absorbidos=frozenset({TipoRiesgo.OTHER}),
        frases_si=FRASES_AYUDA_SI,
        frases_no=FRASES_AYUDA_NO,
    ),
)

_SALIDAS = (
    salida(_CODIGO, "no_fall", Escalado.NONE, BIEN_APUNTADO),
    salida(_CODIGO, "fall_ok", Escalado.NONE, _FALL_OK),
    salida(_CODIGO, "fall_help", Escalado.FAMILY, AVISO_FAMILIA_LLAMA),
    salida(_CODIGO, "fall_cannot_get_up", Escalado.FAMILY_URGENT, AVISO_URGENTE),
    salida(
        _CODIGO,
        "fall_unwell",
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

P2_CAIDA = validar(
    Protocolo(
        codigo="P2",
        proposito="protocol_fall",
        version="p2-caida-v1",
        intro_tu="Gracias, {nombre}. Hemos detectado una posible caída.",
        intro_usted="Gracias, {nombre}. Hemos detectado una posible caída.",
        inicial="p2_caido",
        nodos=_NODOS,
        salidas=_SALIDAS,
        salida_riesgo="fall_unwell",
        salida_error="no_response",
    )
)
