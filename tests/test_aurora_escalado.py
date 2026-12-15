import json
from typing import Any

import boto3
import pytest
from botocore.stub import Stubber

import adapters.aurora_escalado as modulo
from adapters.aurora import SQL_CONTACTO_PRINCIPAL, param_texto, param_uuid
from adapters.aurora_escalado import AuroraEscalado
from core.errores import DatosInvalidos, ErrorBaseDatos
from core.escalar import (
    IntentosAviso,
    Reclamacion,
    RepositorioEscalado,
    ReservaEscalado,
)
from tests.dobles_escalado import (
    ALERT_ID,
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
FILA_RECLAMACION = {
    "alert_id": ALERT_ID,
    "person_id": PERSON_ID,
    "alert_rule_id": "fall_confirmed",
    "alert_severity": "critical",
}
RESERVA = ReservaEscalado(
    call_id=NUEVO_ID,
    parent_call_id=CALL_ID,
    alert_id=ALERT_ID,
    person_id=PERSON_ID,
    rule_id="fall_confirmed",
    severity="critical",
    destinatario=DESTINATARIO,
    version_guion="aviso-v5",
    intento=2,
)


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


PARAMS_RECLAMAR = [
    param_texto("nivel", "family_urgent"),
    param_uuid("call_id", CALL_ID),
]
PARAMS_LIBERAR = [param_uuid("call_id", CALL_ID)]
PARAMS_NOMBRE = [param_uuid("person_id", PERSON_ID)]
PARAMS_INTENTOS = [
    param_uuid("alert_id", ALERT_ID),
    param_uuid("contact_id", CONTACTO_ID),
    {"name": "caducidad", "value": {"longValue": 60}},
]
PARAMS_RETOMAR = [
    param_texto("nivel", "family_urgent"),
    param_uuid("call_id", CALL_ID),
    {"name": "caducidad", "value": {"longValue": 60}},
]
PARAMS_AVISO_SALIDO = [param_uuid("call_id", CALL_ID)]
PARAMS_EDAD = [param_uuid("call_id", CALL_ID)]
PARAMS_RESERVA = [
    param_uuid("call_id", NUEVO_ID),
    param_uuid("person_id", PERSON_ID),
    param_uuid("alert_id", ALERT_ID),
    param_uuid("contact_id", CONTACTO_ID),
    param_texto("rule_id", "fall_confirmed"),
    param_texto("severity", "critical"),
    param_texto("phone", TELEFONO),
    param_texto("script_version", "aviso-v5"),
    {"name": "attempt", "value": {"longValue": 2}},
    param_uuid("parent_call_id", CALL_ID),
]

TODOS_LOS_SQL = [
    modulo.SQL_RECLAMAR,
    modulo.SQL_LIBERAR,
    modulo.SQL_NOMBRE_PERSONA,
    modulo.SQL_INTENTOS_AVISO,
    modulo.SQL_RESERVAR_AVISO,
    modulo.SQL_RETOMAR,
    modulo.SQL_AVISO_SALIDO,
    modulo.SQL_EDAD_RECLAMACION,
]


def test_cumple_el_puerto() -> None:
    assert isinstance(_adaptador(_cliente()), RepositorioEscalado)


# --- SQL ---------------------------------------------------------------------


@pytest.mark.parametrize("sql", TODOS_LOS_SQL)
def test_todo_sql_va_parametrizado_en_el_esquema_callbot_y_sin_casts_postgres(
    sql: str,
) -> None:
    assert "callbot." in sql
    assert "public." not in sql
    assert "::" not in sql
    assert "%s" not in sql
    assert "{" not in sql


def test_la_reclamacion_es_atomica_y_solo_toca_protocolos_sin_escalar() -> None:
    sql = modulo.SQL_RECLAMAR

    assert sql.startswith("UPDATE callbot.callbot_call SET escalated_at = now()")
    assert "escalation = :nivel" in sql
    assert "id = :call_id" in sql
    assert "escalated_at IS NULL" in sql
    assert "RETURNING alert_id, person_id, alert_rule_id, alert_severity" in sql
    for proposito in (
        "protocol_fall",
        "protocol_inactivity",
        "protocol_geofence",
        "protocol_watch",
    ):
        assert f"'{proposito}'" in sql
    assert "'checkin'" not in sql
    assert "'alert_notice'" not in sql


def test_la_reclamacion_excluye_la_fila_de_inactividad_nocturna() -> None:
    sql = modulo.SQL_RECLAMAR

    assert "error_code IS DISTINCT FROM 'inactividad_nocturna'" in sql
    assert modulo.CODIGO_INACTIVIDAD_NOCTURNA == "inactividad_nocturna"


def test_la_liberacion_solo_deshace_lo_reclamado_en_protocolos() -> None:
    sql = modulo.SQL_LIBERAR

    assert "escalated_at = NULL" in sql
    assert "escalation = NULL" in sql
    assert "id = :call_id" in sql
    assert "escalated_at IS NOT NULL" in sql
    assert "'protocol_fall'" in sql
    # Solo las columnas con UPDATE concedido a `callbot`.
    assert "outcome" not in sql


def test_la_reserva_enlaza_con_la_llamada_de_origen_y_respeta_el_indice() -> None:
    sql = modulo.SQL_RESERVAR_AVISO

    assert "parent_call_id" in sql
    assert ":parent_call_id" in sql
    assert "CAST(:attempt AS smallint)" in sql
    assert "'alert_notice'" in sql
    assert "ON CONFLICT (alert_id, alert_contact_id, attempt)" in sql
    assert "WHERE purpose = 'alert_notice' DO NOTHING" in sql


def test_la_retoma_es_atomica_solo_si_caduca_y_con_las_mismas_condiciones() -> None:
    sql = modulo.SQL_RETOMAR

    assert sql.startswith("UPDATE callbot.callbot_call SET escalated_at = now()")
    assert "escalation = :nivel" in sql
    assert "id = :call_id" in sql
    assert "escalated_at < now() - make_interval(secs => " in sql
    assert "CAST(:caducidad AS double precision)" in sql
    assert "RETURNING alert_id, person_id, alert_rule_id, alert_severity" in sql
    assert "'protocol_fall'" in sql
    assert "'checkin'" not in sql
    assert "error_code IS DISTINCT FROM 'inactividad_nocturna'" in sql


def test_el_aviso_salido_exige_hijo_con_contacto_y_sin_fallo() -> None:
    sql = modulo.SQL_AVISO_SALIDO

    assert "parent_call_id = :call_id" in sql
    assert "purpose = 'alert_notice'" in sql
    assert "connect_contact_id IS NOT NULL" in sql
    assert "outcome IS DISTINCT FROM 'failed'" in sql
    assert "UPDATE" not in sql


def test_la_edad_de_la_reclamacion_excluye_la_inactividad_nocturna() -> None:
    sql = modulo.SQL_EDAD_RECLAMACION

    assert "error_code IS DISTINCT FROM 'inactividad_nocturna'" in sql
    assert "'protocol_fall'" in sql
    assert "id = :call_id" in sql
    assert "UPDATE" not in sql


def test_la_reserva_huerfana_vieja_cuenta_como_fallida_en_el_recuento() -> None:
    sql = modulo.SQL_INTENTOS_AVISO

    assert "outcome = 'failed'" in sql
    assert "outcome IS NULL AND connect_contact_id IS NULL" in sql
    assert "requested_at < now() - make_interval(secs => " in sql
    assert "CAST(:caducidad AS double precision)" in sql
    # El total y el último intento siguen contando todas las filas (tope de 3).
    assert "count(*) AS total" in sql
    assert "COALESCE(max(attempt), 0) AS ultimo" in sql


# --- Reclamar ------------------------------------------------------------------


def test_reclama_y_devuelve_la_alerta() -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        _lectura(stubber, modulo.SQL_RECLAMAR, PARAMS_RECLAMAR, [FILA_RECLAMACION])

        reclamacion = _adaptador(cliente).reclamar(CALL_ID, "family_urgent")

        stubber.assert_no_pending_responses()
    assert reclamacion == Reclamacion(ALERT_ID, PERSON_ID, "fall_confirmed", "critical")


def test_sin_filas_alguien_ya_escalo() -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        _lectura(stubber, modulo.SQL_RECLAMAR, PARAMS_RECLAMAR, [])

        assert _adaptador(cliente).reclamar(CALL_ID, "family_urgent") is None


def test_una_llamada_sin_alerta_devuelve_los_campos_nulos() -> None:
    fila = {**FILA_RECLAMACION, "alert_id": None, "alert_rule_id": None}
    fila["alert_severity"] = None
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        _lectura(stubber, modulo.SQL_RECLAMAR, PARAMS_RECLAMAR, [fila])

        reclamacion = _adaptador(cliente).reclamar(CALL_ID, "family_urgent")

    assert reclamacion == Reclamacion(None, PERSON_ID, None, None)


@pytest.mark.parametrize(
    "filas",
    [
        [FILA_RECLAMACION, FILA_RECLAMACION],
        [{**FILA_RECLAMACION, "person_id": "no-es-uuid"}],
        [{**FILA_RECLAMACION, "extra": 1}],
        [{"alert_id": ALERT_ID}],
    ],
)
def test_una_respuesta_rara_es_datos_invalidos(filas: list[dict[str, Any]]) -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        _lectura(stubber, modulo.SQL_RECLAMAR, PARAMS_RECLAMAR, filas)

        with pytest.raises(DatosInvalidos):
            _adaptador(cliente).reclamar(CALL_ID, "family_urgent")


@pytest.mark.parametrize("nivel", ["none", "", "FAMILY", "family; DROP TABLE x"])
def test_un_nivel_no_valido_se_rechaza_sin_tocar_la_base(nivel: str) -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        with pytest.raises(DatosInvalidos):
            _adaptador(cliente).reclamar(CALL_ID, nivel)

        stubber.assert_no_pending_responses()


# --- Liberar ---------------------------------------------------------------------


def test_libera_la_reclamacion() -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        _escritura(stubber, modulo.SQL_LIBERAR, PARAMS_LIBERAR, 1)

        _adaptador(cliente).liberar(CALL_ID)

        stubber.assert_no_pending_responses()


@pytest.mark.parametrize("filas", [0, 2])
def test_liberar_exige_exactamente_una_fila(filas: int) -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        _escritura(stubber, modulo.SQL_LIBERAR, PARAMS_LIBERAR, filas)

        with pytest.raises(ErrorBaseDatos):
            _adaptador(cliente).liberar(CALL_ID)


# --- Retomar, aviso salido y edad ---------------------------------------------------


def test_retoma_la_reclamacion_caducada_y_devuelve_la_alerta() -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        _lectura(stubber, modulo.SQL_RETOMAR, PARAMS_RETOMAR, [FILA_RECLAMACION])

        reclamacion = _adaptador(cliente).retomar(CALL_ID, "family_urgent", 60)

        stubber.assert_no_pending_responses()
    assert reclamacion == Reclamacion(ALERT_ID, PERSON_ID, "fall_confirmed", "critical")


def test_si_otro_la_retomo_o_no_caduco_no_devuelve_nada() -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        _lectura(stubber, modulo.SQL_RETOMAR, PARAMS_RETOMAR, [])

        assert _adaptador(cliente).retomar(CALL_ID, "family_urgent", 60) is None


@pytest.mark.parametrize("nivel", ["none", "", "FAMILY"])
def test_retomar_rechaza_un_nivel_no_valido_sin_tocar_la_base(nivel: str) -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        with pytest.raises(DatosInvalidos):
            _adaptador(cliente).retomar(CALL_ID, nivel, 60)

        stubber.assert_no_pending_responses()


@pytest.mark.parametrize("caducidad", [0, -1])
def test_retomar_rechaza_una_caducidad_no_positiva(caducidad: int) -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        with pytest.raises(DatosInvalidos):
            _adaptador(cliente).retomar(CALL_ID, "family", caducidad)

        stubber.assert_no_pending_responses()


def test_retomar_con_filas_de_mas_es_datos_invalidos() -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        _lectura(
            stubber,
            modulo.SQL_RETOMAR,
            PARAMS_RETOMAR,
            [FILA_RECLAMACION, FILA_RECLAMACION],
        )

        with pytest.raises(DatosInvalidos):
            _adaptador(cliente).retomar(CALL_ID, "family_urgent", 60)


@pytest.mark.parametrize("esperado", [True, False])
def test_lee_si_el_aviso_ya_salio(esperado: bool) -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        _lectura(
            stubber,
            modulo.SQL_AVISO_SALIDO,
            PARAMS_AVISO_SALIDO,
            [{"salido": esperado}],
        )

        assert _adaptador(cliente).aviso_salido(CALL_ID) is esperado


@pytest.mark.parametrize(
    "filas", [[], [{"salido": 1}], [{"salido": True}] * 2, [{"otro": True}]]
)
def test_un_aviso_salido_raro_es_datos_invalidos(filas: list[dict[str, Any]]) -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        _lectura(stubber, modulo.SQL_AVISO_SALIDO, PARAMS_AVISO_SALIDO, filas)

        with pytest.raises(DatosInvalidos):
            _adaptador(cliente).aviso_salido(CALL_ID)


@pytest.mark.parametrize(
    ("filas", "esperado"),
    [([{"segundos": 12.5}], 12.5), ([{"segundos": 0}], 0.0), ([], None)],
)
def test_lee_los_segundos_de_la_reclamacion(
    filas: list[dict[str, Any]], esperado: float | None
) -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        _lectura(stubber, modulo.SQL_EDAD_RECLAMACION, PARAMS_EDAD, filas)

        assert _adaptador(cliente).segundos_reclamada(CALL_ID) == esperado


@pytest.mark.parametrize(
    "filas",
    [
        [{"segundos": -1}],
        [{"segundos": "5"}],
        [{"segundos": True}],
        [{"segundos": None}],
        [{"segundos": 1}, {"segundos": 2}],
    ],
)
def test_unos_segundos_raros_son_datos_invalidos(filas: list[dict[str, Any]]) -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        _lectura(stubber, modulo.SQL_EDAD_RECLAMACION, PARAMS_EDAD, filas)

        with pytest.raises(DatosInvalidos):
            _adaptador(cliente).segundos_reclamada(CALL_ID)


# --- Nombre ----------------------------------------------------------------------


def test_lee_el_nombre_de_la_persona() -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        _lectura(
            stubber, modulo.SQL_NOMBRE_PERSONA, PARAMS_NOMBRE, [{"nombre": " Ana "}]
        )

        assert _adaptador(cliente).nombre_persona(PERSON_ID) == "Ana"


def test_sin_persona_devuelve_none() -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        _lectura(stubber, modulo.SQL_NOMBRE_PERSONA, PARAMS_NOMBRE, [])

        assert _adaptador(cliente).nombre_persona(PERSON_ID) is None


@pytest.mark.parametrize(
    "filas",
    [
        [{"nombre": "Ana"}, {"nombre": "Eva"}],
        [{"nombre": "Ana 2"}],
        [{"nombre": ""}],
        [{"nombre": None}],
    ],
)
def test_un_nombre_invalido_o_duplicado_es_datos_invalidos(
    filas: list[dict[str, Any]],
) -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        _lectura(stubber, modulo.SQL_NOMBRE_PERSONA, PARAMS_NOMBRE, filas)

        with pytest.raises(DatosInvalidos):
            _adaptador(cliente).nombre_persona(PERSON_ID)


# --- Intentos --------------------------------------------------------------------


def test_lee_los_intentos_de_aviso() -> None:
    fila = {"total": 2, "fallidos": 2, "ultimo": 2}
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        _lectura(stubber, modulo.SQL_INTENTOS_AVISO, PARAMS_INTENTOS, [fila])

        intentos = _adaptador(cliente).intentos_aviso(ALERT_ID, CONTACTO_ID)

    assert intentos == IntentosAviso(2, 2, 2)


@pytest.mark.parametrize(
    "filas",
    [
        [],
        [{"total": 1, "fallidos": 0, "ultimo": 1}] * 2,
        [{"total": "1", "fallidos": 0, "ultimo": 1}],
        [{"total": 1, "fallidos": 2, "ultimo": 1}],
        [{"total": -1, "fallidos": 0, "ultimo": 0}],
    ],
)
def test_unos_intentos_incoherentes_son_datos_invalidos(
    filas: list[dict[str, Any]],
) -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        _lectura(stubber, modulo.SQL_INTENTOS_AVISO, PARAMS_INTENTOS, filas)

        with pytest.raises(DatosInvalidos):
            _adaptador(cliente).intentos_aviso(ALERT_ID, CONTACTO_ID)


# --- Reservar ----------------------------------------------------------------------


def test_reserva_el_aviso_con_el_padre_y_el_intento() -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        _escritura(stubber, modulo.SQL_RESERVAR_AVISO, PARAMS_RESERVA, 1)

        assert _adaptador(cliente).reservar_aviso(RESERVA) is True

        stubber.assert_no_pending_responses()


def test_si_el_intento_ya_existe_no_lo_reserva() -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        _escritura(stubber, modulo.SQL_RESERVAR_AVISO, PARAMS_RESERVA, 0)

        assert _adaptador(cliente).reservar_aviso(RESERVA) is False


def test_reservar_con_una_respuesta_rara_es_error_de_base() -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        _escritura(stubber, modulo.SQL_RESERVAR_AVISO, PARAMS_RESERVA, 2)

        with pytest.raises(ErrorBaseDatos):
            _adaptador(cliente).reservar_aviso(RESERVA)


def test_el_adaptador_hereda_la_lectura_del_contacto_principal() -> None:
    cliente = _cliente()
    fila = {
        "contacto_id": CONTACTO_ID,
        "nombre": "Francisco",
        "telefono": TELEFONO,
    }
    with Stubber(cliente) as stubber:
        _lectura(
            stubber,
            SQL_CONTACTO_PRINCIPAL,
            [param_uuid("person_id", PERSON_ID)],
            [fila],
        )

        assert _adaptador(cliente).contacto_principal(PERSON_ID) == DESTINATARIO


def test_los_intentos_cuentan_los_que_llegaron_a_tener_contacto() -> None:
    fila = {"total": 2, "fallidos": 2, "ultimo": 2, "con_contacto": 1}
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        _lectura(stubber, modulo.SQL_INTENTOS_AVISO, PARAMS_INTENTOS, [fila])

        intentos = _adaptador(cliente).intentos_aviso(ALERT_ID, CONTACTO_ID)

    assert intentos == IntentosAviso(2, 2, 2, 1)


def test_el_conteo_con_contacto_solo_cuenta_filas_con_connect_contact_id() -> None:
    for sql in (modulo.SQL_INTENTOS_AVISO, modulo.SQL_INTENTOS_AVISO_CHECKIN):
        assert "FILTER (WHERE connect_contact_id IS NOT NULL) AS con_contacto" in sql
