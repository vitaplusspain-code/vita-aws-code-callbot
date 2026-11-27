"""Aurora de la conversación con llamadas de protocolo (Stubber, sin red)."""

import json
from typing import Any

import boto3
import pytest
from botocore.stub import Stubber

import adapters.aurora_checkin as modulo
from adapters.aurora import param_texto, param_texto_o_nulo, param_uuid
from adapters.aurora_checkin import AuroraCheckin
from core.checkin import Observacion
from core.checkin_guion import Trato
from core.protocolos.catalogo import PROTOCOLOS
from core.protocolos.motor import EstadoProtocolo, TurnoProtocolo
from core.puertos_checkin import DatosConversacion
from core.riesgo import SenalRiesgo, TipoRiesgo

CLUSTER = "arn:aws:rds:eu-west-1:000000000000:cluster:vita-dev-callbot-db"
SECRETO = "arn:aws:secretsmanager:eu-west-1:000000000000:secret:vita-dev-callbot-x"
CALL_ID = "44444444-4444-4444-4444-444444444444"
CONTACTO = "5f0a9c2e-7777-4888-9999-aaaabbbbcccc"
P2 = PROTOCOLOS["protocol_fall"]
PARAMS_CALL = [param_uuid("call_id", CALL_ID), param_texto("contacto_id", CONTACTO)]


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
        "database": "vitaplus",
        "sql": sql,
        "parameters": parametros,
    }
    if lectura:
        esperado["formatRecordsAs"] = "JSON"
    return esperado


def _lectura(stubber: Stubber, sql: str, params: list[Any], filas: Any) -> None:
    stubber.add_response(
        "execute_statement",
        {"formattedRecords": json.dumps(filas)},
        _esperado(sql, params, True),
    )


def _escritura(stubber: Stubber, sql: str, params: list[Any], filas: int) -> None:
    stubber.add_response(
        "execute_statement",
        {"numberOfRecordsUpdated": filas},
        _esperado(sql, params, False),
    )


def _bool(nombre: str, valor: bool) -> dict[str, Any]:
    return {"name": nombre, "value": {"booleanValue": valor}}


def _params_salida(codigo: str) -> list[dict[str, Any]]:
    salida = P2.salida(codigo)
    return [
        *PARAMS_CALL,
        param_texto("protocol_exit", salida.codigo),
        _bool("human_validation_required", salida.validacion_humana),
        _bool("emergency_recommended", salida.emergencias_si_procede),
    ]


def _params_riesgo(tipo: str, frase: str, accion: str) -> list[dict[str, Any]]:
    return [
        *PARAMS_CALL,
        param_texto("kind", tipo),
        param_texto("verbatim", frase),
        param_texto("action_taken", accion),
    ]


def _params_obs(obs: Observacion, frase: str | None = None) -> list[Any]:
    return [
        *PARAMS_CALL,
        param_texto("indicator_code", obs.indicator_code),
        param_texto_o_nulo("value_code", obs.value_code),
        param_texto_o_nulo("value_text", obs.value_text),
        param_texto("verbatim", obs.verbatim if frase is None else frase),
        param_texto("question_version", P2.version),
    ]


def _turno(
    nodo: str = "p2_levantarse",
    *,
    salida: str | None = None,
    observaciones: tuple[Observacion, ...] = (),
    senal: SenalRiesgo | None = None,
    absorbido: bool = False,
) -> TurnoProtocolo:
    return TurnoProtocolo(
        estado=EstadoProtocolo(P2.version, "fin" if salida else nodo),
        texto_a_decir="texto",
        observaciones=observaciones,
        senal_riesgo=senal,
        salida=P2.salida(salida) if salida else None,
        riesgo_absorbido=absorbido,
    )


CAIDO = Observacion("caida_confirmada", "si", None, "me he caído")
LEVANTARSE = Observacion("puede_levantarse", "no", None, "no puedo levantarme")


def _guardar(turno: TurnoProtocolo, *pasos: tuple[str, list[Any]]) -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        for sql, params in pasos:
            _escritura(stubber, sql, params, 1)
        AuroraCheckin(cliente, CLUSTER, SECRETO, "vitaplus").guardar_turno(
            CALL_ID, CONTACTO, turno
        )
        stubber.assert_no_pending_responses()


# --- SQL ------------------------------------------------------------------------


def test_el_filtro_de_llamada_activa_acepta_checkin_y_cada_protocolo() -> None:
    assert modulo.PROPOSITOS_DE_CONVERSACION == (
        "checkin",
        "protocol_fall",
        "protocol_geofence",
        "protocol_inactivity",
    )
    for sql in (modulo.SQL_DATOS, modulo.SQL_SALIDA, modulo.SQL_CERRAR):
        assert "purpose IN ('checkin', 'protocol_fall'" in sql
        assert "ended_at IS NULL" in sql
        assert "connect_contact_id = :contacto_id" in sql


