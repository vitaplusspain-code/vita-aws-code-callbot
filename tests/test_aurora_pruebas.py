"""Adaptador de Aurora de `POST /pruebas`, con `Stubber` (sin red)."""

import json
import re
from typing import Any

import boto3
import pytest
from botocore.stub import ANY, Stubber

import adapters.aurora_pruebas as modulo
from adapters.aurora import INDICE_PROTOCOLO, param_texto, param_uuid
from adapters.aurora_lanzador import INDICE_CHECKIN_DIA
from adapters.aurora_pruebas import AuroraPruebas
from core.errores import CompaniaYaHechaHoy, DatosInvalidos, ErrorBaseDatos
from core.pruebas import (
    VERSION_NOVA_PRUEBA,
    PersonaPrueba,
    RepositorioPruebas,
)

CLUSTER = "arn:aws:rds:eu-west-1:000000000000:cluster:vita-dev-callbot-db"
SECRETO = "arn:aws:secretsmanager:eu-west-1:000000000000:secret:vita-dev-callbot-x"
BASE = "vitaplus"
CALL_ID = "44444444-4444-4444-8444-444444444444"
PERSONA = "d3e00000-0000-4000-8000-000000000014"
TELEFONO = "+34611111111"
_UUID = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}"
)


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


def _adaptador(cliente: Any) -> AuroraPruebas:
    return AuroraPruebas(cliente, CLUSTER, SECRETO, BASE)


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


def test_cumple_el_puerto() -> None:
    assert isinstance(_adaptador(_cliente()), RepositorioPruebas)


@pytest.mark.parametrize(
    "sql",
    [
        modulo.SQL_PERSONA_PRUEBA,
        modulo.SQL_LLAMADA_EN_CURSO,
        modulo.SQL_ALERTA_SIMULADA,
        modulo.SQL_RESERVAR_COMPANIA,
    ],
)
def test_todo_sql_va_parametrizado_en_el_esquema_callbot(sql: str) -> None:
    assert "callbot." in sql
    assert "public." not in sql
    assert "::" not in sql
    assert "%s" not in sql
    assert "{" not in sql


# -- persona_de_prueba -------------------------------------------------------


def test_persona_con_perfil_activo_trae_su_movil() -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        _lectura(
            stubber,
            modulo.SQL_PERSONA_PRUEBA,
            [param_uuid("person_id", PERSONA)],
            [{"person_id": PERSONA, "telefono": TELEFONO}],
        )

        persona = _adaptador(cliente).persona_de_prueba(PERSONA)

    assert persona == PersonaPrueba(PERSONA, TELEFONO)


def test_persona_sin_perfil_activo_no_tiene_movil() -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        _lectura(
            stubber,
            modulo.SQL_PERSONA_PRUEBA,
            [param_uuid("person_id", PERSONA)],
            [{"person_id": PERSONA, "telefono": None}],
        )

        persona = _adaptador(cliente).persona_de_prueba(PERSONA)

    assert persona == PersonaPrueba(PERSONA, None)


def test_persona_inexistente_es_none() -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        _lectura(
            stubber, modulo.SQL_PERSONA_PRUEBA, [param_uuid("person_id", PERSONA)], []
        )

        assert _adaptador(cliente).persona_de_prueba(PERSONA) is None


@pytest.mark.parametrize(
    "filas",
    [
        [{"person_id": PERSONA, "telefono": TELEFONO}] * 2,
        [{"person_id": PERSONA, "telefono": "no es un telefono"}],
        [{"person_id": PERSONA}],
        [{"person_id": PERSONA, "telefono": TELEFONO, "otro": 1}],
    ],
)
def test_persona_con_respuesta_rara_es_datos_invalidos(filas: list[Any]) -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        _lectura(
            stubber,
            modulo.SQL_PERSONA_PRUEBA,
            [param_uuid("person_id", PERSONA)],
            filas,
        )

        with pytest.raises(DatosInvalidos) as info:
            _adaptador(cliente).persona_de_prueba(PERSONA)

    assert TELEFONO not in str(info.value) + repr(info.value)


# -- hay_llamada_en_curso ----------------------------------------------------


def test_la_llamada_en_curso_mira_las_abiertas_y_recientes() -> None:
    sql = modulo.SQL_LLAMADA_EN_CURSO

    assert "c.person_id = :person_id" in sql
    assert "c.ended_at IS NULL" in sql
    assert f"interval '{modulo.MINUTOS_LLAMADA_EN_CURSO} minutes'" in sql


@pytest.mark.parametrize("en_curso", [True, False])
def test_lee_si_hay_llamada_en_curso(en_curso: bool) -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        _lectura(
            stubber,
            modulo.SQL_LLAMADA_EN_CURSO,
            [param_uuid("person_id", PERSONA)],
            [{"en_curso": en_curso}],
        )

        assert _adaptador(cliente).hay_llamada_en_curso(PERSONA) is en_curso


@pytest.mark.parametrize("filas", [[], [{"en_curso": "si"}], [{"en_curso": 1}]])
def test_llamada_en_curso_con_respuesta_rara_es_datos_invalidos(
    filas: list[Any],
) -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        _lectura(
            stubber,
            modulo.SQL_LLAMADA_EN_CURSO,
            [param_uuid("person_id", PERSONA)],
            filas,
        )

        with pytest.raises(DatosInvalidos):
            _adaptador(cliente).hay_llamada_en_curso(PERSONA)


