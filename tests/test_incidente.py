import pytest

from core.incidente import detalle_incidente, quitar_negaciones, senal_de_ayuda
from core.riesgo import TipoRiesgo, detectar_riesgo


@pytest.mark.parametrize(
    "texto",
    [
        "me he golpeado el brazo con la puerta",
        "se me ha caído la olla",
        "necesito que me traigan el pan",
        "me hace falta alguien para la compra",
        "me he cortado un poco",
    ],
)
def test_senal_de_ayuda_sin_urgencia(texto: str) -> None:
    senal = senal_de_ayuda(texto)

    assert senal is not None
    assert senal.kind is TipoRiesgo.NEEDS_HELP
    assert senal.verbatim == texto
    # Lo que no es urgencia no debe pasar por el detector de urgencias.
    assert detectar_riesgo(texto) is None


@pytest.mark.parametrize("texto", ["", "un susto con el gas", "no, nada", "sí"])
def test_sin_senal_de_ayuda(texto: str) -> None:
    assert senal_de_ayuda(texto) is None


def test_senal_de_ayuda_recorta_la_frase() -> None:
    senal = senal_de_ayuda("me he golpeado " + "x" * 2000)

    assert senal is not None
    assert len(senal.verbatim) == 1000


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("sí, me he golpeado el brazo", "me he golpeado el brazo"),
        ("Pues sí, claro, se me ha caído la olla", "se me ha caído la olla"),
        ("sí", None),
        ("sí, un susto", None),
        ("", None),
    ],
)
def test_detalle_incidente(texto: str, esperado: str | None) -> None:
    assert detalle_incidente(texto) == esperado


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("No, no necesito ayuda", "No,"),
        ("no me he caído ni nada", ""),
        ("No me he caído, socorro", ", socorro"),
        ("no necesito ayuda, me he caído", ", me he caído"),
        ("Ninguna caída, todo bien", ", todo bien"),
        ("no me hace falta ayuda pero no puedo respirar", "pero no puedo respirar"),
        ("sí, me he caído", "sí, me he caído"),
        ("me caí ayer", "me caí ayer"),
        ("no me caigo nunca", "no me caigo nunca"),
        ("", ""),
    ],
)
def test_quitar_negaciones(texto: str, esperado: str) -> None:
    assert quitar_negaciones(texto) == esperado
