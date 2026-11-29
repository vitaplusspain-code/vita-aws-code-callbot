"""Horas configurables: `FRANJA_HORA_FIN` e `INICIO_NOCHE` (hotfix 1.0.1)."""

import logging
from datetime import time

import pytest

from handlers.config import (
    VAR_FRANJA_HORA_FIN,
    VAR_INICIO_NOCHE,
    franja_hora_fin,
    inicio_noche,
)

_LOGGER = "handlers.config"


def test_los_nombres_de_las_variables() -> None:
    assert VAR_FRANJA_HORA_FIN == "FRANJA_HORA_FIN"
    assert VAR_INICIO_NOCHE == "INICIO_NOCHE"


def test_sin_variables_valen_los_valores_por_defecto() -> None:
    assert franja_hora_fin({}) == time(20, 45)
    assert inicio_noche({}) == time(21, 0)


@pytest.mark.parametrize("valor", ["", "   "])
def test_vacio_es_el_valor_por_defecto_sin_aviso(
    valor: str, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        assert franja_hora_fin({VAR_FRANJA_HORA_FIN: valor}) == time(20, 45)
        assert inicio_noche({VAR_INICIO_NOCHE: valor}) == time(21, 0)

    assert caplog.text == ""


@pytest.mark.parametrize(
    ("valor", "esperado"),
    [
        ("18:00", time(18, 0)),
        ("22:30", time(22, 30)),
        ("23:30", time(23, 30)),
        (" 21:15 ", time(21, 15)),
    ],
)
def test_franja_hora_fin_acepta_el_rango(valor: str, esperado: time) -> None:
    assert franja_hora_fin({VAR_FRANJA_HORA_FIN: valor}) == esperado


@pytest.mark.parametrize(
    "valor",
    ["17:59", "23:31", "24:00", "9:30", "20:45:00", "20.45", "abc", "20:60", "٢٠:٤٥"],
)
def test_franja_hora_fin_invalida_usa_el_defecto_y_avisa_sin_el_valor(
    valor: str, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        resultado = franja_hora_fin({VAR_FRANJA_HORA_FIN: valor})

    assert resultado == time(20, 45)
    assert "franja_hora_fin_invalida" in caplog.text
    assert valor not in caplog.text


@pytest.mark.parametrize(
    ("valor", "esperado"),
    [("20:45", time(20, 45)), ("23:00", time(23, 0)), ("23:59", time(23, 59))],
)
def test_inicio_noche_acepta_el_rango(valor: str, esperado: time) -> None:
    assert inicio_noche({VAR_INICIO_NOCHE: valor}) == esperado


@pytest.mark.parametrize("valor", ["19:59", "24:00", "00:00", "9:00", "x", "21:5"])
def test_inicio_noche_invalido_usa_el_defecto_y_avisa_sin_el_valor(
    valor: str, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        resultado = inicio_noche({VAR_INICIO_NOCHE: valor})

    assert resultado == time(21, 0)
    assert "inicio_noche_invalido" in caplog.text
    assert valor not in caplog.text


def test_inicio_noche_no_puede_ser_antes_que_la_franja_hora_fin(
    caplog: pytest.LogCaptureFixture,
) -> None:
    entorno = {VAR_FRANJA_HORA_FIN: "22:30", VAR_INICIO_NOCHE: "22:00"}

    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        resultado = inicio_noche(entorno)

    assert resultado == time(21, 0)
    assert "inicio_noche_invalido" in caplog.text


def test_inicio_noche_igual_a_la_franja_hora_fin_vale() -> None:
    entorno = {VAR_FRANJA_HORA_FIN: "22:30", VAR_INICIO_NOCHE: "22:30"}

    assert inicio_noche(entorno) == time(22, 30)


def test_la_demo_de_noche_es_valida() -> None:
    entorno = {VAR_FRANJA_HORA_FIN: "22:30", VAR_INICIO_NOCHE: "23:00"}

    assert franja_hora_fin(entorno) == time(22, 30)
    assert inicio_noche(entorno) == time(23, 0)


def test_inicio_noche_se_compara_con_la_franja_efectiva_no_con_la_cruda() -> None:
    # Franja inválida (cae al defecto 20:45): 20:50 ya es válido para la noche.
    entorno = {VAR_FRANJA_HORA_FIN: "99:99", VAR_INICIO_NOCHE: "20:50"}

    assert inicio_noche(entorno) == time(20, 50)
