import json
import logging
from typing import Any

import boto3
import pytest
from botocore.exceptions import BotoCoreError, ConnectTimeoutError
from botocore.stub import Stubber

from adapters.despertador import (
    CONFIG_DESPERTADOR,
    VARIABLE_ARN,
    DespertadorLambda,
    region_del_arn,
)
from core.lanzador import Despertador

ARN = "arn:aws:lambda:eu-central-1:123456789012:function:vita-dev-callbot-conversacion"


def _cliente() -> Any:
    return boto3.client("lambda", region_name="eu-central-1")


def _esperada() -> dict[str, Any]:
    return {
        "FunctionName": ARN,
        "InvocationType": "Event",
        "Payload": json.dumps({"calentar": True}).encode(),
    }


def test_cumple_el_puerto() -> None:
    assert isinstance(DespertadorLambda(_cliente(), ARN), Despertador)


def test_invoca_de_forma_asincrona_con_el_payload_de_calentar() -> None:
    cliente = _cliente()
    with Stubber(cliente) as stub:
        stub.add_response("invoke", {"StatusCode": 202}, _esperada())

        DespertadorLambda(cliente, ARN).despertar()

        stub.assert_no_pending_responses()


def test_un_client_error_se_registra_sin_romper(
    caplog: pytest.LogCaptureFixture,
) -> None:
    cliente = _cliente()
    with Stubber(cliente) as stub:
        stub.add_client_error("invoke", "AccessDeniedException", "secreto")
        with caplog.at_level(logging.INFO):
            DespertadorLambda(cliente, ARN).despertar()

    registro = caplog.records[-1]
    assert registro.levelno == logging.WARNING
    assert registro.getMessage() == "calentar_conversacion_fallo"
    assert registro.codigo == "AccessDeniedException"  # type: ignore[attr-defined]
    assert "secreto" not in caplog.text
    assert ARN not in caplog.text


def test_un_error_de_botocore_se_registra_sin_romper(
    caplog: pytest.LogCaptureFixture,
) -> None:
    class Roto:
        def invoke(self, **_: Any) -> None:
            raise ConnectTimeoutError(endpoint_url="https://x")

    with caplog.at_level(logging.INFO):
        DespertadorLambda(Roto(), ARN).despertar()

    assert caplog.records[-1].getMessage() == "calentar_conversacion_fallo"
    assert caplog.records[-1].codigo == "ConnectTimeoutError"  # type: ignore[attr-defined]


def test_cualquier_otra_excepcion_tampoco_rompe(
    caplog: pytest.LogCaptureFixture,
) -> None:
    class Roto:
        def invoke(self, **_: Any) -> None:
            raise RuntimeError("boom con datos")

    with caplog.at_level(logging.INFO):
        DespertadorLambda(Roto(), ARN).despertar()

    assert caplog.records[-1].getMessage() == "calentar_conversacion_fallo"
    assert "boom" not in caplog.text


def test_si_va_bien_registra_info(caplog: pytest.LogCaptureFixture) -> None:
    cliente = _cliente()
    with Stubber(cliente) as stub:
        stub.add_response("invoke", {"StatusCode": 202}, _esperada())
        with caplog.at_level(logging.INFO):
            DespertadorLambda(cliente, ARN).despertar()

    assert caplog.records[-1].levelno == logging.INFO
    assert caplog.records[-1].getMessage() == "calentar_conversacion_ok"


def test_la_region_sale_del_arn() -> None:
    assert region_del_arn(ARN) == "eu-central-1"


@pytest.mark.parametrize(
    "arn",
    [
        "",
        "   ",
        "basura",
        "arn:aws:lambda::1:function:f",
        "arn:aws:lambda:eu-west-1:12:function:f",
        "arn:aws:lambda:eu-west-1::function:f",
    ],
)
def test_arn_sin_region_valida(arn: str) -> None:
    assert region_del_arn(arn) is None


def test_config_sin_reintentos_y_con_timeouts_cortos() -> None:
    assert CONFIG_DESPERTADOR.retries == {"total_max_attempts": 1, "mode": "standard"}
    assert CONFIG_DESPERTADOR.connect_timeout <= 3
    assert CONFIG_DESPERTADOR.read_timeout <= 5


@pytest.mark.parametrize("entorno", [{}, {VARIABLE_ARN: ""}, {VARIABLE_ARN: "  "}])
def test_sin_variable_no_hay_despertador(entorno: dict[str, str]) -> None:
    assert DespertadorLambda.desde_entorno(entorno) is None


def test_con_arn_invalido_no_hay_despertador_y_avisa(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.WARNING):
        despertador = DespertadorLambda.desde_entorno({VARIABLE_ARN: "basura"})

    assert despertador is None
    assert "calentar_conversacion_arn_invalido" in caplog.text


def test_con_arn_valido_crea_el_cliente_en_la_region_del_arn(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    llamadas: list[dict[str, Any]] = []
    real = _cliente()

    def falso(servicio: str, **kwargs: Any) -> Any:
        llamadas.append({"servicio": servicio, **kwargs})
        return real

    monkeypatch.setattr("adapters.despertador.boto3.client", falso)

    despertador = DespertadorLambda.desde_entorno({VARIABLE_ARN: ARN})

    assert isinstance(despertador, DespertadorLambda)
    assert llamadas[0]["servicio"] == "lambda"
    assert llamadas[0]["region_name"] == "eu-central-1"
    assert llamadas[0]["config"] is CONFIG_DESPERTADOR


@pytest.mark.parametrize("error", [BotoCoreError(), ValueError("x")])
def test_si_falla_crear_el_cliente_no_hay_despertador_y_solo_registra_el_tipo(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    error: Exception,
) -> None:
    def falla(*_: Any, **__: Any) -> Any:
        raise error

    monkeypatch.setattr("adapters.despertador.boto3.client", falla)

    with caplog.at_level(logging.WARNING):
        despertador = DespertadorLambda.desde_entorno({VARIABLE_ARN: ARN})

    assert despertador is None
    assert "calentar_conversacion_sin_cliente" in caplog.text
    assert type(error).__name__ in caplog.text or any(
        r.__dict__.get("tipo") == type(error).__name__ for r in caplog.records
    )
