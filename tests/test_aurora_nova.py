import json
from typing import Any

import boto3
import pytest
from botocore.stub import Stubber

import adapters.aurora_nova as modulo
from adapters.aurora import (
    CONFIG_AURORA,
    ESPERAS_REANUDACION,
    param_texto,
    param_uuid,
)
from adapters.aurora_nova import AuroraNova
from core.checkin_guion import Trato
from core.errores import DatosInvalidos, ErrorBaseDatos, ErrorConfiguracion
from core.escalar import VENTANA_CHECKIN_S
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


@pytest.mark.parametrize("sql", [modulo.SQL_LLAMADA])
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


def test_llamada_reciente_incluye_las_ya_terminadas() -> None:
    sql = modulo.SQL_LLAMADA_RECIENTE

    assert "purpose = 'checkin'" in sql
    assert "connect_contact_id = :contacto_id" in sql
    assert "ended_at IS NULL" not in sql
    assert "ended_at IS NOT NULL AS terminada" in sql
    assert f"make_interval(secs => {VENTANA_CHECKIN_S})" in sql
    assert "callbot." in sql


@pytest.mark.parametrize("terminada", [True, False])
def test_llamada_reciente(terminada: bool) -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        fila = {"call_id": CALL_ID.upper(), "terminada": terminada}
        _lectura(stubber, modulo.SQL_LLAMADA_RECIENTE, [fila])

        reciente = AuroraNova(cliente, CLUSTER, SECRETO, BASE).llamada_reciente(
            CONTACTO.upper()
        )

        stubber.assert_no_pending_responses()
    assert reciente == (CALL_ID, terminada)


def test_llamada_reciente_inexistente_es_none() -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        _lectura(stubber, modulo.SQL_LLAMADA_RECIENTE, [])

        assert (
            AuroraNova(cliente, CLUSTER, SECRETO, BASE).llamada_reciente(CONTACTO)
            is None
        )


@pytest.mark.parametrize(
    "filas",
    [
        [{"call_id": CALL_ID, "terminada": False}] * 2,
        [{"call_id": "no-uuid", "terminada": False}],
        [{"call_id": CALL_ID, "terminada": "si"}],
        [{"call_id": CALL_ID}],
        [{"call_id": CALL_ID, "terminada": True, "extra": 1}],
    ],
)
def test_llamada_reciente_mal_formada_lanza_datos_invalidos(filas: Any) -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        _lectura(stubber, modulo.SQL_LLAMADA_RECIENTE, filas)

        with pytest.raises(DatosInvalidos):
            AuroraNova(cliente, CLUSTER, SECRETO, BASE).llamada_reciente(CONTACTO)


def test_llamada_reciente_reintenta_mientras_aurora_despierta() -> None:
    cliente = _cliente()
    esperas: list[float] = []
    with Stubber(cliente) as stubber:
        stubber.add_client_error("execute_statement", "DatabaseResumingException")
        stubber.add_client_error("execute_statement", "DatabaseResumingException")
        fila = {"call_id": CALL_ID, "terminada": True}
        _lectura(stubber, modulo.SQL_LLAMADA_RECIENTE, [fila])
        adaptador = AuroraNova(cliente, CLUSTER, SECRETO, BASE, esperar=esperas.append)

        assert adaptador.llamada_reciente(CONTACTO) == (CALL_ID, True)
        stubber.assert_no_pending_responses()
    assert esperas == list(ESPERAS_REANUDACION[:2])


def test_llamada_reciente_con_aurora_dormida_sin_fin_lanza_error_de_base() -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        for _ in range(len(ESPERAS_REANUDACION) + 1):
            stubber.add_client_error("execute_statement", "DatabaseResumingException")
        adaptador = AuroraNova(cliente, CLUSTER, SECRETO, BASE, esperar=lambda _: None)

        with pytest.raises(ErrorBaseDatos):
            adaptador.llamada_reciente(CONTACTO)


def test_el_constructor_largo_usa_la_config_de_aurora_del_hito_1() -> None:
    entorno = {
        "DB_CLUSTER_ARN": CLUSTER,
        "DB_SECRET_ARN": SECRETO,
        "DB_NAME": BASE,
    }

    adaptador = AuroraNova.desde_entorno_largo(entorno)

    config = adaptador._cliente.meta.config
    assert config.read_timeout == CONFIG_AURORA.read_timeout > 3
    assert config.connect_timeout == CONFIG_AURORA.connect_timeout


def test_el_constructor_largo_exige_las_variables() -> None:
    with pytest.raises(ErrorConfiguracion, match="DB_"):
        AuroraNova.desde_entorno_largo({})


@pytest.mark.parametrize("malo", ["", "x", CONTACTO + "0", "{" + CONTACTO + "}"])
def test_contacto_mal_formado_no_consulta(malo: str) -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        adaptador = AuroraNova(cliente, CLUSTER, SECRETO, BASE)

        with pytest.raises(DatosInvalidos):
            adaptador.llamada_en_curso(malo)
        with pytest.raises(DatosInvalidos):
            adaptador.llamada_reciente(malo)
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
