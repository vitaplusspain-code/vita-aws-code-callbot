import re
from types import MappingProxyType

import pytest

from core.motivos import (
    FRASE_ALARMA_RELOJ,
    FRASE_GENERICA,
    FRASES_POR_REGLA,
    REGLA_ALARMA_RELOJ,
    VERSION_GUION,
    texto_detalle,
    texto_saludo,
)

PERSONA = "Carmen"
FAMILIAR = "Francisco"
FRASES_PRUEBA = MappingProxyType({"sos": "{persona} ha pulsado el botón de ayuda."})
TRANQUILIZADORAS = (
    r"\bno es grave\b|\bno pasa nada\b|\btranquil\w+|\bsin importancia\b"
    r"|\bfalsa alarma\b"
)
PROHIBIDAS = r"\b(dosis|mg|tome|tomar|deje de|diagnóstic\w*|ibuprofeno)\b"


def _detalles() -> list[str]:
    """Detalle de cada frase del catálogo, de la genérica y de las del reloj."""
    reglas = [*FRASES_POR_REGLA, "regla-desconocida"]
    detalles = [texto_detalle(regla, PERSONA) for regla in reglas]
    detalles += [
        texto_detalle(REGLA_ALARMA_RELOJ, PERSONA, tipo_alerta=tipo)
        for tipo in ("sos", "fall", None)
    ]
    return detalles


def _todos() -> list[str]:
    return [texto_saludo(FAMILIAR), *_detalles()]


def test_el_catalogo_es_inmutable() -> None:
    with pytest.raises(TypeError):
        FRASES_POR_REGLA["x"] = "otra"  # type: ignore[index]


def test_la_version_del_guion_es_aviso_v3() -> None:
    assert VERSION_GUION == "aviso-v4"


def test_el_saludo_es_el_texto_acordado() -> None:
    assert texto_saludo(FAMILIAR) == (
        "Hola, buenas. Soy VITA, la asistente de inteligencia artificial de "
        "VitaPlus, y te llamo con un aviso para Francisco. Si eres tú, "
        "pulsa 1, por favor."
    )


def test_el_detalle_es_la_frase_y_el_cierre_acordados() -> None:
    assert texto_detalle("regla-desconocida", PERSONA) == (
        "Hemos recibido una alerta importante de tu familiar Carmen. "
        "Te recomendamos que hables con Carmen lo antes posible. "
        "Si crees que es una urgencia, llama al 112. "
        "Si quieres escuchar el mensaje otra vez, pulsa 1."
    )


@pytest.mark.parametrize(
    "fragmento", ["VITA", "inteligencia artificial", "VitaPlus", "pulsa 1"]
)
def test_el_saludo_se_identifica_y_pide_confirmar_la_identidad(fragmento: str) -> None:
    assert fragmento in texto_saludo(FAMILIAR)


def test_el_saludo_nombra_al_familiar() -> None:
    assert FAMILIAR in texto_saludo(FAMILIAR)


@pytest.mark.parametrize("fragmento", ["112", "pulsa 1"])
def test_cada_detalle_deriva_al_112_y_ofrece_repetir(fragmento: str) -> None:
    for detalle in _detalles():
        assert fragmento in detalle


def test_cada_detalle_nombra_a_la_persona() -> None:
    for detalle in _detalles():
        assert PERSONA in detalle


def test_ningun_texto_dice_que_no_es_una_emergencia() -> None:
    for texto in _todos():
        assert not re.search(r"\b(no|sin)\b[^.]*\bemergencia", texto.lower())


@pytest.mark.parametrize(
    "texto", ["conocimiento de emergencia", "Antonio y la emergencia"]
)
def test_la_negacion_prohibida_no_casa_con_palabras_que_contienen_no(
    texto: str,
) -> None:
    assert not re.search(r"\b(no|sin)\b[^.]*\bemergencia", texto.lower())


def test_ningun_texto_tranquiliza_de_mas() -> None:
    for texto in _todos():
        assert re.search(TRANQUILIZADORAS, texto.lower()) is None


def test_cada_detalle_menciona_el_112() -> None:
    detalles = [
        texto_detalle(REGLA_ALARMA_RELOJ, PERSONA, tipo_alerta=tipo)
        for tipo in ("sos", "fall", None)
    ]
    detalles.append(texto_detalle("regla-desconocida", PERSONA))

    assert len(detalles) == 4
    assert all("112" in detalle for detalle in detalles)


