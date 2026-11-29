import logging
from typing import Any

import boto3
import pytest
from botocore.stub import Stubber

from adapters.connect_sesion import NAMESPACE, VALOR_VACIO, SesionConnect
from core.errores import ErrorConfiguracion, ErrorConnect

INSTANCIA = "12345678-1234-1234-1234-123456789012"
CONTACTO = "5f0a9c2e-7777-4888-9999-aaaabbbbcccc"
ASISTENTE = "aaaaaaaa-1111-4222-8333-444444444444"
SESION = "bbbbbbbb-1111-4222-8333-444444444444"
ARN = f"arn:aws:wisdom:eu-central-1:000000000000:session/{ASISTENTE}/{SESION}"


def _cliente(servicio: str) -> Any:
    return boto3.client(
        servicio,
        region_name="eu-central-1",
        aws_access_key_id="test",
        aws_secret_access_key="test",
    )


def _montar() -> tuple[SesionConnect, Stubber, Stubber]:
    connect, qconnect = _cliente("connect"), _cliente("qconnect")
    return (
        SesionConnect(connect, qconnect, INSTANCIA),
        Stubber(connect),
        Stubber(qconnect),
    )


def _describe(stub: Stubber, contacto: dict[str, Any]) -> None:
    stub.add_response(
        "describe_contact",
        {"Contact": contacto},
        {"InstanceId": INSTANCIA, "ContactId": CONTACTO},
    )


def test_escribe_los_datos_en_la_sesion_del_contacto() -> None:
    sesion, connect, qconnect = _montar()
    _describe(connect, {"WisdomInfo": {"SessionArn": ARN}})
    qconnect.add_response(
        "update_session_data",
        {"sessionArn": ARN, "sessionId": SESION, "namespace": NAMESPACE, "data": []},
        {
            "assistantId": ASISTENTE,
            "sessionId": SESION,
            "namespace": "Custom",
            "data": [
                {"key": "nombre", "value": {"stringValue": "Carmen"}},
                {"key": "rutinas", "value": {"stringValue": VALOR_VACIO}},
            ],
        },
    )
    with connect, qconnect:
        sesion.actualizar_datos(CONTACTO, {"nombre": "Carmen", "rutinas": ""})

        connect.assert_no_pending_responses()
        qconnect.assert_no_pending_responses()


@pytest.mark.parametrize(
    "contacto",
    [
        {},
        {"WisdomInfo": {}},
        {"WisdomInfo": {"SessionArn": "arn:aws:wisdom:x"}},
        {"WisdomInfo": {"SessionArn": ARN + "/extra"}},
        {"WisdomInfo": {"SessionArn": ARN.replace("wisdom", "otro")}},
    ],
)
def test_contacto_sin_sesion_de_asistente_lanza_y_no_escribe(
    contacto: dict[str, Any],
) -> None:
    sesion, connect, qconnect = _montar()
    _describe(connect, contacto)
    with connect, qconnect:
        with pytest.raises(ErrorConnect):
            sesion.actualizar_datos(CONTACTO, {"nombre": "Carmen"})
        qconnect.assert_no_pending_responses()


def test_fallo_de_describe_contact(caplog: Any) -> None:
    sesion, connect, qconnect = _montar()
    connect.add_client_error("describe_contact", "AccessDeniedException")
    with connect, qconnect, caplog.at_level(logging.WARNING):
        with pytest.raises(ErrorConnect) as error:
            sesion.actualizar_datos(CONTACTO, {"nombre": "Carmen"})
    assert "DescribeContact" in str(error.value)
    assert [r.codigo for r in caplog.records if hasattr(r, "codigo")] == [
        "AccessDeniedException"
    ]
    assert CONTACTO not in caplog.text


@pytest.mark.parametrize("codigo", ["ThrottlingException", "CodigoRaro"])
def test_fallo_de_qconnect(codigo: str, caplog: Any) -> None:
    sesion, connect, qconnect = _montar()
    _describe(connect, {"WisdomInfo": {"SessionArn": ARN}})
    qconnect.add_client_error("update_session_data", codigo)
    with connect, qconnect, caplog.at_level(logging.WARNING):
        with pytest.raises(ErrorConnect) as error:
            sesion.actualizar_datos(CONTACTO, {"nombre": "Carmen"})
    assert "UpdateSessionData" in str(error.value)
    assert "Carmen" not in caplog.text and ASISTENTE not in caplog.text
    if codigo == "CodigoRaro":
        assert [r.codigo for r in caplog.records if hasattr(r, "codigo")] == [None]


def test_exige_la_instancia() -> None:
    with pytest.raises(ErrorConfiguracion):
        SesionConnect(object(), object(), "")


def test_desde_entorno_exige_la_instancia() -> None:
    with pytest.raises(ErrorConfiguracion):
        SesionConnect.desde_entorno({"CONNECT_INSTANCE_ID": "  "})


def test_desde_entorno_crea_clientes_de_eu_central_1() -> None:
    sesion = SesionConnect.desde_entorno({"CONNECT_INSTANCE_ID": INSTANCIA})

    assert isinstance(sesion, SesionConnect)
