"""Interruptor `PROTOCOLOS_ACTIVOS` y flujo de conversación: fallan cerrado."""

import logging

import pytest

from handlers.config import (
    VAR_FLUJO_CONVERSACION,
    VAR_PROTOCOLOS_ACTIVOS,
    flujo_conversacion_valido,
    protocolos_activos,
)

FLUJO = "b3f1c2d4-1111-4222-8333-444455556666"


def _entorno(protocolos: str | None, flujo: str | None = FLUJO) -> dict[str, str]:
    entorno: dict[str, str] = {}
    if protocolos is not None:
        entorno[VAR_PROTOCOLOS_ACTIVOS] = protocolos
    if flujo is not None:
        entorno[VAR_FLUJO_CONVERSACION] = flujo
    return entorno


@pytest.mark.parametrize(
    ("valor", "esperado"),
    [
        ("P2", {"P2"}),
        ("P3", {"P3"}),
        ("P4", {"P4"}),
        ("P2,P3,P4", {"P2", "P3", "P4"}),
        ("P4,P2", {"P2", "P4"}),
        ("P2,P2", {"P2"}),
        (" P2,P3 ", {"P2", "P3"}),
    ],
)
def test_valores_validos(valor: str, esperado: set[str]) -> None:
    assert protocolos_activos(_entorno(valor)) == frozenset(esperado)


@pytest.mark.parametrize("valor", [None, "", "   "])
def test_vacio_o_ausente_es_sin_protocolos(valor: str | None) -> None:
    assert protocolos_activos(_entorno(valor)) == frozenset()


@pytest.mark.parametrize(
    "valor",
    ["P1", "P5", "P7", "p2", "P2,", ",P2", "P2,,P3", "P2 ,P3", "P2;P3", "P22", "todo"],
)
def test_valor_invalido_falla_cerrado_y_avisa(
    valor: str, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING):
        assert protocolos_activos(_entorno(valor)) == frozenset()

    assert "protocolos_activos_invalido" in caplog.text
    assert valor not in caplog.text


@pytest.mark.parametrize("flujo", [None, "", "   ", "con espacios", "a/b", "x" * 65])
def test_sin_flujo_valido_los_protocolos_no_se_activan(
    flujo: str | None, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING):
        assert protocolos_activos(_entorno("P2", flujo)) == frozenset()

    assert "flujo_conversacion_invalido" in caplog.text


def test_sin_protocolos_no_hace_falta_flujo(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.WARNING):
        assert protocolos_activos(_entorno("", None)) == frozenset()

    assert caplog.text == ""


@pytest.mark.parametrize(
    ("flujo", "valido"),
    [(FLUJO, True), ("abc-123", True), ("", False), ("a b", False), ("é", False)],
)
def test_flujo_conversacion_valido(flujo: str, valido: bool) -> None:
    assert flujo_conversacion_valido(flujo) is valido
