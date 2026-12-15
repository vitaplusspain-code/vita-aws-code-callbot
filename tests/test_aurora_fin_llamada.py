import json
from typing import Any

import boto3
import pytest
from botocore.exceptions import ClientError
from botocore.stub import Stubber

import adapters.aurora_fin_llamada as modulo
from adapters.aurora import param_texto, param_texto_o_nulo, param_uuid
from adapters.aurora_fin_llamada import AuroraFinLlamada
from core.errores import DatosInvalidos, ErrorBaseDatos, PropositoDesconocido
from core.fin_llamada import (
    PROPOSITOS_PROTOCOLO,
    CierreLlamada,
    RepositorioFinLlamada,
    Resultado,
)

CLUSTER = "arn:aws:rds:eu-west-1:000000000000:cluster:vita-dev-callbot-db"
SECRETO = "arn:aws:secretsmanager:eu-west-1:000000000000:secret:vita-dev-callbot-x"
BASE = "vitaplus"
CALL_ID = "44444444-4444-4444-4444-444444444444"
CONTACTO = "5f0a9c2e-7777-4888-9999-aaaabbbbcccc"
FIN = "2026-11-27T10:01:00.000Z"
PARAMS_BUSCAR = [param_texto("contacto_id", CONTACTO)]


def _cliente() -> Any:
    return boto3.client(
        "rds-data",
        region_name="eu-west-1",
        aws_access_key_id="test",
        aws_secret_access_key="test",
    )


def _adaptador(cliente: Any) -> AuroraFinLlamada:
    return AuroraFinLlamada(cliente, CLUSTER, SECRETO, BASE)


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


def _lectura(stubber: Stubber, filas: Any) -> None:
    stubber.add_response(
        "execute_statement",
        {"formattedRecords": json.dumps(filas)},
        _esperado(modulo.SQL_BUSCAR, PARAMS_BUSCAR, True),
    )


def _params_cerrar(resultado: str = "no_answer", fin: str | None = FIN) -> Any:
    return [
        param_texto("resultado", resultado),
        param_texto_o_nulo("fin", fin),
        param_uuid("call_id", CALL_ID),
        param_texto("contacto_id", CONTACTO),
    ]


def _escritura(stubber: Stubber, filas: int, **kwargs: Any) -> None:
    stubber.add_response(
        "execute_statement",
        {"numberOfRecordsUpdated": filas},
        _esperado(modulo.SQL_CERRAR, _params_cerrar(**kwargs), False),
    )


FILA = {
    "call_id": CALL_ID,
    "proposito": "checkin",
    "sin_conversacion": True,
    "protocol_exit": None,
}


def test_cumple_el_puerto() -> None:
    assert isinstance(_adaptador(_cliente()), RepositorioFinLlamada)


@pytest.mark.parametrize("sql", [modulo.SQL_BUSCAR, modulo.SQL_CERRAR])
def test_todo_sql_va_parametrizado_y_solo_toca_llamadas_abiertas(sql: str) -> None:
    assert ":contacto_id" in sql
    assert "connect_contact_id = :contacto_id" in sql
    assert "ended_at IS NULL" in sql
    assert "callbot.callbot_call" in sql
    assert "%s" not in sql
    assert "{" not in sql


def test_el_update_solo_escribe_fin_y_resultado() -> None:
    sql = modulo.SQL_CERRAR

    assert "ended_at = COALESCE(CAST(:fin AS timestamptz), now())" in sql
    assert "outcome = :resultado" in sql
    assert "answered_at" not in sql


def test_cierra_la_llamada_abierta_y_devuelve_sus_datos() -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        _lectura(stubber, [FILA])
        _escritura(stubber, 1)

        cierre = _adaptador(cliente).cerrar(CONTACTO, Resultado.NO_ANSWER, FIN)

        stubber.assert_no_pending_responses()
    assert cierre == CierreLlamada(CALL_ID, "checkin", True, None)


def test_sin_fecha_de_fin_se_manda_nulo_para_usar_now() -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        _lectura(stubber, [FILA])
        _escritura(stubber, 1, resultado="busy", fin=None)

        cierre = _adaptador(cliente).cerrar(CONTACTO, Resultado.BUSY, None)

        stubber.assert_no_pending_responses()
    assert cierre is not None


def test_sin_llamada_abierta_no_escribe_nada() -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        _lectura(stubber, [])

        cierre = _adaptador(cliente).cerrar(CONTACTO, Resultado.NO_ANSWER, FIN)

        stubber.assert_no_pending_responses()
    assert cierre is None


def test_si_otro_la_cierra_entre_la_lectura_y_el_update_no_hay_cierre() -> None:
    # Carrera con la conversación: ganó ella, no se pisa ni se escala.
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        _lectura(stubber, [FILA])
        _escritura(stubber, 0)

        cierre = _adaptador(cliente).cerrar(CONTACTO, Resultado.NO_ANSWER, FIN)

        stubber.assert_no_pending_responses()
    assert cierre is None


def test_contacto_que_no_es_uuid_no_llega_a_la_base() -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        with pytest.raises(DatosInvalidos):
            _adaptador(cliente).cerrar("no-es-uuid", Resultado.NO_ANSWER, FIN)
        stubber.assert_no_pending_responses()


