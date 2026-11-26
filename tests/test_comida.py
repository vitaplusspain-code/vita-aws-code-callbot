import pytest

from core.comida import NEXOS, PALABRAS_VACIAS, limpiar_comida, plato_claro


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("sí he comido hoy fabada justo", "fabada"),
        ("sí", None),
        ("Sí, claro que sí", None),
        ("sí, lentejas con chorizo", "lentejas con chorizo"),
        ("pues fabada fabada le digo", "fabada"),
        ("Un poco de sopa y fruta", "sopa y fruta"),
        ("Sí, he comido unas Lentejas", "Lentejas"),
        ("sopa Sopa", "sopa"),
        ("comí paella", "paella"),
        ("", None),
        ("   ", None),
        ("¡¡...!!", None),
        ("sopa poco", "sopa poco"),
        ("caldo claro", "caldo claro"),
        ("pollo por la noche", "pollo por la noche"),
        ("sí pero poco", None),
        ("sí pero pollo", "pollo"),
        ("lo de siempre", "lo de siempre"),
        ("a la plancha", "a la plancha"),
        ("pollo a la plancha", "pollo a la plancha"),
        ("sí claro que sí", None),
    ],
)
def test_limpiar_comida(texto: str, esperado: str | None) -> None:
    assert limpiar_comida(texto) == esperado


def test_las_palabras_vacias_estan_normalizadas() -> None:
    for palabra in PALABRAS_VACIAS | NEXOS:
        assert palabra == palabra.lower()
        assert palabra.isascii()


@pytest.mark.parametrize(
    "texto",
    [
        "sí, he comido fabada",
        "sí, pollo con patatas",
        "sí he comido hoy fabada justo",
        "sí, lentejas con chorizo",
        "Sí, unas Lentejas",
        "sí, dos huevos",
        "sí, macarrones",
    ],
)
def test_plato_claro_si_se_reconoce(texto: str) -> None:
    assert plato_claro(texto) is not None


@pytest.mark.parametrize(
    "texto",
    [
        "sí muy bien gracias",
        "sí, pero no he comido el postre",
        "sí, no mucho",
        "sí, a las dos",
        "sí",
        "sí, regular",
        "sí, no he comido pollo",
        "sí, nada de pollo",
        "sí, tampoco fabada",
        "",
    ],
)
def test_plato_claro_ante_la_duda_es_none(texto: str) -> None:
    assert plato_claro(texto) is None
