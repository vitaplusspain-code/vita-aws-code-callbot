"""Horarios configurables (decisión 60: el MVP no tiene límites de hora).

Variables: `FRANJA_HORA_INICIO`, `FRANJA_HORA_FIN`, `NOCHE_P3_ACTIVA`,
`INICIO_NOCHE` y `FIN_NOCHE`. Sin ellas, el MVP: franja 00:00-23:59 y P3 sin
regla de noche. Los valores de producción van en `PRODUCCION`.
"""

import logging
from datetime import time

import pytest

from handlers.config import (
    VAR_FIN_NOCHE,
    VAR_FRANJA_HORA_FIN,
    VAR_FRANJA_HORA_INICIO,
    VAR_INICIO_NOCHE,
    VAR_NOCHE_P3_ACTIVA,
    fin_noche,
    franja_hora_fin,
    franja_hora_inicio,
    inicio_noche,
    noche_p3_activa,
)

_LOGGER = "handlers.config"
PRODUCCION = {
    VAR_FRANJA_HORA_INICIO: "09:00",
    VAR_FRANJA_HORA_FIN: "20:45",
    VAR_NOCHE_P3_ACTIVA: "true",
    VAR_INICIO_NOCHE: "21:00",
    VAR_FIN_NOCHE: "09:00",
}
HORAS_INVALIDAS = ["24:00", "9:30", "20:45:00", "20.45", "abc", "20:60", "٢٠:٤٥"]
# Una configuración presente pero inválida no abre las 24 h: cierra a producción.
FRANJA_SEGURA = (time(9, 0), time(20, 45))


def test_los_nombres_de_las_variables() -> None:
    assert VAR_FRANJA_HORA_INICIO == "FRANJA_HORA_INICIO"
    assert VAR_FRANJA_HORA_FIN == "FRANJA_HORA_FIN"
    assert VAR_NOCHE_P3_ACTIVA == "NOCHE_P3_ACTIVA"
    assert VAR_INICIO_NOCHE == "INICIO_NOCHE"
    assert VAR_FIN_NOCHE == "FIN_NOCHE"


def test_sin_variables_valen_los_valores_del_mvp() -> None:
    assert franja_hora_inicio({}) == time(0, 0)
    assert franja_hora_fin({}) == time(23, 59)
    assert noche_p3_activa({}) is False
    assert inicio_noche({}) == time(21, 0)
    assert fin_noche({}) == time(9, 0)


@pytest.mark.parametrize("valor", ["", "   "])
def test_vacio_es_el_valor_por_defecto_sin_aviso(
    valor: str, caplog: pytest.LogCaptureFixture
) -> None:
    entorno = dict.fromkeys(PRODUCCION, valor)

    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        assert franja_hora_inicio(entorno) == time(0, 0)
        assert franja_hora_fin(entorno) == time(23, 59)
        assert noche_p3_activa(entorno) is False
        assert inicio_noche(entorno) == time(21, 0)
        assert fin_noche(entorno) == time(9, 0)

    assert caplog.text == ""


@pytest.mark.parametrize(
    ("valor", "esperado"),
    [
        ("00:00", time(0, 0)),
        ("09:00", time(9, 0)),
        (" 12:30 ", time(12, 30)),
        ("23:58", time(23, 58)),
    ],
)
def test_franja_hora_inicio_acepta_todo_el_dia(valor: str, esperado: time) -> None:
    assert franja_hora_inicio({VAR_FRANJA_HORA_INICIO: valor}) == esperado


@pytest.mark.parametrize(
    ("valor", "esperado"),
    [
        ("00:01", time(0, 1)),
        ("20:45", time(20, 45)),
        ("22:30", time(22, 30)),
        (" 21:15 ", time(21, 15)),
        ("23:59", time(23, 59)),
    ],
)
def test_franja_hora_fin_acepta_todo_el_dia(valor: str, esperado: time) -> None:
    assert franja_hora_fin({VAR_FRANJA_HORA_FIN: valor}) == esperado


@pytest.mark.parametrize("valor", HORAS_INVALIDAS)
def test_franja_hora_inicio_invalida_cierra_a_produccion_y_avisa_sin_el_valor(
    valor: str, caplog: pytest.LogCaptureFixture
) -> None:
    entorno = {VAR_FRANJA_HORA_INICIO: valor}

    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        franja = (franja_hora_inicio(entorno), franja_hora_fin(entorno))

    assert franja == FRANJA_SEGURA
    assert "franja_hora_inicio_invalida" in caplog.text
    assert valor not in caplog.text
    assert all(r.levelno == logging.ERROR for r in caplog.records)