# -- crear_alerta_simulada ---------------------------------------------------


@pytest.mark.parametrize("tipo", ["sos", "fall"])
def test_crea_la_alerta_de_reloj_del_tipo_pedido(tipo: str) -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        _escritura(
            stubber,
            modulo.SQL_ALERTA_SIMULADA,
            [
                param_uuid("id", ANY),
                param_uuid("person_id", PERSONA),
                param_texto("explanation", ANY),
                param_texto("detail", json.dumps({"kind": tipo, "simulada": True})),
            ],
            1,
        )

        alert_id = _adaptador(cliente).crear_alerta_simulada(PERSONA, tipo)

    assert _UUID.fullmatch(alert_id)


def test_no_reexporta_el_indice_del_dia() -> None:
    assert "INDICE_CHECKIN_DIA" not in modulo.__all__


def test_la_alerta_simulada_es_un_watch_alarm_critico() -> None:
    sql = modulo.SQL_ALERTA_SIMULADA

    assert sql.startswith("INSERT INTO callbot.callbot_open_alert")
    assert "'watch_alarm'" in sql
    assert "'critical'" in sql


@pytest.mark.parametrize("tipo", ["", "otro", "SOS", "fall; DELETE"])
def test_un_tipo_de_alerta_no_valido_se_rechaza_sin_tocar_la_base(tipo: str) -> None:
    cliente = _cliente()
    with Stubber(cliente):
        with pytest.raises(ValueError, match="tipo"):
            _adaptador(cliente).crear_alerta_simulada(PERSONA, tipo)


@pytest.mark.parametrize("filas", [0, 2])
def test_la_alerta_exige_exactamente_una_fila(filas: int) -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        _escritura(
            stubber,
            modulo.SQL_ALERTA_SIMULADA,
            [
                param_uuid("id", ANY),
                param_uuid("person_id", PERSONA),
                param_texto("explanation", ANY),
                param_texto("detail", ANY),
            ],
            filas,
        )

        with pytest.raises(ErrorBaseDatos):
            _adaptador(cliente).crear_alerta_simulada(PERSONA, "sos")


# -- reservar_compania -------------------------------------------------------

PARAMS_RESERVA = [
    param_uuid("call_id", CALL_ID),
    param_uuid("person_id", PERSONA),
    param_texto("phone", TELEFONO),
    param_texto("script_version", VERSION_NOVA_PRUEBA),
]


def test_la_reserva_es_un_checkin_de_prueba_con_el_movil_del_perfil() -> None:
    sql = modulo.SQL_RESERVAR_COMPANIA

    assert sql.startswith("INSERT INTO callbot.callbot_call")
    assert "'checkin'" in sql
    assert "CAST(:call_id AS uuid)" in sql
    assert "cp.person_id = :person_id AND cp.mobile_e164 = :phone" in sql
    assert "cp.active" in sql
    assert ":script_version" in sql


@pytest.mark.parametrize("filas", [0, 1])
def test_reserva_la_compania(filas: int) -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        _escritura(stubber, modulo.SQL_RESERVAR_COMPANIA, PARAMS_RESERVA, filas)

        reservada = _adaptador(cliente).reservar_compania(CALL_ID, PERSONA, TELEFONO)

    assert reservada is (filas == 1)


def _error_unicidad(restriccion: str) -> str:
    return (
        "ERROR: duplicate key value violates unique constraint "
        f'"{restriccion}"\n'
        "  Detail: Key already exists.; SQLState: 23505"
    )


def _reservar_con_error(codigo: str, mensaje: str) -> bool:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        stubber.add_client_error(
            "execute_statement",
            codigo,
            mensaje,
            expected_params=_esperado(
                modulo.SQL_RESERVAR_COMPANIA, PARAMS_RESERVA, False
            ),
        )

        return _adaptador(cliente).reservar_compania(CALL_ID, PERSONA, TELEFONO)


def test_el_indice_del_dia_es_compania_ya_hecha_hoy() -> None:
    mensaje = _error_unicidad(INDICE_CHECKIN_DIA)

    with pytest.raises(CompaniaYaHechaHoy):
        _reservar_con_error("BadRequestException", mensaje)


@pytest.mark.parametrize(
    "mensaje",
    [
        _error_unicidad("callbot_call_pkey"),
        _error_unicidad(INDICE_PROTOCOLO),
        "ERROR: duplicate key; SQLState: 23505",
        "ERROR: otra cosa; SQLState: 23503",
        "",
    ],
)
def test_otro_error_de_la_base_sigue_siendo_error(mensaje: str) -> None:
    with pytest.raises(ErrorBaseDatos) as info:
        _reservar_con_error("BadRequestException", mensaje)

    assert not isinstance(info.value, CompaniaYaHechaHoy)


def test_la_reserva_con_respuesta_rara_es_error_de_base() -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        _escritura(stubber, modulo.SQL_RESERVAR_COMPANIA, PARAMS_RESERVA, 3)

        with pytest.raises(ErrorBaseDatos):
            _adaptador(cliente).reservar_compania(CALL_ID, PERSONA, TELEFONO)
