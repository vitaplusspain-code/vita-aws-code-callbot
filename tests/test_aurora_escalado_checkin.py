"""Adaptador de Aurora del escalado de un check-in de Nova (Stubber, sin red)."""

import json
from typing import Any

import boto3
import pytest
from botocore.stub import Stubber

import adapters.aurora_escalado as modulo
from adapters.aurora import param_texto, param_uuid
from adapters.aurora_escalado import AuroraEscalado
from core.errores import DatosInvalidos, ErrorBaseDatos
from core.escalar import (
    VENTANA_CHECKIN_S,
    IntentosAviso,
    Reclamacion,
    ReservaEscalado,
)
from tests.dobles_escalado import (
    CALL_ID,
    CONTACTO_ID,
    DESTINATARIO,
    PERSON_ID,
    TELEFONO,
)

CLUSTER = "arn:aws:rds:eu-west-1:000000000000:cluster:vita-dev-callbot-db"
SECRETO = "arn:aws:secretsmanager:eu-west-1:000000000000:secret:vita-dev-callbot-x"
BASE = "vitaplus"
NUEVO_ID = "99999999-9999-9999-9999-999999999999"
FILA_CHECKIN = {
    "alert_id": None,
    "person_id": PERSON_ID,
    "alert_rule_id": None,
    "alert_severity": None,
}
CADUCIDAD = {"name": "caducidad", "value": {"longValue": 60}}
VENTANA = {"name": "ventana", "value": {"longValue": VENTANA_CHECKIN_S}}
PARAMS_BASE = [param_texto("nivel", "family"), param_uuid("call_id", CALL_ID)]
PARAMS_RECLAMAR = [*PARAMS_BASE, VENTANA]
PARAMS_RETOMAR = [*PARAMS_BASE, CADUCIDAD, VENTANA]
PARAMS_ID = [param_uuid("call_id", CALL_ID)]
RESERVA = ReservaEscalado(
    call_id=NUEVO_ID,
    parent_call_id=CALL_ID,
    alert_id=None,
    person_id=PERSON_ID,
    rule_id=None,
    severity=None,
    destinatario=DESTINATARIO,
    version_guion="aviso-v5",
    intento=1,
)
PARAMS_RESERVA = [
    param_uuid("call_id", NUEVO_ID),
    param_uuid("person_id", PERSON_ID),
    param_uuid("contact_id", CONTACTO_ID),
    param_texto("phone", TELEFONO),
    param_texto("script_version", "aviso-v5"),
    {"name": "attempt", "value": {"longValue": 1}},
    param_uuid("parent_call_id", CALL_ID),
]


def _cliente() -> Any:
    return boto3.client(
        "rds-data",
        region_name="eu-west-1",
        aws_access_key_id="test",
        aws_secret_access_key="test",
    )


def _adaptador(cliente: Any) -> AuroraEscalado:
    return AuroraEscalado(cliente, CLUSTER, SECRETO, BASE)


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


def _lectura(
    stubber: Stubber, sql: str, parametros: list[dict[str, Any]], filas: Any
) -> None:
    stubber.add_response(
        "execute_statement",
        {"formattedRecords": json.dumps(filas)},
        _esperado(sql, parametros, True),
    )


def _escritura(
    stubber: Stubber, sql: str, parametros: list[dict[str, Any]], filas: int
) -> None:
    stubber.add_response(
        "execute_statement",
        {"numberOfRecordsUpdated": filas},
        _esperado(sql, parametros, False),
    )


def test_reclama_un_checkin_sin_alerta() -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        _lectura(stubber, modulo.SQL_RECLAMAR_CHECKIN, PARAMS_RECLAMAR, [FILA_CHECKIN])

        reclamacion = _adaptador(cliente).reclamar(CALL_ID, "family", checkin=True)

        stubber.assert_no_pending_responses()
    assert reclamacion == Reclamacion(None, PERSON_ID, None, None)


def test_reclamar_un_checkin_ya_reclamado_devuelve_none() -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        _lectura(stubber, modulo.SQL_RECLAMAR_CHECKIN, PARAMS_RECLAMAR, [])

        assert _adaptador(cliente).reclamar(CALL_ID, "family", checkin=True) is None


def test_el_nivel_no_valido_se_rechaza_sin_tocar_la_base() -> None:
    with pytest.raises(DatosInvalidos):
        _adaptador(_cliente()).reclamar(CALL_ID, "otro", checkin=True)


def test_retoma_y_mide_la_edad_de_un_checkin() -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        _lectura(stubber, modulo.SQL_RETOMAR_CHECKIN, PARAMS_RETOMAR, [FILA_CHECKIN])
        _lectura(
            stubber, modulo.SQL_EDAD_RECLAMACION_CHECKIN, PARAMS_ID, [{"segundos": 7}]
        )
        adaptador = _adaptador(cliente)

        retomada = adaptador.retomar(CALL_ID, "family", 60, checkin=True)
        edad = adaptador.segundos_reclamada(CALL_ID, checkin=True)

        stubber.assert_no_pending_responses()
    assert retomada == Reclamacion(None, PERSON_ID, None, None)
    assert edad == 7.0


