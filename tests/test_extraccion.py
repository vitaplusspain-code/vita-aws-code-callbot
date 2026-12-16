import logging
from typing import Any

import pytest

from core.errores import SalidaExtractorInvalida
from core.extraccion import (
    TEXTO_RIESGO_GRAVE,
    Indicador,
    esquema_salida,
    sanear_por_autolesion,
    validar_salida,
)
from core.transcripcion import Rol, Transcripcion, TurnoTranscripcion

CATALOGO = (
    Indicador("sueno", "Cómo ha dormido", "enum", ("bien", "regular", "mal")),
    Indicador("animo_motivo", "Qué le pasa", "text", ()),
)
TRANSCRIPCION = Transcripcion(
    (
        TurnoTranscripcion(Rol.IA, "¿Cómo ha dormido? Dice que tiene tensión alta."),
        TurnoTranscripcion(Rol.MAYOR, "Pues he dormido regular, me desperté mucho."),
        TurnoTranscripcion(Rol.MAYOR, "Estoy triste porque no viene nadie."),
    )
)


def _obs(codigo: str, valor: str, verbatim: str) -> dict[str, str]:
    return {"indicator_code": codigo, "valor": valor, "verbatim": verbatim}


def _salida(*observaciones: Any, **resto: Any) -> dict[str, Any]:
    return {
        "observaciones": list(observaciones),
        "resumen": "Durmió regular.",
        "explicacion": "Se despertó varias veces.",
        "temas_seguimiento": ["sueño"],
        **resto,
    }


def test_acepta_una_observacion_de_enum_con_verbatim_literal() -> None:
    salida = _salida(_obs("sueno", "regular", "he dormido regular"))

    resultado = validar_salida(salida, CATALOGO, TRANSCRIPCION)

    assert len(resultado.observaciones) == 1
    obs = resultado.observaciones[0]
    assert (obs.indicator_code, obs.value_code, obs.value_text) == (
        "sueno",
        "regular",
        None,
    )
    assert obs.verbatim == "he dormido regular"
    assert resultado.descartadas == 0
    assert resultado.resumen == "Durmió regular."
    assert resultado.explicacion == "Se despertó varias veces."
    assert resultado.temas_seguimiento == ("sueño",)


def test_acepta_texto_en_indicador_de_texto() -> None:
    salida = _salida(_obs("animo_motivo", "Se siente sola", "no viene nadie"))

    obs = validar_salida(salida, CATALOGO, TRANSCRIPCION).observaciones[0]

    assert (obs.value_code, obs.value_text) == (None, "Se siente sola")


def test_verbatim_se_compara_sin_tildes_ni_mayusculas_ni_puntuacion() -> None:
    salida = _salida(_obs("sueno", "regular", "Me DESPERTÉ, mucho"))

    resultado = validar_salida(salida, CATALOGO, TRANSCRIPCION)

    assert len(resultado.observaciones) == 1


def test_descarta_indicador_fuera_del_catalogo(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING)
    salida = _salida(_obs("tension", "alta", "tensión alta"))

    resultado = validar_salida(salida, CATALOGO, TRANSCRIPCION)

    assert resultado.observaciones == ()
    assert resultado.descartadas == 1
    assert [r.motivo for r in caplog.records] == ["indicador_desconocido"]
    assert "tension" not in str(caplog.records[0].__dict__)


def test_descarta_verbatim_que_solo_dijo_la_ia(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING)
    salida = _salida(_obs("sueno", "mal", "tensión alta"))

    resultado = validar_salida(salida, CATALOGO, TRANSCRIPCION)

    assert resultado.observaciones == ()
    assert [r.motivo for r in caplog.records] == ["verbatim_no_literal"]
    assert "tensión alta" not in str(caplog.records[0].__dict__)


def test_descarta_verbatim_inventado() -> None:
    salida = _salida(_obs("sueno", "mal", "no he pegado ojo"))

    assert validar_salida(salida, CATALOGO, TRANSCRIPCION).observaciones == ()


def test_el_verbatim_no_puede_cruzar_dos_turnos() -> None:
    salida = _salida(_obs("sueno", "mal", "mucho estoy triste"))

    assert validar_salida(salida, CATALOGO, TRANSCRIPCION).observaciones == ()


def test_el_verbatim_respeta_limites_de_palabra() -> None:
    transcripcion = Transcripcion((TurnoTranscripcion(Rol.MAYOR, "nosotros bien"),))
    salida = _salida(_obs("sueno", "bien", "no"))

    assert validar_salida(salida, CATALOGO, transcripcion).observaciones == ()


@pytest.mark.parametrize("verbatim", ["", "   ", "¿?"])
def test_descarta_verbatim_vacio(verbatim: str) -> None:
    salida = _salida(_obs("sueno", "regular", verbatim))

    assert validar_salida(salida, CATALOGO, TRANSCRIPCION).observaciones == ()


def test_descarta_valor_enum_fuera_de_la_lista() -> None:
    salida = _salida(_obs("sueno", "fatal", "he dormido regular"))

    resultado = validar_salida(salida, CATALOGO, TRANSCRIPCION)

    assert resultado.observaciones == ()
    assert resultado.descartadas == 1


def test_valor_enum_se_normaliza_a_la_forma_del_catalogo() -> None:
    salida = _salida(_obs("sueno", " Regular ", "he dormido regular"))

    obs = validar_salida(salida, CATALOGO, TRANSCRIPCION).observaciones[0]

    assert obs.value_code == "regular"


