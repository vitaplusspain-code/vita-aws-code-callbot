import pytest

from core.checkin_guion import GUION, TipoRespuesta, Trato
from core.interprete import (
    InterpreteReglas,
    interpretar_frases,
    interpretar_tipo,
)

_CAIDO_SI = ("me he caído", "me caí")
_CAIDO_NO = ("no me he caído", "no me caí")
_LEVANTARSE_SI = ("puedo levantarme", "me puedo levantar", "ya me he levantado")
_LEVANTARSE_NO = (
    "no puedo levantarme",
    "no me puedo levantar",
    "estoy en el suelo",
)


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("sí", "si"),
        ("no", "no"),
        ("bla bla", None),
        ("no sé", None),
        ("", None),
    ],
)
def test_si_no_sin_vocabulario_se_comporta_como_antes(
    texto: str, esperado: str | None
) -> None:
    assert interpretar_tipo(TipoRespuesta.SI_NO, texto, Trato.TU) == esperado


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [("muy bien", "bien"), ("regular", "regular"), ("fatal", "mal"), ("hola", None)],
)
def test_animo(texto: str, esperado: str | None) -> None:
    assert interpretar_tipo(TipoRespuesta.ANIMO, texto, Trato.TU) == esperado


def test_texto_libre_se_limpia() -> None:
    resultado = interpretar_tipo(TipoRespuesta.TEXTO_LIBRE, "  paella  ", Trato.TU)

    assert resultado == "paella"


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("me he caído", "si"),
        ("Sí, me he caído", "si"),
        ("me caí en el baño", "si"),
        ("no me he caído", "no"),
        ("No, no me caí", "no"),
        ("sí", "si"),
        ("no", "no"),
    ],
)
def test_vocabulario_de_p2_caido(texto: str, esperado: str) -> None:
    resultado = interpretar_tipo(
        TipoRespuesta.SI_NO,
        texto,
        Trato.TU,
        frases_si=_CAIDO_SI,
        frases_no=_CAIDO_NO,
    )

    assert resultado == esperado


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("no puedo levantarme", "no"),
        ("no me puedo levantar", "no"),
        ("estoy en el suelo", "no"),
        ("puedo levantarme", "si"),
        ("me puedo levantar sola", "si"),
        ("ya me he levantado", "si"),
    ],
)
def test_vocabulario_de_p2_levantarse(texto: str, esperado: str) -> None:
    resultado = interpretar_tipo(
        TipoRespuesta.SI_NO,
        texto,
        Trato.TU,
        frases_si=_LEVANTARSE_SI,
        frases_no=_LEVANTARSE_NO,
    )

    assert resultado == esperado


def test_la_frase_mas_larga_gana_a_la_que_contiene() -> None:
    resultado = interpretar_frases(
        "no me puedo levantar", _LEVANTARSE_SI, _LEVANTARSE_NO
    )

    assert resultado == "no"


def test_frases_contradictorias_no_se_entienden() -> None:
    texto = "me he caído, no me he caído"

    assert interpretar_frases(texto, _CAIDO_SI, _CAIDO_NO) is None


def test_sin_frases_que_encajen_devuelve_none() -> None:
    assert interpretar_frases("hola", _CAIDO_SI, _CAIDO_NO) is None
    assert interpretar_frases("hola", (), ()) is None


def test_las_frases_exigen_palabras_completas() -> None:
    assert interpretar_frases("mecaí", ("me caí",), ()) is None
    assert interpretar_frases("me caíamos", ("me caí",), ()) is None


def test_el_interprete_de_reglas_sigue_delegando() -> None:
    pregunta = next(p for p in GUION if p.tipo is TipoRespuesta.SI_NO)

    resultado = InterpreteReglas().interpretar(pregunta, "sí", Trato.USTED)

    assert resultado == "si"


def test_el_interprete_de_reglas_ofrece_interpretar_tipo() -> None:
    resultado = InterpreteReglas().interpretar_tipo(
        TipoRespuesta.SI_NO, "me caí", Trato.TU, frases_si=_CAIDO_SI
    )

    assert resultado == "si"


def test_tipo_desconocido_lanza() -> None:
    with pytest.raises(ValueError, match="tipo de respuesta"):
        interpretar_tipo("raro", "hola", Trato.TU)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "texto",
    ["no me he levantado", "todavía no me he levantado", "aún no me he levantado"],
)
def test_una_frase_si_precedida_por_no_no_cuenta(texto: str) -> None:
    assert interpretar_frases(texto, ("me he levantado",), ()) is None


def test_la_negacion_solo_vale_en_la_misma_clausula() -> None:
    texto = "no, me he levantado"

    assert interpretar_frases(texto, ("me he levantado",), ()) == "si"


def test_la_negacion_no_afecta_a_las_frases_no() -> None:
    assert interpretar_frases("no me he levantado", (), ("no me he levantado",)) == "no"