def test_ningun_texto_da_consejos_medicos() -> None:
    for texto in _todos():
        assert re.search(PROHIBIDAS, texto.lower()) is None


def test_una_regla_desconocida_usa_la_frase_generica() -> None:
    detalle = texto_detalle("regla-desconocida", PERSONA)

    assert detalle.startswith(FRASE_GENERICA.format(persona=PERSONA))


def test_una_regla_del_catalogo_usa_su_frase() -> None:
    detalle = texto_detalle("sos", PERSONA, frases=FRASES_PRUEBA)

    assert detalle.startswith("Carmen ha pulsado el botón de ayuda.")


def test_el_saludo_no_revela_nada_de_la_persona_ni_del_motivo() -> None:
    saludo = texto_saludo(FAMILIAR)

    assert PERSONA not in saludo
    assert "alerta" not in saludo.lower()


def test_nombres_con_llaves_no_rompen_las_plantillas() -> None:
    assert "{0}" in texto_saludo("{0}")
    assert "{persona}" in texto_detalle("x", "{persona}")
    assert "{familiar}" in texto_detalle("sos", "{familiar}", frases=FRASES_PRUEBA)


def test_no_quedan_marcadores_sin_sustituir() -> None:
    for texto in _todos():
        assert "{" not in texto
        assert "}" not in texto


def test_una_frase_con_marcadores_desconocidos_no_rompe_el_detalle() -> None:
    frases = MappingProxyType({"r": "Aviso {x} de {persona}."})

    assert texto_detalle("r", PERSONA, frases=frases).startswith("Aviso {x} de Carmen.")


def test_las_frases_del_catalogo_solo_usan_el_marcador_persona() -> None:
    for frase in [*FRASES_POR_REGLA.values(), FRASE_GENERICA]:
        assert set(re.findall(r"\{[^}]*\}", frase)) <= {"{persona}"}


# --- frase según el tipo de alerta del reloj ----------------------------------


@pytest.mark.parametrize(
    ("tipo", "frase"),
    [
        (
            "sos",
            "Tu familiar Carmen acaba de pulsar el botón de emergencia de su reloj.",
        ),
        ("fall", "El reloj de tu familiar Carmen ha detectado una posible caída."),
    ],
)
def test_watch_alarm_con_tipo_valido_dice_que_ha_pasado(tipo: str, frase: str) -> None:
    detalle = texto_detalle("watch_alarm", PERSONA, tipo_alerta=tipo)

    assert detalle.startswith(frase + " Te recomendamos")
    assert "112" in detalle


@pytest.mark.parametrize("tipo", [None, "", "otra", "SOS", "sos ", "1"])
def test_watch_alarm_sin_tipo_valido_dice_alerta_del_reloj(tipo: str | None) -> None:
    detalle = texto_detalle("watch_alarm", PERSONA, tipo_alerta=tipo)

    assert detalle.startswith("El reloj de tu familiar Carmen ha enviado una alerta.")
    assert FRASE_ALARMA_RELOJ.format(persona=PERSONA) in detalle


def test_watch_alarm_sin_indicar_tipo_dice_alerta_del_reloj() -> None:
    assert texto_detalle("watch_alarm", PERSONA).startswith(
        "El reloj de tu familiar Carmen ha enviado una alerta."
    )


@pytest.mark.parametrize("regla", ["fall_confirmed", "regla-desconocida"])
def test_otra_regla_ignora_el_tipo_y_usa_la_generica(regla: str) -> None:
    detalle = texto_detalle(regla, PERSONA, tipo_alerta="sos")

    assert detalle.startswith(FRASE_GENERICA.format(persona=PERSONA))


def test_el_catalogo_de_reglas_manda_sobre_la_alarma_del_reloj() -> None:
    frases = MappingProxyType({"watch_alarm": "{persona} necesita ayuda."})

    detalle = texto_detalle("watch_alarm", PERSONA, frases, tipo_alerta="sos")

    assert detalle.startswith("Carmen necesita ayuda.")


def test_un_nombre_con_llaves_no_se_reinterpreta_en_la_frase_del_reloj() -> None:
    detalle = texto_detalle("watch_alarm", "{persona}", tipo_alerta="sos")

    assert detalle.startswith("Tu familiar {persona} acaba de pulsar")
