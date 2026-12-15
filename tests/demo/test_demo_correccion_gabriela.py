"""El SQL de corrección 1.1.0 (Gabriela y móvil de Antonio) es seguro y reaplicable."""

import re
from pathlib import Path

SQL = Path(__file__).resolve().parents[2] / "demo" / "correccion-gabriela-1-1-0.sql"
MAYOR_ANTONIO = "d3e00000-0000-4000-8000-000000000012"
MAYOR_GABRIELA = "d3e00000-0000-4000-8000-000000000014"
CUENTA_GABRIELA = "d3e00000-0000-4000-8000-000000000024"
IDS_MAYORES = [f"d3e00000-0000-4000-8000-0000000000{n}" for n in (11, 12, 13, 14)]


def _sentencias() -> list[str]:
    texto = SQL.read_text(encoding="utf-8")
    codigo = "\n".join(
        linea for linea in texto.splitlines() if not linea.startswith("--")
    )
    return [s.strip() for s in codigo.split(";") if s.strip()]


def test_solo_hay_update_e_insert() -> None:
    sentencias = _sentencias()

    assert sentencias
    for s in sentencias:
        assert s.startswith(("UPDATE ", "INSERT INTO ")), s


def test_no_hay_delete_ni_ddl() -> None:
    texto = SQL.read_text(encoding="utf-8").upper()

    for prohibido in ("DELETE", "DROP", "TRUNCATE", "ALTER", "CREATE"):
        assert prohibido not in texto


def test_cada_update_esta_acotado_por_una_clave() -> None:
    updates = [s for s in _sentencias() if s.startswith("UPDATE")]

    assert len(updates) >= 4
    for s in updates:
        assert " WHERE " in s and "person_id = CAST('d3e00000-" in s, s


def test_los_huecos_son_exactamente_los_dos_moviles() -> None:
    texto = SQL.read_text(encoding="utf-8")
    codigo = "\n".join(
        linea for linea in texto.splitlines() if not linea.startswith("--")
    )

    assert set(re.findall(r"<[A-Z_]+>", codigo)) == {
        "<MOVIL_TOMAS>",
        "<MOVIL_GABRIELA>",
    }
    assert "+34" not in codigo and not re.search(r"\+\d{6,}", texto)


def test_corrige_el_movil_del_perfil_de_antonio() -> None:
    updates = [s for s in _sentencias() if s.startswith("UPDATE")]
    perfil = [s for s in updates if "callbot_profile" in s and "mobile_e164" in s]

    assert len(perfil) == 1
    assert "'<MOVIL_TOMAS>'" in perfil[0]
    assert f"person_id = CAST('{MAYOR_ANTONIO}' AS uuid)" in perfil[0]


def test_los_update_van_antes_de_todos_los_insert() -> None:
    tipos = [s.split()[0] for s in _sentencias()]
    ultimo_update = max(i for i, t in enumerate(tipos) if t == "UPDATE")
    primer_insert = min(i for i, t in enumerate(tipos) if t == "INSERT")

    assert ultimo_update < primer_insert


def test_los_antiguos_de_prioridad_1_pasan_a_2_y_solo_ellos() -> None:
    prioridades = [
        s for s in _sentencias() if s.startswith("UPDATE") and "priority" in s
    ]

    assert len(prioridades) == 3
    for s in prioridades:
        assert "SET priority = 2" in s
        assert "callbot_alert_contact" in s
        assert "account_id = CAST('d3e00000-" in s
        assert CUENTA_GABRIELA not in s


def test_los_insert_son_reaplicables() -> None:
    for s in (s for s in _sentencias() if s.startswith("INSERT")):
        assert "ON CONFLICT DO NOTHING" in s or "WHERE NOT EXISTS" in s, s


def test_gabriela_queda_en_prioridad_1_de_las_cuatro_personas() -> None:
    contactos = [
        s
        for s in _sentencias()
        if s.startswith("INSERT INTO callbot.callbot_alert_contact")
    ]
    texto = " ".join(contactos)

    assert len(contactos) == 4
    for persona in IDS_MAYORES:
        assert (
            f"CAST('{persona}' AS uuid), CAST('{CUENTA_GABRIELA}' AS uuid), 1" in texto
        )
    assert texto.count("'<MOVIL_GABRIELA>'") == 4


def test_crea_a_dolores_con_perfil_de_usted_y_consentimientos() -> None:
    texto = " ".join(_sentencias())

    assert "INSERT INTO callbot.callbot_person" in texto
    assert f"CAST('{MAYOR_GABRIELA}' AS uuid), 'Dolores'" in texto
    assert "'<MOVIL_GABRIELA>', NULL, NULL, 'usted'" in texto
    consentimiento = [s for s in _sentencias() if "callbot_consent" in s]
    assert len(consentimiento) == 1
    assert MAYOR_GABRIELA in consentimiento[0]
    for ambito in ("calls", "transcript", "share_with_family", "alert_calls"):
        assert f"'{ambito}'" in consentimiento[0]


def test_la_persona_14_no_se_mezcla_con_las_de_la_demo_actual() -> None:
    inserts_person = [
        s for s in _sentencias() if s.startswith("INSERT INTO callbot.callbot_person")
    ]

    assert len(inserts_person) == 1
    assert MAYOR_GABRIELA in inserts_person[0]


def test_sin_cast_de_dos_puntos_dobles() -> None:
    texto = SQL.read_text(encoding="utf-8")

    assert "::" not in texto
    assert "CAST(" in texto
