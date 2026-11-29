import json
from typing import Any

import boto3
import pytest
from botocore.stub import Stubber

import adapters.aurora_nova as modulo
from adapters.aurora import param_texto, param_uuid
from adapters.aurora_nova import AuroraNova
from core.checkin_guion import Trato
from core.errores import DatosInvalidos
from core.sesion_nova import LlamadaNova, RepositorioNova

CLUSTER = "arn:aws:rds:eu-west-1:000000000000:cluster:vita-dev-callbot-db"
SECRETO = "arn:aws:secretsmanager:eu-west-1:000000000000:secret:vita-dev-callbot-x"
BASE = "vitaplus"
CALL_ID = "44444444-4444-4444-4444-444444444444"
CONTACTO = "5f0a9c2e-7777-4888-9999-aaaabbbbcccc"
PARAM_CONTACTO = [param_texto("contacto_id", CONTACTO)]


def _cliente() -> Any:
    return boto3.client(
        "rds-data",
        region_name="eu-west-1",
        aws_access_key_id="test",
        aws_secret_access_key="test",
    )


def _esperado(sql: str, parametros: list[Any], lectura: bool) -> dict[str, Any]:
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


def _lectura(stubber: Stubber, sql: str, filas: Any) -> None:
    stubber.add_response(
        "execute_statement",
        {"formattedRecords": json.dumps(filas)},
        _esperado(sql, PARAM_CONTACTO, True),
    )


FILA = {
    "call_id": CALL_ID,
    "nombre": "Carmen",
    "trato": "tu",
    "gustos": "la huerta",
}


def test_cumple_el_puerto() -> None:
    adaptador: RepositorioNova = AuroraNova(_cliente(), CLUSTER, SECRETO, BASE)

    assert adaptador is not None


@pytest.mark.parametrize("sql", [modulo.SQL_LLAMADA, modulo.SQL_CALL_ID])
def test_lecturas_solo_checkin_en_curso_del_contacto(sql: str) -> None:
    assert "purpose = 'checkin'" in sql
    assert "ended_at IS NULL" in sql
    assert "connect_contact_id = :contacto_id" in sql
    assert "callbot." in sql


def test_la_escritura_solo_toca_answered_at_de_esa_llamada() -> None:
    sql = modulo.SQL_CONTESTADA

    assert sql.startswith("UPDATE callbot.callbot_call SET answered_at = COALESCE")
    assert "id = :call_id" in sql and "ended_at IS NULL" in sql
    assert "connect_contact_id = :contacto_id" in sql


def test_llamada_en_curso_devuelve_los_datos() -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        _lectura(stubber, modulo.SQL_LLAMADA, [FILA])

        llamada = AuroraNova(cliente, CLUSTER, SECRETO, BASE).llamada_en_curso(
            CONTACTO.upper()
        )

        stubber.assert_no_pending_responses()
    assert llamada == LlamadaNova(CALL_ID, "Carmen", Trato.TU, "la huerta", None)


def test_llamada_en_curso_sin_gustos() -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        _lectura(stubber, modulo.SQL_LLAMADA, [{**FILA, "gustos": None}])

        llamada = AuroraNova(cliente, CLUSTER, SECRETO, BASE).llamada_en_curso(CONTACTO)

    assert llamada is not None and llamada.gustos is None


def test_llamada_en_curso_inexistente_es_none() -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        _lectura(stubber, modulo.SQL_LLAMADA, [])

        assert (
            AuroraNova(cliente, CLUSTER, SECRETO, BASE).llamada_en_curso(CONTACTO)
            is None
        )
        stubber.assert_no_pending_responses()


@pytest.mark.parametrize(
    "filas",
    [
        [FILA, FILA],
        [{**FILA, "nombre": "Carmen 600123456"}],
        [{**FILA, "trato": "vos"}],
        [{**FILA, "call_id": "no-uuid"}],
        [{**FILA, "extra": 1}],
    ],
)
def test_llamada_en_curso_mal_formada_lanza_datos_invalidos(filas: Any) -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        _lectura(stubber, modulo.SQL_LLAMADA, filas)

        with pytest.raises(DatosInvalidos) as error:
            AuroraNova(cliente, CLUSTER, SECRETO, BASE).llamada_en_curso(CONTACTO)
    assert "Carmen" not in str(error.value)


def test_call_id_en_curso() -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        _lectura(stubber, modulo.SQL_CALL_ID, [{"call_id": CALL_ID.upper()}])

        assert (
            AuroraNova(cliente, CLUSTER, SECRETO, BASE).call_id_en_curso(CONTACTO)
            == CALL_ID
        )


def test_call_id_en_curso_inexistente_o_duplicado() -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        _lectura(stubber, modulo.SQL_CALL_ID, [])
        _lectura(stubber, modulo.SQL_CALL_ID, [{"call_id": CALL_ID}] * 2)
        adaptador = AuroraNova(cliente, CLUSTER, SECRETO, BASE)

        assert adaptador.call_id_en_curso(CONTACTO) is None
        with pytest.raises(DatosInvalidos):
            adaptador.call_id_en_curso(CONTACTO)


@pytest.mark.parametrize("malo", ["", "x", CONTACTO + "0", "{" + CONTACTO + "}"])
def test_contacto_mal_formado_no_consulta(malo: str) -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        adaptador = AuroraNova(cliente, CLUSTER, SECRETO, BASE)

        with pytest.raises(DatosInvalidos):
            adaptador.llamada_en_curso(malo)
        with pytest.raises(DatosInvalidos):
            adaptador.call_id_en_curso(malo)
        with pytest.raises(DatosInvalidos):
            adaptador.marcar_contestada(CALL_ID, malo)
        stubber.assert_no_pending_responses()


@pytest.mark.parametrize(("filas", "falla"), [(1, False), (0, True), (2, True)])
def test_marcar_contestada_exige_una_fila(filas: int, falla: bool) -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        stubber.add_response(
            "execute_statement",
            {"numberOfRecordsUpdated": filas},
            _esperado(
                modulo.SQL_CONTESTADA,
                [param_uuid("call_id", CALL_ID), *PARAM_CONTACTO],
                False,
            ),
        )
        adaptador = AuroraNova(cliente, CLUSTER, SECRETO, BASE)

        if falla:
            with pytest.raises(DatosInvalidos):
                adaptador.marcar_contestada(CALL_ID, CONTACTO)
        else:
            adaptador.marcar_contestada(CALL_ID, CONTACTO)
        stubber.assert_no_pending_responses()