@pytest.mark.parametrize(
    "filas",
    [
        [FILA, FILA],
        [{"call_id": CALL_ID}],
        [{**FILA, "proposito": 7}],
        [{**FILA, "protocol_exit": 3}],
        [{key: v for key, v in FILA.items() if key != "protocol_exit"}],
        [{**FILA, "call_id": "no-uuid"}],
        [{**FILA, "sin_conversacion": "si"}],
        [{**FILA, "extra": 1}],
    ],
)
def test_filas_mal_formadas_fallan_cerrado(filas: Any) -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        _lectura(stubber, filas)

        with pytest.raises(DatosInvalidos):
            _adaptador(cliente).cerrar(CONTACTO, Resultado.NO_ANSWER, FIN)

        stubber.assert_no_pending_responses()


def test_update_que_toca_mas_de_una_fila_es_error() -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        _lectura(stubber, [FILA])
        _escritura(stubber, 2)

        with pytest.raises(ErrorBaseDatos):
            _adaptador(cliente).cerrar(CONTACTO, Resultado.NO_ANSWER, FIN)


def test_fallo_de_la_base_se_traduce_sin_filtrar_el_sql() -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        stubber.add_client_error(
            "execute_statement", service_error_code="ForbiddenException"
        )

        with pytest.raises(ErrorBaseDatos) as error:
            _adaptador(cliente).cerrar(CONTACTO, Resultado.NO_ANSWER, FIN)

    assert CONTACTO not in str(error.value)
    assert isinstance(error.value.__cause__, ClientError) is False


# --- Protocolos y escalado pendiente -----------------------------------------


@pytest.mark.parametrize("proposito", sorted(PROPOSITOS_PROTOCOLO))
def test_cierra_llamadas_de_protocolo_y_devuelve_su_salida(proposito: str) -> None:
    cliente = _cliente()
    fila = {**FILA, "proposito": proposito, "protocol_exit": "no_fall"}
    with Stubber(cliente) as stubber:
        _lectura(stubber, [fila])
        _escritura(stubber, 1)

        cierre = _adaptador(cliente).cerrar(CONTACTO, Resultado.NO_ANSWER, FIN)

        stubber.assert_no_pending_responses()
    assert cierre == CierreLlamada(CALL_ID, proposito, True, "no_fall")


def test_proposito_desconocido_no_cierra_nada() -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        _lectura(stubber, [{**FILA, "proposito": "protocol_nuevo"}])

        with pytest.raises(PropositoDesconocido):
            _adaptador(cliente).cerrar(CONTACTO, Resultado.NO_ANSWER, FIN)

        stubber.assert_no_pending_responses()


def test_la_consulta_lee_protocol_exit() -> None:
    assert "protocol_exit" in modulo.SQL_BUSCAR


def _pendiente(stubber: Stubber, filas: Any) -> None:
    stubber.add_response(
        "execute_statement",
        {"formattedRecords": json.dumps(filas)},
        _esperado(modulo.SQL_PENDIENTE, PARAMS_BUSCAR, True),
    )


def test_el_sql_de_pendiente_pide_cerrada_sin_reclamar_y_solo_conocidas() -> None:
    sql = modulo.SQL_PENDIENTE

    assert "connect_contact_id = :contacto_id" in sql
    assert "ended_at IS NOT NULL" in sql
    assert "escalated_at IS NULL" in sql
    assert "purpose = 'checkin'" in sql
    for proposito in PROPOSITOS_PROTOCOLO:
        assert f"'{proposito}'" in sql
    assert "UPDATE" not in sql
    assert "%s" not in sql


def test_pendiente_de_escalado_devuelve_la_llamada_sin_escribir() -> None:
    cliente = _cliente()
    fila = {**FILA, "proposito": "protocol_fall"}
    with Stubber(cliente) as stubber:
        _pendiente(stubber, [fila])

        cierre = _adaptador(cliente).pendiente_escalado(CONTACTO)

        stubber.assert_no_pending_responses()
    assert cierre == CierreLlamada(CALL_ID, "protocol_fall", True, None)


def test_pendiente_de_escalado_vacio_es_none() -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        _pendiente(stubber, [])

        assert _adaptador(cliente).pendiente_escalado(CONTACTO) is None


def test_pendiente_con_contacto_invalido_no_llega_a_la_base() -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        with pytest.raises(DatosInvalidos):
            _adaptador(cliente).pendiente_escalado("no-uuid")
        stubber.assert_no_pending_responses()


@pytest.mark.parametrize("filas", [[FILA, FILA], [{"call_id": CALL_ID}]])
def test_pendiente_con_filas_mal_formadas_falla_cerrado(filas: Any) -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        _pendiente(stubber, filas)

        with pytest.raises(DatosInvalidos):
            _adaptador(cliente).pendiente_escalado(CONTACTO)


def test_pendiente_incluye_reclamadas_sin_aviso_salido_solo_en_protocolos() -> None:
    """Un reintento de E2 debe encontrar la llamada aunque esté reclamada."""
    sql = modulo.SQL_PENDIENTE

    assert "NOT EXISTS" in sql
    assert "parent_call_id = callbot_call.id" in sql
    assert "purpose = 'alert_notice'" in sql
    assert "connect_contact_id IS NOT NULL" in sql
    assert "outcome IS DISTINCT FROM 'failed'" in sql
    # El check-in nunca se reclama: solo cuenta si sigue sin reclamar.
    assert "purpose = 'checkin' AND script_version IS DISTINCT FROM" in sql
    assert "AND escalated_at IS NULL)" in sql
    assert "::" not in sql


def test_los_pendientes_excluyen_la_fila_de_inactividad_nocturna() -> None:
    sql = modulo.SQL_PENDIENTE

    assert "error_code IS DISTINCT FROM 'inactividad_nocturna'" in sql
    assert "connect_contact_id = :contacto_id" in sql
