import re
from pathlib import Path
from uuid import UUID

import pytest
from personas import PERSONAS, fichas_de, persona_por_etiqueta

from core.checkin_guion import Paso

MAYOR_GABRIELA = "d3e00000-0000-4000-8000-000000000014"
CUENTA_GABRIELA = "d3e00000-0000-4000-8000-000000000024"
SQL_DEMO = Path(__file__).resolve().parents[2] / "demo" / "datos-demo.sql"


def test_las_etiquetas_son_las_cuatro_del_desplegable() -> None:
    assert [p.etiqueta for p in PERSONAS] == ["Fran", "Tomás", "Jaime", "Gabriela"]


def test_los_uuid_son_validos_y_no_se_repiten() -> None:
    ids = [p.mayor_id for p in PERSONAS]

    assert len(set(ids)) == 4
    assert all(str(UUID(i)) == i for i in ids)


def test_los_uuid_coinciden_con_los_datos_de_demo() -> None:
    sql = SQL_DEMO.read_text(encoding="utf-8")

    for persona in PERSONAS:
        assert persona.mayor_id in sql


def test_los_datos_de_demo_solo_tienen_huecos_de_los_cuatro_moviles() -> None:
    sql = SQL_DEMO.read_text(encoding="utf-8")
    sin_comentarios = "\n".join(
        linea for linea in sql.splitlines() if not linea.startswith("--")
    )

    huecos = set(re.findall(r"<[A-Z_]+>", sin_comentarios))

    assert huecos == {
        "<MOVIL_FRANCISCO>",
        "<MOVIL_TOMAS>",
        "<MOVIL_JAIME>",
        "<MOVIL_GABRIELA>",
    }
    assert "+34" not in sin_comentarios


def test_persona_por_etiqueta_devuelve_la_persona() -> None:
    assert persona_por_etiqueta("Jaime").nombre_mayor == "Remedios"


def test_persona_por_etiqueta_desconocida_falla() -> None:
    with pytest.raises(KeyError):
        persona_por_etiqueta("Nadie")


def test_los_familiares_son_los_de_la_demo() -> None:
    assert [p.nombre_familiar for p in PERSONAS] == ["Gabriela"] * 4
    assert [p.nombre_mayor for p in PERSONAS] == [
        "Carmen",
        "Antonio",
        "Remedios",
        "Dolores",
    ]
    assert PERSONAS[3].mayor_id == MAYOR_GABRIELA


def test_los_iconos_distinguen_abuela_y_abuelo() -> None:
    assert [p.icono_mayor for p in PERSONAS] == ["👵", "👴", "👵", "👵"]


def test_las_fichas_son_la_del_mayor_y_la_del_familiar() -> None:
    mayor, familiar = fichas_de(persona_por_etiqueta("Tomás"))

    assert (mayor.icono, mayor.nombre) == ("👴", "Antonio")
    assert mayor.papel == "Persona mayor · recibe la llamada de compañía (hito 2)"
    assert (familiar.icono, familiar.nombre) == ("🧑", "Gabriela")
    assert familiar.papel == "Familiar · recibe el aviso urgente (hito 1)"


def test_los_sql_de_nombres_no_llevan_parentesis_ni_telefonos() -> None:
    demo = SQL_DEMO.read_text(encoding="utf-8")
    nombres = SQL_DEMO.with_name("nombres-familiares-demo.sql").read_text(
        encoding="utf-8"
    )
    sentencias = [
        linea for linea in nombres.splitlines() if linea and not linea.startswith("--")
    ]

    assert "(hija)" not in demo and "(hijo)" not in demo and "(nieta)" not in demo
    assert len(sentencias) == 3
    for sentencia in sentencias:
        assert sentencia.startswith("UPDATE callbot.callbot_contact SET display_name")
        assert (
            "WHERE account_id = CAST('d3e00000-0000-4000-8000-0000000000" in sentencia
        )
        assert "AND person_id = CAST(" in sentencia
    codigo = " ".join(sentencias)
    assert "<MOVIL" not in codigo and "+34" not in codigo
    assert "phone" not in codigo and "mobile" not in codigo


def test_los_datos_de_demo_ponen_a_gabriela_en_prioridad_1_de_todas() -> None:
    sql = SQL_DEMO.read_text(encoding="utf-8")
    contactos = re.findall(
        r"INSERT INTO callbot\.callbot_alert_contact .*? VALUES "
        r"\(CAST\('(\S+?)' AS uuid\), CAST\('(\S+?)' AS uuid\), "
        r"(\d), '(<\w+>)'\)",
        sql,
    )
    de_gabriela = [c for c in contactos if c[1] == CUENTA_GABRIELA]
    familiares = [c for c in contactos if c[1] != CUENTA_GABRIELA]

    assert sorted(c[0] for c in de_gabriela) == sorted(p.mayor_id for p in PERSONAS)
    assert {(c[2], c[3]) for c in de_gabriela} == {("1", "<MOVIL_GABRIELA>")}
    assert len(familiares) == 3
    assert {c[2] for c in familiares} == {"2"}


def test_los_datos_de_demo_dan_a_dolores_su_perfil_y_consentimientos() -> None:
    sql = SQL_DEMO.read_text(encoding="utf-8")
    ficha = f"CAST('{MAYOR_GABRIELA}' AS uuid), '<MOVIL_GABRIELA>', NULL, NULL, 'usted'"

    assert f"CAST('{MAYOR_GABRIELA}' AS uuid), 'Dolores'" in sql
    assert ficha in sql
    assert f"(CAST('{MAYOR_GABRIELA}' AS uuid))" in sql  # consentimientos


def test_el_sql_de_tuteo_solo_actualiza_el_trato_de_los_tres_mayores() -> None:
    sql = SQL_DEMO.with_name("tuteo-demo.sql").read_text(encoding="utf-8")
    sentencias = [
        linea for linea in sql.splitlines() if linea and not linea.startswith("--")
    ]

    assert len(sentencias) == 1
    sentencia = sentencias[0]
    assert sentencia.startswith(
        "UPDATE callbot.callbot_profile SET address_form = 'tu' WHERE person_id IN"
    )
    for persona in PERSONAS[:3]:
        assert f"CAST('{persona.mayor_id}' AS uuid)" in sentencia
    assert sentencia.count("CAST(") == 3
    assert "<MOVIL" not in sentencia and "mobile" not in sentencia
    assert "usted" in sql  # la cabecera explica como deshacerlo


def test_el_catalogo_de_demo_tiene_todos_los_indicadores_del_checkin() -> None:
    sql = SQL_DEMO.read_text(encoding="utf-8")
    en_catalogo = set(
        re.findall(r"INSERT INTO callbot\.callbot_indicator .*? VALUES \('(\w+)'", sql)
    )
    esperados = {p.value for p in Paso if p is not Paso.FIN} | {
        "soledad",
        "comida_cantidad",
    }

    assert esperados <= en_catalogo


def test_datos_de_demo_avisa_de_no_recargarlo_sobre_la_base_actual() -> None:
    cabecera = SQL_DEMO.read_text(encoding="utf-8").split("\n\n")[0]

    assert "NO recargar datos-demo.sql sobre la base actual" in cabecera
    assert "correccion-gabriela-1-1-0.sql" in cabecera
