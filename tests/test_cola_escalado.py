import json
import logging
from typing import Any

import boto3
import pytest
from botocore.exceptions import ConnectTimeoutError
from botocore.stub import Stubber

from adapters.cola_escalado import (
    CONFIG_DESPERTAR,
    CONFIG_ENCOLAR,
    VARIABLE_ARN,
    ColaEscaladoLambda,
)
from core.errores import ErrorCanal, ErrorConfiguracion
from core.sesion_nova import ColaEscalado

ARN = "arn:aws:lambda:eu-central-1:123456789012:function:vita-dev-callbot-nova-escalado"
CONTACTO = "5f0a9c2e-7777-4888-9999-aaaabbbbcccc"
CALL_ID = "44444444-4444-4444-4444-444444444444"


def _cliente() -> Any:
    return boto3.client("lambda", region_name="eu-central-1")


def _esperada(carga: dict[str, Any]) -> dict[str, Any]:
    return {
        "FunctionName": ARN,
        "InvocationType": "Event",
        "Payload": json.dumps(carga, separators=(",", ":")).encode(),
    }


def test_cumple_el_puerto() -> None:
    cola: ColaEscalado = ColaEscaladoLambda(_cliente(), ARN)

    assert cola is not None


def test_encolar_invoca_en_asincrono_con_la_carga_del_contrato() -> None:
    cliente = _cliente()
    with Stubber(cliente) as stub:
        carga = {
            "accion": "escalar",
            "contacto": CONTACTO,
            "motivo": "riesgo",
            "call_id": CALL_ID,
            "origen": "flujo",
        }
        stub.add_response("invoke", {"StatusCode": 202}, _esperada(carga))

        ColaEscaladoLambda(cliente, ARN).encolar(CONTACTO, "riesgo", CALL_ID, "flujo")

        stub.assert_no_pending_responses()


def test_encolar_sin_pista_manda_call_id_nulo() -> None:
    cliente = _cliente()
    with Stubber(cliente) as stub:
        carga = {
            "accion": "escalar",
            "contacto": CONTACTO,
            "motivo": "ayuda",
            "call_id": None,
            "origen": "mcp",
        }
        stub.add_response("invoke", {"StatusCode": 202}, _esperada(carga))

        ColaEscaladoLambda(cliente, ARN).encolar(CONTACTO, "ayuda", None, "mcp")

        stub.assert_no_pending_responses()


def test_encolar_con_error_de_aws_lanza_error_canal_sin_datos(
    caplog: pytest.LogCaptureFixture,
) -> None:
    cliente = _cliente()
    with Stubber(cliente) as stub:
        stub.add_client_error("invoke", "AccessDeniedException", CONTACTO)
        with caplog.at_level(logging.INFO), pytest.raises(ErrorCanal) as info:
            ColaEscaladoLambda(cliente, ARN).encolar(CONTACTO, "riesgo", None, "flujo")

    assert CONTACTO not in str(info.value) and CONTACTO not in caplog.text
    assert ARN not in caplog.text
    assert caplog.records[-1].codigo == "AccessDeniedException"  # type: ignore[attr-defined]


def test_encolar_con_error_de_red_lanza_error_canal() -> None:
    class Roto:
        def invoke(self, **_: Any) -> None:
            raise ConnectTimeoutError(endpoint_url="https://x")

    with pytest.raises(ErrorCanal):
        ColaEscaladoLambda(Roto(), ARN).encolar(CONTACTO, "riesgo", None, "flujo")


def test_encolar_con_estado_inesperado_lanza_error_canal() -> None:
    cliente = _cliente()
    with Stubber(cliente) as stub:
        stub.add_response("invoke", {"StatusCode": 200}, None)
        with pytest.raises(ErrorCanal):
            ColaEscaladoLambda(cliente, ARN).encolar(CONTACTO, "riesgo", None, "flujo")


def test_despertar_invoca_con_la_carga_del_contrato() -> None:
    cliente = _cliente()
    with Stubber(cliente) as stub:
        carga = {"accion": "despertar", "contacto": CONTACTO}
        stub.add_response("invoke", {"StatusCode": 202}, _esperada(carga))

        ColaEscaladoLambda(cliente, ARN).despertar(CONTACTO)

        stub.assert_no_pending_responses()


def test_despertar_nunca_lanza_y_registra_solo_el_codigo(
    caplog: pytest.LogCaptureFixture,
) -> None:
    cliente = _cliente()
    with Stubber(cliente) as stub:
        stub.add_client_error("invoke", "ThrottlingException", CONTACTO)
        with caplog.at_level(logging.INFO):
            ColaEscaladoLambda(cliente, ARN).despertar(CONTACTO)

    assert caplog.records[-1].levelno == logging.WARNING
    assert caplog.records[-1].codigo == "ThrottlingException"  # type: ignore[attr-defined]
    assert CONTACTO not in caplog.text


def test_despertar_con_error_de_red_no_lanza() -> None:
    class Roto:
        def invoke(self, **_: Any) -> None:
            raise ConnectTimeoutError(endpoint_url="https://x")

    ColaEscaladoLambda(Roto(), ARN).despertar(CONTACTO)


@pytest.mark.parametrize("entorno", [{}, {VARIABLE_ARN: ""}, {VARIABLE_ARN: "  "}])
def test_sin_arn_falla_nombrando_la_variable(entorno: dict[str, str]) -> None:
    with pytest.raises(ErrorConfiguracion, match=VARIABLE_ARN):
        ColaEscaladoLambda.desde_entorno(entorno)


def test_arn_que_no_es_de_lambda_falla_sin_citarlo() -> None:
    with pytest.raises(ErrorConfiguracion) as info:
        ColaEscaladoLambda.desde_entorno({VARIABLE_ARN: "arn:aws:sqs:x"})

    assert "arn:aws:sqs:x" not in str(info.value)


def test_desde_entorno_crea_el_cliente_en_la_region_del_arn() -> None:
    cola = ColaEscaladoLambda.desde_entorno({VARIABLE_ARN: ARN})

    assert cola._cliente.meta.region_name == "eu-central-1"
    assert cola._cliente.meta.config.connect_timeout == CONFIG_ENCOLAR.connect_timeout


def test_desde_entorno_acepta_otra_configuracion() -> None:
    cola = ColaEscaladoLambda.desde_entorno({VARIABLE_ARN: ARN}, CONFIG_DESPERTAR)

    assert cola._cliente.meta.config.read_timeout == CONFIG_DESPERTAR.read_timeout


def test_encolar_cabe_en_4_segundos_en_total() -> None:
    # Connect corta `nova-herramientas` a los 8 s. Peor caso: todos los
    # intentos agotan conexion y lectura, mas 1 s de espera entre intentos.
    intentos = CONFIG_ENCOLAR.retries["total_max_attempts"]
    peor = (CONFIG_ENCOLAR.connect_timeout + CONFIG_ENCOLAR.read_timeout) * intentos
    assert peor + (intentos - 1) <= 4


def test_despertar_cabe_en_un_segundo_y_sin_reintentos() -> None:
    # `datos-sesion` solo tiene 3 s: el despertar no puede comerse el margen.
    assert CONFIG_DESPERTAR.connect_timeout <= 0.5
    assert CONFIG_DESPERTAR.read_timeout <= 0.5
    assert CONFIG_DESPERTAR.retries["total_max_attempts"] == 1
