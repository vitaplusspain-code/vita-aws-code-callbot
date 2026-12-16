"""Interruptor `PRUEBAS_ACTIVAS` de `POST /pruebas`: falla cerrado."""

import pytest

from handlers.config import VAR_LLAMADAS_ACTIVAS, VAR_PRUEBAS_ACTIVAS, pruebas_activas


@pytest.mark.parametrize("valor", ["true", "TRUE", " True ", "\ttRuE\n"])
def test_acepta_solo_true(valor: str) -> None:
    assert pruebas_activas({VAR_PRUEBAS_ACTIVAS: valor}) is True


@pytest.mark.parametrize("valor", ["", "false", "1", "yes", "si", "truee", " "])
def test_cualquier_otro_valor_es_apagado(valor: str) -> None:
    assert pruebas_activas({VAR_PRUEBAS_ACTIVAS: valor}) is False


def test_ausente_es_apagado() -> None:
    assert pruebas_activas({}) is False


def test_no_depende_de_llamadas_activas() -> None:
    assert pruebas_activas({VAR_LLAMADAS_ACTIVAS: "true"}) is False
