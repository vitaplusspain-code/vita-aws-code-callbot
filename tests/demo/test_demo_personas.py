import re
from pathlib import Path
from uuid import UUID

import pytest
from personas import PERSONAS, persona_por_etiqueta

SQL_DEMO = Path(__file__).resolve().parents[2] / "demo" / "datos-demo.sql"


def test_las_etiquetas_son_las_tres_del_desplegable() -> None:
    assert [p.etiqueta for p in PERSONAS] == ["Francisco", "Tomás", "Jaime"]


def test_los_uuid_son_validos_y_no_se_repiten() -> None:
    ids = [p.mayor_id for p in PERSONAS]

    assert len(set(ids)) == 3
    assert all(str(UUID(i)) == i for i in ids)


def test_los_uuid_coinciden_con_los_datos_de_demo() -> None:
    sql = SQL_DEMO.read_text(encoding="utf-8")

    for persona in PERSONAS:
        assert persona.mayor_id in sql


def test_los_datos_de_demo_solo_tienen_huecos_de_los_tres_moviles() -> None:
    sql = SQL_DEMO.read_text(encoding="utf-8")
    sin_comentarios = "\n".join(
        linea for linea in sql.splitlines() if not linea.startswith("--")
    )

    huecos = set(re.findall(r"<[A-Z_]+>", sin_comentarios))

    assert huecos == {"<MOVIL_FRANCISCO>", "<MOVIL_TOMAS>", "<MOVIL_JAIME>"}
    assert "+34" not in sin_comentarios


def test_persona_por_etiqueta_devuelve_la_persona() -> None:
    assert persona_por_etiqueta("Jaime").nombre_mayor == "Remedios"


def test_persona_por_etiqueta_desconocida_falla() -> None:
    with pytest.raises(KeyError):
        persona_por_etiqueta("Nadie")