@pytest.mark.parametrize("valor", HORAS_INVALIDAS)
def test_franja_hora_fin_invalida_cierra_a_produccion_y_avisa_sin_el_valor(
    valor: str, caplog: pytest.LogCaptureFixture
) -> None:
    entorno = {VAR_FRANJA_HORA_FIN: valor}

    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        franja = (franja_hora_inicio(entorno), franja_hora_fin(entorno))

    assert franja == FRANJA_SEGURA
    assert "franja_hora_fin_invalida" in caplog.text
    assert valor not in caplog.text
    assert all(r.levelno == logging.ERROR for r in caplog.records)


@pytest.mark.parametrize(
    ("inicio", "fin"), [("20:45", "09:00"), ("09:00", "09:00"), ("23:59", "00:00")]
)
def test_inicio_no_menor_que_fin_cierra_a_produccion_y_avisa(
    inicio: str, fin: str, caplog: pytest.LogCaptureFixture
) -> None:
    entorno = {VAR_FRANJA_HORA_INICIO: inicio, VAR_FRANJA_HORA_FIN: fin}

    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        assert franja_hora_inicio(entorno) == time(9, 0)
        assert franja_hora_fin(entorno) == time(20, 45)

    assert "franja_horas_incoherentes" in caplog.text
    assert all(r.levelno == logging.ERROR for r in caplog.records)


def test_inicio_solo_se_compara_con_el_fin_efectivo() -> None:
    # Fin ausente (23:59): un inicio de 20:00 es válido.
    assert franja_hora_inicio({VAR_FRANJA_HORA_INICIO: "20:00"}) == time(20, 0)
    # Inicio ausente (00:00): un fin de 00:01 es válido.
    assert franja_hora_fin({VAR_FRANJA_HORA_FIN: "00:01"}) == time(0, 1)


def test_la_franja_de_produccion_es_valida() -> None:
    assert franja_hora_inicio(PRODUCCION) == time(9, 0)
    assert franja_hora_fin(PRODUCCION) == time(20, 45)


@pytest.mark.parametrize(
    ("valor", "esperado"),
    [
        ("true", True),
        ("TRUE", True),
        (" True ", True),
        ("false", False),
        ("False", False),
        ("", False),
    ],
)
def test_noche_p3_activa_solo_con_true(valor: str, esperado: bool) -> None:
    assert noche_p3_activa({VAR_NOCHE_P3_ACTIVA: valor}) is esperado


@pytest.mark.parametrize("valor", ["1", "yes", "si", "on", "verdadero", "truee"])
def test_noche_p3_activa_invalida_respeta_la_noche_y_avisa_sin_el_valor(
    valor: str, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        assert noche_p3_activa({VAR_NOCHE_P3_ACTIVA: valor}) is True

    assert caplog.messages == ["noche_p3_activa_invalida"]
    assert caplog.records[0].levelno == logging.ERROR


@pytest.mark.parametrize(
    ("valor", "esperado"),
    [("00:00", time(0, 0)), ("20:45", time(20, 45)), ("23:59", time(23, 59))],
)
def test_inicio_noche_acepta_cualquier_hora(valor: str, esperado: time) -> None:
    assert inicio_noche({VAR_INICIO_NOCHE: valor}) == esperado


@pytest.mark.parametrize(
    ("valor", "esperado"),
    [("00:00", time(0, 0)), ("07:30", time(7, 30)), ("23:59", time(23, 59))],
)
def test_fin_noche_acepta_cualquier_hora(valor: str, esperado: time) -> None:
    assert fin_noche({VAR_FIN_NOCHE: valor}) == esperado


@pytest.mark.parametrize("valor", HORAS_INVALIDAS)
def test_inicio_noche_invalido_usa_el_defecto_y_avisa_sin_el_valor(
    valor: str, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        resultado = inicio_noche({VAR_INICIO_NOCHE: valor})

    assert resultado == time(21, 0)
    assert "inicio_noche_invalido" in caplog.text
    assert valor not in caplog.text


@pytest.mark.parametrize("valor", HORAS_INVALIDAS)
def test_fin_noche_invalido_usa_el_defecto_y_avisa_sin_el_valor(
    valor: str, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        resultado = fin_noche({VAR_FIN_NOCHE: valor})

    assert resultado == time(9, 0)
    assert "fin_noche_invalido" in caplog.text
    assert valor not in caplog.text


def test_la_noche_es_independiente_de_la_franja() -> None:
    # El MVP (franja hasta 23:59) puede activar la noche de P3 sin conflicto.
    entorno = {VAR_NOCHE_P3_ACTIVA: "true", VAR_INICIO_NOCHE: "21:00"}

    assert franja_hora_fin(entorno) == time(23, 59)
    assert inicio_noche(entorno) == time(21, 0)


def test_los_valores_de_produccion_son_validos() -> None:
    assert noche_p3_activa(PRODUCCION) is True
    assert inicio_noche(PRODUCCION) == time(21, 0)
    assert fin_noche(PRODUCCION) == time(9, 0)
