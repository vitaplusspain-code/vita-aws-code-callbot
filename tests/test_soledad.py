import pytest

from core.checkin import EstadoCheckin, avanzar
from core.checkin_guion import Paso, Trato
from core.interprete import InterpreteReglas
from core.soledad import expresa_soledad


@pytest.mark.parametrize(
    "texto",
    [
        "mis hijos no me han llamado",
        "La semana un poco mal, mis hijos no me han llamado",
        "estoy muy sola",
        "Estoy solo",
        "me siento sola",
        "no viene nadie",
        "no me visita nadie",
        "nadie me llama",
        "no tengo a nadie",
        "mi familia no viene nunca",
        "me siento abandonada",
        "tengo mucha soledad",
        "Se han olvidado de mí",
    ],
)
def test_detecta_soledad(texto: str) -> None:
    assert expresa_soledad(texto)


@pytest.mark.parametrize(
    "texto",
    [
        "",
        "bien",
        "no estoy sola, está mi hija",
        "no me siento sola",
        "mi hija me ha llamado",
        "he comido solo sopa",
        "solo quiero descansar",
        "no me ha llamado el médico",
    ],
)
def test_no_detecta_soledad(texto: str) -> None:
    assert not expresa_soledad(texto)


def _avanzar(paso: Paso, texto: str):  # noqa: ANN202
    return avanzar(
        EstadoCheckin(paso), texto, InterpreteReglas(), "Carmen", Trato.USTED
    )


def test_soledad_es_observacion_y_nunca_riesgo() -> None:
    turno = _avanzar(Paso.ANIMO_HOY, "un poco mal, mis hijos no me han llamado")

    codigos = [o.indicator_code for o in turno.observaciones]
    assert codigos == ["animo_hoy", "animo_motivo", "soledad"]
    assert turno.senal_riesgo is None
    assert not turno.terminado
    assert "112" not in turno.texto_a_decir
    assert turno.texto_a_decir.startswith("Gracias por contármelo. Siento que")


def test_soledad_sin_respuesta_a_la_pregunta_no_repite_ni_dice_no_entendido() -> None:
    turno = _avanzar(Paso.ANIMO_HOY, "estoy muy sola")

    assert [o.indicator_code for o in turno.observaciones] == ["soledad"]
    assert "no le he entendido" not in turno.texto_a_decir
    assert turno.estado.paso is Paso.SUENO


def test_soledad_con_tuteo() -> None:
    turno = avanzar(
        EstadoCheckin(Paso.SUENO),
        "mal, no viene nadie",
        InterpreteReglas(),
        "Luis",
        Trato.TU,
    )

    assert "Siento que te sientas así." in turno.texto_a_decir
