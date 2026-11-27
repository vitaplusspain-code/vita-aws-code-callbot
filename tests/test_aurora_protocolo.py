"""`AuroraAdapter`: móvil del perfil y reserva de la llamada de protocolo."""

import json
from typing import Any

import boto3
import pytest
from botocore.stub import Stubber

import adapters.aurora as modulo
from adapters.aurora import INDICE_PROTOCOLO, AuroraAdapter
from core.alerta import Alerta
from core.errores import DatosInvalidos, ErrorBaseDatos
from core.puertos import RepositorioAlertas, ReservaProtocolo

CLUSTER = "arn:aws:rds:eu-west-1:000000000000:cluster:vita-dev-callbot-db"
SECRETO = "arn:aws:secretsmanager:eu-west-1:000000000000:secret:vita-dev-callbot-x"
BASE = "vitaplus"
ALERT_ID = "11111111-1111-1111-1111-111111111111"
PERSON_ID = "22222222-2222-2222-2222-222222222222"
CALL_ID = "44444444-4444-4444-4444-444444444444"
MOVIL = "+34600000001"

ALERTA = Alerta(
    alert_id=ALERT_ID,
    person_id=PERSON_ID,
    rule_id="fall_confirmed",
    severity="critical",
    antiguedad_segundos=5,
    persona_nombre="Carmen",
)
RESERVA = ReservaProtocolo(
    call_id=CALL_ID,
    alerta=ALERTA,
    proposito="protocol_fall",
    telefono=MOVIL,
    version_guion="p2-v1",
)
PARAMS_RESERVA = [
    {"name": "call_id", "typeHint": "UUID", "value": {"stringValue": CALL_ID}},
    {"name": "purpose", "value": {"stringValue": "protocol_fall"}},
    {"name": "person_id", "typeHint": "UUID", "value": {"stringValue": PERSON_ID}},
    {"name": "alert_id", "typeHint": "UUID", "value": {"stringValue": ALERT_ID}},
    {"name": "rule_id", "value": {"stringValue": "fall_confirmed"}},
    {"name": "severity", "value": {"stringValue": "critical"}},
    {"name": "phone", "value": {"stringValue": MOVIL}},
    {"name": "script_version", "value": {"stringValue": "p2-v1"}},
]
PARAMS_MOVIL = [
    {"name": "person_id", "typeHint": "UUID", "value": {"stringValue": PERSON_ID}}
]


def _cliente() -> Any:
    return boto3.client(
        "rds-data",
        region_name="eu-west-1",
        aws_access_key_id="test",
        aws_secret_access_key="test",
    )


def _esperado(sql: str, parametros: list[dict[str, Any]], lectura: bool) -> Any:
    esperado: dict[str, Any] = {
        "resourceArn": CLUSTER,
        "secretArn": SECRETO,
        "database": BASE,
        "sql": sql,
        "parameters": parametros,
    }
    if lectura:
        esperado["formatRecordsAs"] = "JSON"
    return esperado


def _adaptador(cliente: Any) -> AuroraAdapter:
    return AuroraAdapter(cliente, CLUSTER, SECRETO, BASE)


def _movil(filas: Any) -> str | None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        stubber.add_response(
            "execute_statement",
            {"formattedRecords": json.dumps(filas)},
            _esperado(modulo.SQL_MOVIL_PERSONA, PARAMS_MOVIL, True),
        )
        return _adaptador(cliente).movil_de_persona(PERSON_ID)


def _reservar(filas: int) -> bool:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        stubber.add_response(
            "execute_statement",
            {"numberOfRecordsUpdated": filas},
            _esperado(modulo.SQL_RESERVAR_PROTOCOLO, PARAMS_RESERVA, False),
        )
        return _adaptador(cliente).reservar_llamada_protocolo(RESERVA)


def _reservar_con_error(mensaje: str) -> bool:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        stubber.add_client_error(
            "execute_statement",
            "BadRequestException",
            mensaje,
            expected_params=_esperado(
                modulo.SQL_RESERVAR_PROTOCOLO, PARAMS_RESERVA, False
            ),
        )
        return _adaptador(cliente).reservar_llamada_protocolo(RESERVA)


def _error_unicidad(restriccion: str) -> str:
    return (
        "ERROR: duplicate key value violates unique constraint "
        f'"{restriccion}"\n  Detail: Key already exists.; SQLState: 23505'
    )


def test_el_adaptador_cumple_el_puerto() -> None:
    assert isinstance(_adaptador(_cliente()), RepositorioAlertas)


def test_movil_del_perfil() -> None:
    assert _movil([{"telefono": MOVIL}]) == MOVIL


@pytest.mark.parametrize("filas", [[], [{"telefono": None}]])
def test_sin_movil(filas: Any) -> None:
    assert _movil(filas) is None


def test_movil_mal_formado_es_datos_invalidos() -> None:
    with pytest.raises(DatosInvalidos):
        _movil([{"telefono": "no-es-un-telefono"}])


def test_dos_filas_de_movil_es_datos_invalidos() -> None:
    with pytest.raises(DatosInvalidos):
        _movil([{"telefono": MOVIL}, {"telefono": MOVIL}])


def test_la_consulta_del_movil_es_del_perfil_activo_y_parametrizada() -> None:
    sql = modulo.SQL_MOVIL_PERSONA
    assert "callbot.callbot_profile" in sql
    assert "mobile_e164" in sql
    assert "active" in sql
    assert ":person_id" in sql
    assert PERSON_ID not in sql


def test_reserva_nueva() -> None:
    assert _reservar(1) is True


@pytest.mark.parametrize("filas", [0, 2])
def test_reserva_con_respuesta_rara_es_error(filas: int) -> None:
    with pytest.raises(ErrorBaseDatos):
        _reservar(filas)


def test_violacion_del_indice_de_protocolo_es_ya_reservada() -> None:
    assert _reservar_con_error(_error_unicidad(INDICE_PROTOCOLO)) is False


@pytest.mark.parametrize(
    "mensaje",
    [
        _error_unicidad("callbot_call_pkey"),
        "ERROR: duplicate key; SQLState: 23505",
        "ERROR: check violation; SQLState: 23514",
    ],
)
def test_otros_errores_de_la_reserva_siguen_siendo_error(mensaje: str) -> None:
    with pytest.raises(ErrorBaseDatos):
        _reservar_con_error(mensaje)


def test_el_insert_de_protocolo_cumple_el_esquema() -> None:
    sql = modulo.SQL_RESERVAR_PROTOCOLO
    assert "'mobile'" in sql
    assert "alert_contact_id" not in sql  # los protocolos no llevan contacto
    for columna in ("alert_id", "alert_rule_id", "alert_severity", "purpose"):
        assert columna in sql
    assert MOVIL not in sql
    assert INDICE_PROTOCOLO == "callbot_call_protocolo_key"
