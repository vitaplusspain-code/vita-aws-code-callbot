"""La compañía de prueba no cuenta como check-in real (ni escala ni bloquea)."""

import adapters.aurora_fin_llamada as fin
import adapters.aurora_lanzador as lanzador
from core.lanzador import VERSION_NOVA_PRUEBA

EXCLUSION = "script_version IS DISTINCT FROM '" + VERSION_NOVA_PRUEBA + "'"


def test_la_version_de_prueba_es_la_del_servicio_de_pruebas() -> None:
    from core.pruebas import VERSION_NOVA_PRUEBA as DE_PRUEBAS

    assert VERSION_NOVA_PRUEBA == DE_PRUEBAS == "nova-v1-prueba"


def test_el_fin_de_llamada_no_escala_el_checkin_de_prueba() -> None:
    assert f"purpose = 'checkin' AND {EXCLUSION}" in fin.SQL_PENDIENTE
    assert "escalated_at IS NULL" in fin.SQL_PENDIENTE


def test_el_lanzador_no_cuenta_el_checkin_de_prueba_como_el_de_hoy() -> None:
    assert f"c.{EXCLUSION}" in lanzador.SQL_CANDIDATOS
    assert f"c.{EXCLUSION}" in lanzador.SQL_RESERVAR_CHECKIN


def test_el_tope_diario_no_cuenta_el_checkin_de_prueba() -> None:
    assert f"t.{EXCLUSION}" in lanzador.SQL_BAJO_TOPE