def test_el_filtro_no_admite_el_aviso_a_familiares() -> None:
    assert "alert_notice" not in modulo.SQL_DATOS


def test_sql_salida_actualiza_solo_las_columnas_de_la_salida() -> None:
    sql = modulo.SQL_SALIDA

    for columna in (
        "protocol_exit = :protocol_exit",
        "human_validation_required = :human_validation_required",
        "emergency_recommended = :emergency_recommended",
    ):
        assert columna in sql
    assert ":call_id" in sql
    assert "escalated_at" not in sql  # la reclamación es del escalador
    assert "escalation" not in sql  # también la escribe solo la reclamación
    assert "{" not in sql


def test_sql_datos_devuelve_tambien_el_proposito() -> None:
    assert "c.purpose AS proposito" in modulo.SQL_DATOS


# --- datos ----------------------------------------------------------------------


@pytest.mark.parametrize("proposito", ["checkin", "protocol_fall"])
def test_datos_devuelve_el_proposito(proposito: str) -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        _lectura(
            stubber,
            modulo.SQL_DATOS,
            PARAMS_CALL,
            [{"nombre": "Carmen", "trato": "tu", "proposito": proposito}],
        )

        datos = AuroraCheckin(cliente, CLUSTER, SECRETO, "vitaplus").datos(
            CALL_ID, CONTACTO
        )

    assert datos == DatosConversacion("Carmen", Trato.TU, proposito)


# --- guardar_turno --------------------------------------------------------------


def test_salida_se_guarda_despues_de_las_observaciones_y_antes_del_cierre() -> None:
    _guardar(
        _turno(salida="fall_cannot_get_up", observaciones=(CAIDO, LEVANTARSE)),
        (modulo.SQL_FICHA, PARAMS_CALL),
        (modulo.SQL_OBSERVACION, _params_obs(CAIDO)),
        (modulo.SQL_OBSERVACION, _params_obs(LEVANTARSE)),
        (modulo.SQL_SALIDA, _params_salida("fall_cannot_get_up")),
        (modulo.SQL_CERRAR, PARAMS_CALL),
    )


def test_question_version_es_la_version_del_protocolo() -> None:
    assert _params_obs(CAIDO)[-1] == param_texto("question_version", "p2-caida-v1")


def test_turno_intermedio_no_toca_la_salida() -> None:
    _guardar(
        _turno(observaciones=(CAIDO,)),
        (modulo.SQL_FICHA, PARAMS_CALL),
        (modulo.SQL_OBSERVACION, _params_obs(CAIDO)),
        (modulo.SQL_CONTESTADA, PARAMS_CALL),
    )


@pytest.mark.parametrize(
    "codigo", ["no_fall", "fall_help", "fall_unwell", "no_response"]
)
def test_cada_salida_marca_su_escalado_y_sus_banderas(codigo: str) -> None:
    _guardar(
        _turno(salida=codigo),
        (modulo.SQL_FICHA, PARAMS_CALL),
        (modulo.SQL_SALIDA, _params_salida(codigo)),
        (modulo.SQL_CERRAR, PARAMS_CALL),
    )


def test_salida_con_validacion_humana_marca_las_dos_banderas() -> None:
    params = _params_salida("fall_unwell")

    assert _bool("human_validation_required", True) in params
    assert _bool("emergency_recommended", True) in params
    assert not any(p["name"] == "escalation" for p in params)


def test_riesgo_absorbido_con_conversacion_en_marcha_se_guarda_como_noted() -> None:
    senal = SenalRiesgo(TipoRiesgo.FALL, "me he caído")
    _guardar(
        _turno(observaciones=(CAIDO,), senal=senal, absorbido=True),
        (modulo.SQL_FICHA, PARAMS_CALL),
        (modulo.SQL_RIESGO, _params_riesgo("fall", "me he caído", "noted")),
        (modulo.SQL_OBSERVACION, _params_obs(CAIDO)),
        (modulo.SQL_CONTESTADA, PARAMS_CALL),
    )


@pytest.mark.parametrize(
    ("salida", "accion"),
    [
        ("fall_help", "family_notice"),
        ("fall_cannot_get_up", "family_notice_urgent"),
        ("fall_unwell", "family_notice_urgent"),
    ],
)
def test_riesgo_con_salida_que_escala_guarda_el_aviso_a_la_familia(
    salida: str, accion: str
) -> None:
    senal = SenalRiesgo(TipoRiesgo.CHEST_PAIN, "me duele el pecho")
    _guardar(
        _turno(salida=salida, senal=senal),
        (modulo.SQL_FICHA, PARAMS_CALL),
        (modulo.SQL_RIESGO, _params_riesgo("chest_pain", "me duele el pecho", accion)),
        (modulo.SQL_SALIDA, _params_salida(salida)),
        (modulo.SQL_CERRAR, PARAMS_CALL),
    )


