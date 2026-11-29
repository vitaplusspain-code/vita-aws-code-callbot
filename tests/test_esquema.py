"""Fijan en qué esquema vive cada tabla que toca el código (decisión 39)."""

import re

import pytest

import adapters.aurora as modulo_aurora
import adapters.aurora_checkin as modulo_checkin
import adapters.aurora_lanzador as modulo_lanzador

MODULOS = (modulo_aurora, modulo_checkin, modulo_lanzador)
TABLAS_PUBLICAS = {"audit_log"}
CON_ESQUEMA = re.compile(r"\b([a-z_]+)\.([a-z_]+)\b")
SIN_ESQUEMA = re.compile(r"(?<![\w.])callbot_\w+")


def _sentencias() -> list[tuple[str, str]]:
    return [
        (f"{modulo.__name__}.{nombre}", valor)
        for modulo in MODULOS
        for nombre, valor in vars(modulo).items()
        if nombre.startswith("SQL_") and isinstance(valor, str)
    ]


def test_los_esquemas_son_dos_constantes_explicitas() -> None:
    assert modulo_aurora.ESQUEMA_CALLBOT == "callbot"
    assert modulo_aurora.ESQUEMA_PUBLICO == "public"
    assert not hasattr(modulo_aurora, "ESQUEMA")


def test_hay_sentencias_de_los_tres_modulos() -> None:
    nombres = {nombre.rsplit(".", 1)[0] for nombre, _ in _sentencias()}
    assert nombres == {modulo.__name__ for modulo in MODULOS}


@pytest.mark.parametrize(("nombre", "sql"), _sentencias())
def test_las_tablas_callbot_van_en_el_esquema_callbot(nombre: str, sql: str) -> None:
    assert "public.callbot_" not in sql
    assert SIN_ESQUEMA.findall(sql.replace("callbot.callbot_", "")) == []
    for esquema, tabla in CON_ESQUEMA.findall(sql):
        if tabla.startswith("callbot_"):
            assert esquema == "callbot", nombre


@pytest.mark.parametrize(("nombre", "sql"), _sentencias())
def test_audit_log_se_queda_en_public(nombre: str, sql: str) -> None:
    assert "callbot.audit_log" not in sql
    for esquema, tabla in CON_ESQUEMA.findall(sql):
        if tabla in TABLAS_PUBLICAS:
            assert esquema == "public", nombre


def test_el_registro_de_recepcion_escribe_en_public_audit_log() -> None:
    assert modulo_aurora.SQL_REGISTRAR_RECEPCION.startswith(
        "INSERT INTO public.audit_log"
    )


def test_no_se_lee_ninguna_tabla_de_vitaplus_en_public() -> None:
    for nombre, sql in _sentencias():
        for esquema, tabla in CON_ESQUEMA.findall(sql):
            if esquema == "public":
                assert tabla in TABLAS_PUBLICAS, nombre


@pytest.mark.parametrize(("nombre", "sql"), _sentencias())
def test_ninguna_sentencia_usa_casts_con_dos_puntos(nombre: str, sql: str) -> None:
    """La Data API lee `::` como parámetro: se usa `CAST(... AS ...)`."""
    assert "::" not in sql, nombre
