"""Pruebas reales del 27/11: vocativos y cantidad en lo que ha comido."""

import pytest

from core.comida import VOCATIVOS, comio_poco, limpiar_comida


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("Pues he comido unas lentejas, hija", "lentejas"),
        ("lentejas hija mía", "lentejas"),
        ("hombre, unas lentejas", "lentejas"),
        ("lentejas, cariño", "lentejas"),
        ("sopa, mujer", "sopa"),
        ("pescado guapa", "pescado"),
        ("fruta bonita", "fruta"),
        ("hija", None),
        ("lentejas muy poquito", "lentejas"),
    ],
)
def test_limpiar_comida_quita_vocativos(texto: str, esperado: str | None) -> None:
    assert limpiar_comida(texto) == esperado


def test_los_vocativos_estan_normalizados() -> None:
    for palabra in VOCATIVOS:
        assert palabra == palabra.lower()
        assert palabra.isascii()


@pytest.mark.parametrize(
    "texto",
    ["sí, pero muy poquito", "poco", "casi nada", "apenas he probado", "poca cosa"],
)
def test_comio_poco(texto: str) -> None:
    assert comio_poco(texto)


@pytest.mark.parametrize(
    "texto", ["", "sí", "un poco de sopa y fruta", "poquito de pan", "lentejas"]
)
def test_no_comio_poco(texto: str) -> None:
    assert not comio_poco(texto)
