import pytest

from core.errores import ErrorConfiguracion
from handlers.evento_connect import (
    contacto_de_evento,
    instancia_de_arn,
    instancia_permitida,
)

INSTANCIA = "12345678-1234-1234-1234-123456789012"
CONTACTO = "5f0a9c2e-7777-4888-9999-aaaabbbbcccc"
ARN = f"arn:aws:connect:eu-central-1:000000000000:instance/{INSTANCIA}"
ENTORNO = {"CONNECT_INSTANCE_ID": INSTANCIA}


def test_instancia_de_arn() -> None:
    assert instancia_de_arn(ARN) == INSTANCIA
    assert instancia_de_arn(ARN + "/contact/x") == INSTANCIA
    for malo in (None, 3, "", "arn:sin-instancia", "x/instance/y", "arn:a:instance/"):
        assert instancia_de_arn(malo) is None


def test_contacto_de_evento() -> None:
    evento = {"Details": {"ContactData": {"ContactId": CONTACTO, "InstanceARN": ARN}}}
    assert contacto_de_evento(evento) == (INSTANCIA, CONTACTO)
    for malo in (None, {}, {"Details": 1}, {"Details": {"ContactData": []}}):
        assert contacto_de_evento(malo) == (None, None)
    assert contacto_de_evento({"Details": {"ContactData": {"ContactId": 5}}}) == (
        None,
        None,
    )


def test_instancia_propia_esta_permitida() -> None:
    assert instancia_permitida(INSTANCIA, ENTORNO) is True
    assert instancia_permitida(
        INSTANCIA, {"CONNECT_INSTANCE_ID": f" {INSTANCIA.upper()} "}
    )


@pytest.mark.parametrize("instancia", [None, "99999999-9999-9999-9999-999999999999"])
def test_instancia_ausente_o_ajena_no_esta_permitida(instancia: str | None) -> None:
    assert instancia_permitida(instancia, ENTORNO) is False


@pytest.mark.parametrize(
    "entorno", [{}, {"CONNECT_INSTANCE_ID": ""}, {"CONNECT_INSTANCE_ID": "  "}]
)
@pytest.mark.parametrize("instancia", [None, INSTANCIA])
def test_sin_variable_es_error_de_configuracion(
    entorno: dict[str, str], instancia: str | None
) -> None:
    with pytest.raises(ErrorConfiguracion):
        instancia_permitida(instancia, entorno)