def test_libera_un_checkin_exigiendo_una_fila() -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        _escritura(stubber, modulo.SQL_LIBERAR_CHECKIN, PARAMS_ID, 1)
        _escritura(stubber, modulo.SQL_LIBERAR_CHECKIN, PARAMS_ID, 0)
        adaptador = _adaptador(cliente)

        adaptador.liberar(CALL_ID, checkin=True)
        with pytest.raises(ErrorBaseDatos):
            adaptador.liberar(CALL_ID, checkin=True)


def test_cuenta_los_intentos_por_check_in_y_contacto() -> None:
    cliente = _cliente()
    parametros = [
        param_uuid("parent_call_id", CALL_ID),
        param_uuid("contact_id", CONTACTO_ID),
        CADUCIDAD,
    ]
    with Stubber(cliente) as stubber:
        _lectura(
            stubber,
            modulo.SQL_INTENTOS_AVISO_CHECKIN,
            parametros,
            [{"total": 2, "fallidos": 1, "ultimo": 2}],
        )

        intentos = _adaptador(cliente).intentos_aviso_checkin(CALL_ID, CONTACTO_ID)

    assert intentos == IntentosAviso(2, 1, 2)


def test_intentos_sin_fila_es_respuesta_inesperada() -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        stubber.add_response(
            "execute_statement", {"formattedRecords": "[]"}, expected_params=None
        )

        with pytest.raises(DatosInvalidos):
            _adaptador(cliente).intentos_aviso_checkin(CALL_ID, CONTACTO_ID)


@pytest.mark.parametrize(("filas", "esperado"), [(1, True), (0, False)])
def test_reserva_el_aviso_hijo_sin_alerta(filas: int, esperado: bool) -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        _escritura(stubber, modulo.SQL_RESERVAR_AVISO_CHECKIN, PARAMS_RESERVA, filas)

        assert _adaptador(cliente).reservar_aviso(RESERVA) is esperado


def test_reservar_con_una_respuesta_rara_es_error_de_base() -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        _escritura(stubber, modulo.SQL_RESERVAR_AVISO_CHECKIN, PARAMS_RESERVA, 2)

        with pytest.raises(ErrorBaseDatos):
            _adaptador(cliente).reservar_aviso(RESERVA)


def test_una_reserva_incoherente_se_rechaza_sin_tocar_la_base() -> None:
    con_regla = ReservaEscalado(
        NUEVO_ID, CALL_ID, None, PERSON_ID, "regla", None, DESTINATARIO, "v", 1
    )
    con_alerta_sin_regla = ReservaEscalado(
        NUEVO_ID, CALL_ID, CALL_ID, PERSON_ID, None, None, DESTINATARIO, "v", 1
    )
    adaptador = _adaptador(_cliente())

    with pytest.raises(DatosInvalidos):
        adaptador.reservar_aviso(con_regla)
    with pytest.raises(DatosInvalidos):
        adaptador.reservar_aviso(con_alerta_sin_regla)


def test_el_sql_de_checkin_esta_parametrizado_y_solo_toca_checkin() -> None:
    for sql in (
        modulo.SQL_RECLAMAR_CHECKIN,
        modulo.SQL_RETOMAR_CHECKIN,
        modulo.SQL_EDAD_RECLAMACION_CHECKIN,
        modulo.SQL_LIBERAR_CHECKIN,
    ):
        assert "purpose = 'checkin'" in sql
        assert "protocol_" not in sql
        assert "::" not in sql
    assert "alert_id IS NULL" in modulo.SQL_INTENTOS_AVISO_CHECKIN
    assert "alert_id IS NULL DO NOTHING" in modulo.SQL_RESERVAR_AVISO_CHECKIN


def test_e2_reclama_solo_un_checkin_terminado_hace_poco() -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        _lectura(
            stubber, modulo.SQL_RECLAMAR_CHECKIN_FIN, PARAMS_RECLAMAR, [FILA_CHECKIN]
        )

        reclamacion = _adaptador(cliente).reclamar(
            CALL_ID, "family", checkin=True, desde_fin_llamada=True
        )

        stubber.assert_no_pending_responses()
    assert reclamacion == Reclamacion(None, PERSON_ID, None, None)


def test_la_ventana_la_pone_el_sql_y_no_el_llamador() -> None:
    en_curso = modulo.SQL_RECLAMAR_CHECKIN
    terminada = modulo.SQL_RECLAMAR_CHECKIN_FIN

    # E1: llamada abierta y reciente (un check-in viejo o cerrado no se reclama).
    assert "ended_at IS NULL" in en_curso
    assert "requested_at > now() - make_interval(secs =>" in en_curso
    # E2: llamada terminada y dentro de la ventana (una abierta no cumple).
    assert "ended_at > now() - make_interval(secs =>" in terminada
    assert "ended_at IS NULL" not in terminada
    # La retoma (solo E2) lleva la misma ventana.
    assert "ended_at > now() - make_interval(secs =>" in modulo.SQL_RETOMAR_CHECKIN
    for sql in (en_curso, terminada, modulo.SQL_RETOMAR_CHECKIN):
        assert ":ventana" in sql
    assert VENTANA_CHECKIN_S == 6 * 3600