def test_descarta_texto_vacio_o_demasiado_largo() -> None:
    salida = _salida(
        _obs("animo_motivo", "  ", "no viene nadie"),
        _obs("animo_motivo", "x" * 1001, "no viene nadie"),
    )

    assert validar_salida(salida, CATALOGO, TRANSCRIPCION).descartadas == 2


def test_descarta_elementos_mal_formados_sin_romper_el_resto() -> None:
    salida = _salida(
        "basura",
        {"indicator_code": "sueno"},
        {"indicator_code": 3, "valor": "x", "verbatim": "y"},
        _obs("sueno", "regular", "he dormido regular"),
    )

    resultado = validar_salida(salida, CATALOGO, TRANSCRIPCION)

    assert len(resultado.observaciones) == 1
    assert resultado.descartadas == 3


def test_un_indicador_repetido_se_queda_con_el_primero() -> None:
    salida = _salida(
        _obs("sueno", "regular", "he dormido regular"),
        _obs("sueno", "mal", "me desperté mucho"),
    )

    resultado = validar_salida(salida, CATALOGO, TRANSCRIPCION)

    assert [o.value_code for o in resultado.observaciones] == ["regular"]
    assert resultado.descartadas == 1


def test_resumen_largo_se_recorta_y_temas_se_limpian() -> None:
    salida = _salida(
        resumen="a" * 5000,
        temas_seguimiento=["sueño", "sueño", "  ", 7, "b" * 500, "c", "d", "e", "f"],
    )

    resultado = validar_salida(salida, CATALOGO, TRANSCRIPCION)

    assert len(resultado.resumen) == 4000
    assert resultado.temas_seguimiento[0] == "sueño"
    assert len(resultado.temas_seguimiento) == 5
    assert all(len(t) <= 200 for t in resultado.temas_seguimiento)


def test_campos_opcionales_ausentes_toman_valores_vacios() -> None:
    resultado = validar_salida({"observaciones": []}, CATALOGO, TRANSCRIPCION)

    assert resultado.resumen == ""
    assert resultado.explicacion == ""
    assert resultado.temas_seguimiento == ()


@pytest.mark.parametrize(
    "salida",
    [
        None,
        [],
        "texto",
        {},
        {"observaciones": "no"},
        {"observaciones": [], "resumen": 5},
        {"observaciones": [], "temas_seguimiento": "uno"},
    ],
)
def test_salida_sin_la_forma_minima_lanza_error(salida: Any) -> None:
    with pytest.raises(SalidaExtractorInvalida):
        validar_salida(salida, CATALOGO, TRANSCRIPCION)


def test_esquema_limita_los_codigos_al_catalogo() -> None:
    esquema = esquema_salida(CATALOGO)

    item = esquema["properties"]["observaciones"]["items"]
    assert item["properties"]["indicator_code"]["enum"] == ["sueno", "animo_motivo"]
    assert set(esquema["required"]) == {"observaciones", "resumen"}
    assert set(item["required"]) == {"indicator_code", "valor", "verbatim"}


def test_descarta_verbatim_demasiado_corto() -> None:
    transcripcion = Transcripcion((TurnoTranscripcion(Rol.MAYOR, "Sí, regular."),))
    salida = _salida(_obs("sueno", "regular", "regular"))

    resultado = validar_salida(salida, CATALOGO, transcripcion)

    assert resultado.observaciones == ()
    assert resultado.descartadas == 1


def test_acepta_verbatim_de_tres_palabras_cortas() -> None:
    transcripcion = Transcripcion((TurnoTranscripcion(Rol.MAYOR, "No he podido."),))
    salida = _salida(_obs("sueno", "mal", "no he podido"))

    assert len(validar_salida(salida, CATALOGO, transcripcion).observaciones) == 1


def test_acepta_verbatim_de_una_palabra_larga() -> None:
    transcripcion = Transcripcion(
        (TurnoTranscripcion(Rol.MAYOR, "Estoy desorientada."),)
    )
    salida = _salida(_obs("animo_motivo", "Desorientación", "desorientada"))

    assert len(validar_salida(salida, CATALOGO, transcripcion).observaciones) == 1


def test_descarta_verbatim_que_tambien_dijo_la_ia() -> None:
    transcripcion = Transcripcion(
        (
            TurnoTranscripcion(Rol.IA, "Entonces ha dormido regular esta noche."),
            TurnoTranscripcion(Rol.MAYOR, "Sí, he dormido regular esta noche."),
        )
    )
    salida = _salida(_obs("sueno", "regular", "dormido regular esta noche"))

    assert validar_salida(salida, CATALOGO, transcripcion).observaciones == ()


def test_sanear_por_autolesion_deja_solo_texto_neutro() -> None:
    salida = _salida(
        _obs("sueno", "regular", "he dormido regular"),
        _obs("animo_motivo", "Quiere morirse", "no viene nadie"),
        resumen="Dice: quiero morirme de verdad",
        explicacion="Repite quiero morirme",
        temas_seguimiento=["quiero morirme"],
    )
    resultado = validar_salida(salida, CATALOGO, TRANSCRIPCION)

    saneado = sanear_por_autolesion(resultado)

    assert saneado.resumen == TEXTO_RIESGO_GRAVE
    assert saneado.explicacion == ""
    assert saneado.temas_seguimiento == ()
    assert [o.indicator_code for o in saneado.observaciones] == ["sueno"]
    assert saneado.observaciones[0].verbatim == ""
    assert saneado.observaciones[0].value_text is None
    assert saneado.descartadas == 1
    assert "morir" not in repr(saneado) + saneado.resumen
