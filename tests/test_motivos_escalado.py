"""Textos que se dicen al familiar cuando un protocolo escala (decisión 47: de tú)."""

import re
import xml.etree.ElementTree as ET

import pytest

from core.mensaje import construir_mensaje_escalado
from core.motivos import (
    FRASE_ESCALADO_GENERICA,
    FRASES_ESCALADO,
    texto_detalle_escalado,
)
from core.protocolos.catalogo import PROTOCOLOS
from core.protocolos.modelo import Escalado

PERSONA = "Carmen"
FAMILIAR = "Francisco"
# Texto a voz por bloque de «Reproducir mensaje» de Connect (3000 caracteres).
LIMITE_TTS = 3000
PROHIBIDAS = r"\b(dosis|mg|tome|tomar|deje de|diagnóstic\w*|ibuprofeno)\b"
TRANQUILIZADORAS = (
    r"\bno es grave\b|\bno pasa nada\b|\btranquil\w+|\bsin importancia\b"
    r"|\bfalsa alarma\b"
)
USTED = r"\b(usted|llame|contacte|acérquese)\b"


def _claves_con_escalado() -> dict[str, Escalado]:
    return {
        f"{p.codigo.lower()}_{s.codigo}": s.escalado
        for p in PROTOCOLOS.values()
        for s in p.salidas
        if s.escalado is not Escalado.NONE
    }


def test_hay_texto_para_cada_salida_que_escala_y_solo_para_ellas() -> None:
    # Las `p7_*` son los motivos de un check-in de Nova, no salidas de protocolo.
    protocolos = {c for c in FRASES_ESCALADO if not c.startswith("p7_")}
    assert protocolos == set(_claves_con_escalado())


def test_las_claves_coinciden_con_el_codigo_del_motor() -> None:
    for protocolo in PROTOCOLOS.values():
        for salida in protocolo.salidas:
            if salida.escalado is not Escalado.NONE:
                assert salida.codigo_texto_familiar in FRASES_ESCALADO


def test_el_catalogo_es_inmutable() -> None:
    with pytest.raises(TypeError):
        FRASES_ESCALADO["x"] = "otra"  # type: ignore[index]


def test_el_texto_de_no_puede_levantarse_es_el_acordado() -> None:
    texto = texto_detalle_escalado("p2_fall_cannot_get_up", PERSONA, urgente=True)

    assert texto == (
        "Hemos llamado a Carmen porque se ha detectado una posible caída y nos "
        "ha dicho que no puede levantarse. Te recomendamos que contactes con "
        "Carmen ahora mismo o te acerques a donde esté. Si crees que es una "
        "urgencia, llama al 112. Si quieres escuchar el mensaje otra vez, pulsa 1."
    )


def test_sin_respuesta_dice_que_no_ha_contestado_a_la_llamada() -> None:
    texto = texto_detalle_escalado("p2_no_response", PERSONA, urgente=True)

    assert "no ha contestado a nuestra llamada" in texto


@pytest.mark.parametrize("clave", sorted(_claves_con_escalado()))
def test_cada_texto_cumple_los_guardarrailes(clave: str) -> None:
    urgente = _claves_con_escalado()[clave] is Escalado.FAMILY_URGENT
    texto = texto_detalle_escalado(clave, PERSONA, urgente=urgente)

    assert texto.startswith("Hemos llamado a Carmen")
    assert "112" in texto
    assert texto.endswith("pulsa 1.")
    assert "{" not in texto
    assert not re.search(r"\b(no|sin)\b[^.]*\bemergencia", texto.lower())
    assert re.search(PROHIBIDAS, texto.lower()) is None
    assert re.search(TRANQUILIZADORAS, texto.lower()) is None
    assert re.search(USTED, texto.lower()) is None
    assert len(texto) < LIMITE_TTS


def test_los_textos_urgentes_piden_contactar_ahora_mismo() -> None:
    for clave, nivel in _claves_con_escalado().items():
        texto = texto_detalle_escalado(clave, PERSONA, urgente=True)
        if nivel is Escalado.FAMILY_URGENT:
            assert "ahora mismo" in texto, clave


def test_p4_remite_a_la_aplicacion_sin_leer_la_ubicacion() -> None:
    p4 = [c for c in FRASES_ESCALADO if c.startswith("p4_")]

    assert "p4_risk" in p4
    for clave in p4:
        texto = FRASES_ESCALADO[clave]
        assert "última ubicación en la aplicación de VitaPlus" in texto


def test_fuera_de_p4_no_se_habla_de_ubicacion() -> None:
    for clave, texto in FRASES_ESCALADO.items():
        if not clave.startswith("p4_"):
            assert "ubicación" not in texto


def test_un_codigo_desconocido_usa_el_texto_generico() -> None:
    urgente = texto_detalle_escalado("otro", PERSONA, urgente=True)
    normal = texto_detalle_escalado(None, PERSONA, urgente=False)

    assert urgente.startswith(FRASE_ESCALADO_GENERICA.format(persona=PERSONA))
    assert "ahora mismo" in urgente
    assert "ahora mismo" not in normal
    assert "112" in urgente and "112" in normal


def test_un_nombre_con_llaves_no_se_vuelve_a_interpretar() -> None:
    texto = texto_detalle_escalado("p2_no_response", "{persona}", urgente=True)

    assert texto.count("{persona}") == 2


def test_el_mensaje_lleva_saludo_y_detalle_en_ssml() -> None:
    mensaje = construir_mensaje_escalado(
        "p3_no_response", PERSONA, FAMILIAR, urgente=True
    )

    saludo = "".join(ET.fromstring(mensaje.saludo).itertext())
    detalle = "".join(ET.fromstring(mensaje.detalle).itertext())
    assert FAMILIAR in saludo
    assert "VITA" in saludo
    assert detalle == texto_detalle_escalado("p3_no_response", PERSONA, urgente=True)


def test_el_mensaje_escapa_los_nombres() -> None:
    mensaje = construir_mensaje_escalado("p2_no_response", "A&B", "C<D", urgente=True)

    assert "A&amp;B" in mensaje.detalle
    assert "C&lt;D" in mensaje.saludo
