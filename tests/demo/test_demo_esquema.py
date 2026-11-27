"""Las columnas que usa el SQL del frontal existen en las migraciones de infra."""

import re
from pathlib import Path

import acciones
import protocolos
import pytest

BBDD = Path(__file__).resolve().parents[3] / "vita-aws-infra-callbot" / "docs" / "bbdd"
MIGRACIONES = ("0013_callbot_esquema.sql", "0014_alerta_detalle.sql")
COLUMNAS_USADAS = {
    "callbot_open_alert": "id person_id rule_id severity opened_at explanation detail",
    "callbot_profile": "person_id call_time call_days active updated_at",
    "callbot_call": (
        "id purpose person_id requested_at alert_id outcome error_code "
        "answered_at ended_at acknowledged_at"
    ),
    "callbot_observation": (
        "call_id indicator_code value_code value_number value_text verbatim created_at"
    ),
    "callbot_risk_signal": "call_id kind verbatim action_taken detected_at",
    "callbot_checkin": "call_id summary",
}


def _esquema() -> dict[str, set[str]]:
    """Columnas por tabla: los CREATE TABLE de la 0013 y los ADD COLUMN de la 0014."""
    if not all((BBDD / m).exists() for m in MIGRACIONES):
        pytest.skip("No está el repo de infra junto a este.")
    tablas: dict[str, set[str]] = {}
    for nombre in MIGRACIONES:
        sql = "\n".join(
            linea
            for linea in (BBDD / nombre).read_text(encoding="utf-8").splitlines()
            if not linea.lstrip().startswith("--")
        )
        for tabla, cuerpo in re.findall(
            r"CREATE TABLE IF NOT EXISTS callbot\.(\w+) \((.*?)\n\);", sql, re.S
        ):
            tablas[tabla] = {
                m.group(1)
                for m in re.finditer(r"^\s{4}(\w+)\s+\w", cuerpo, re.M)
                if m.group(1) not in {"CHECK", "UNIQUE", "FOREIGN", "PRIMARY"}
            }
        for tabla, columna in re.findall(
            r"ALTER TABLE callbot\.(\w+) ADD COLUMN IF NOT EXISTS (\w+)", sql
        ):
            tablas[tabla].add(columna)
    return tablas


def _sql_de_acciones() -> str:
    constantes = [
        valor
        for nombre, valor in vars(acciones).items()
        if nombre.startswith("_SQL_") and isinstance(valor, str)
    ]
    return "\n".join([*constantes, *acciones._SQL_BORRAR_CHECKIN])


def test_las_tablas_y_columnas_que_usa_el_frontal_existen() -> None:
    esquema = _esquema()

    for tabla, columnas in COLUMNAS_USADAS.items():
        assert tabla in esquema
        assert set(columnas.split()) <= esquema[tabla], tabla


def test_el_frontal_no_usa_tablas_fuera_de_la_lista_comprobada() -> None:
    usadas = set(re.findall(r"callbot\.(callbot_\w+)", _sql_de_acciones()))

    assert usadas <= set(COLUMNAS_USADAS)


def test_la_lista_de_columnas_no_se_ha_quedado_vieja() -> None:
    sql = _sql_de_acciones()

    for columnas in COLUMNAS_USADAS.values():
        for columna in columnas.split():
            assert re.search(rf"\b{columna}\b", sql), columna


# -- Columnas de la 0015 (protocolos) ---------------------------------------

COLUMNAS_PROTOCOLOS = (
    "protocol_exit escalation escalated_at human_validation_required "
    "emergency_recommended parent_call_id"
).split()


def test_las_columnas_de_protocolos_se_usan_en_las_consultas() -> None:
    sql = _sql_de_acciones()

    for columna in COLUMNAS_PROTOCOLOS:
        assert re.search(rf"\b{columna}\b", sql), columna


def test_la_0015_crea_las_columnas_y_los_purpose_de_protocolos() -> None:
    ficheros = sorted(BBDD.glob("0015_*.sql"))
    if not ficheros:
        pytest.skip("La migración 0015 aún no está integrada en el repo de infra.")
    sql = "\n".join(
        linea
        for linea in ficheros[0].read_text(encoding="utf-8").splitlines()
        if not linea.lstrip().startswith("--")
    )

    for columna in COLUMNAS_PROTOCOLOS:
        assert re.search(rf"\b{columna}\b", sql), columna
    for proposito in protocolos.PROPOSITOS_PROTOCOLO:
        assert proposito in sql