def test_el_riesgo_va_justo_tras_la_ficha_y_la_salida_tras_las_observaciones() -> None:
    senal = SenalRiesgo(TipoRiesgo.CHEST_PAIN, "me duele el pecho")
    _guardar(
        _turno(salida="fall_unwell", observaciones=(CAIDO,), senal=senal),
        (modulo.SQL_FICHA, PARAMS_CALL),
        (
            modulo.SQL_RIESGO,
            _params_riesgo("chest_pain", "me duele el pecho", "family_notice_urgent"),
        ),
        (modulo.SQL_OBSERVACION, _params_obs(CAIDO)),
        (modulo.SQL_SALIDA, _params_salida("fall_unwell")),
        (modulo.SQL_CERRAR, PARAMS_CALL),
    )


def test_autolesion_en_un_protocolo_se_guarda_sin_frase() -> None:
    frase = "quiero morirme de verdad"
    senal = SenalRiesgo(TipoRiesgo.SELF_HARM, frase)
    sensible = Observacion("caida_confirmada", "si", None, frase)
    _guardar(
        _turno(salida="fall_unwell", observaciones=(sensible,), senal=senal),
        (modulo.SQL_FICHA, PARAMS_CALL),
        (modulo.SQL_RIESGO, _params_riesgo("self_harm", "", "family_notice_urgent")),
        (modulo.SQL_OBSERVACION, _params_obs(sensible, "")),
        (modulo.SQL_SALIDA, _params_salida("fall_unwell")),
        (modulo.SQL_CERRAR, PARAMS_CALL),
    )


def test_salida_en_llamada_ajena_lanza_y_no_cierra() -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        _escritura(stubber, modulo.SQL_FICHA, PARAMS_CALL, 1)
        _escritura(stubber, modulo.SQL_SALIDA, _params_salida("no_fall"), 0)

        with pytest.raises(modulo.ErrorBaseDatos):
            AuroraCheckin(cliente, CLUSTER, SECRETO, "vitaplus").guardar_turno(
                CALL_ID, CONTACTO, _turno(salida="no_fall")
            )

        stubber.assert_no_pending_responses()


def _columnas_del_set(sql: str) -> set[str]:
    """Columnas que escribe un `UPDATE ... SET a = :x, b = :y WHERE ...`."""
    asignaciones = sql.split(" SET ", 1)[1].split(" WHERE ", 1)[0]
    return {parte.split("=")[0].strip() for parte in asignaciones.split(", ")}


def _cumple_check_escalated_at(fila: dict[str, Any]) -> bool:
    """`callbot_call_escalated_at_check` de la migración 0015."""
    return (
        fila["escalation"] is None
        or fila["escalation"] == "none"
        or fila["escalated_at"] is not None
    )


def test_la_salida_no_escribe_escalation_ni_escalated_at() -> None:
    columnas = _columnas_del_set(modulo.SQL_SALIDA)

    assert columnas == {
        "protocol_exit",
        "human_validation_required",
        "emergency_recommended",
    }


@pytest.mark.parametrize(
    ("proposito", "codigo"),
    [
        (proposito, salida.codigo)
        for proposito, protocolo in PROTOCOLOS.items()
        for salida in protocolo.salidas
    ],
)
def test_guardar_la_salida_no_viola_el_check_de_escalated_at(
    proposito: str, codigo: str
) -> None:
    """Toda salida del catálogo (también las que escalan) deja la fila válida."""
    salida = PROTOCOLOS[proposito].salida(codigo)
    capturado: list[list[dict[str, Any]]] = []
    adaptador = AuroraCheckin.__new__(AuroraCheckin)
    adaptador._escribir = lambda sql, params: (  # type: ignore[method-assign]
        capturado.append(params) or 1
    )

    adaptador._guardar_salida(PARAMS_CALL, salida)

    nombres = {p["name"] for p in capturado[0]}
    assert "escalation" not in nombres
    # La fila parte sin reclamar (escalation y escalated_at NULL) y solo cambia
    # lo que dice el SET: nunca estas dos columnas.
    fila: dict[str, Any] = {"escalation": None, "escalated_at": None}
    for columna in _columnas_del_set(modulo.SQL_SALIDA) & set(fila):
        fila[columna] = "family_urgent"
    assert _cumple_check_escalated_at(fila)
