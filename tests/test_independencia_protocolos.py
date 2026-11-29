"""Los protocolos y el handler no dependen de los módulos exclusivos de P7.

Cuando se borre la conversación diaria (guion `checkin-v2`), nada de esto
debe enterarse.
"""

import ast
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
MODULOS_P7 = frozenset(
    f"core.{nombre}"
    for nombre in (
        "checkin",
        "checkin_guion",
        "checkin_acuses",
        "comida",
        "motivo",
        "actividad",
        "incidente",
        "soledad",
    )
)
FICHEROS = sorted((RAIZ / "core" / "protocolos").glob("*.py")) + [
    RAIZ / "core" / "conversar_protocolo.py",
    RAIZ / "core" / "puertos_checkin.py",
    RAIZ / "handlers" / "conversacion.py",
]


def _importados(fichero: Path) -> set[str]:
    """Módulos importados (y `modulo.nombre` de los `from`) por un fichero."""
    arbol = ast.parse(fichero.read_text(encoding="utf-8"))
    nombres: set[str] = set()
    for nodo in ast.walk(arbol):
        if isinstance(nodo, ast.Import):
            nombres.update(alias.name for alias in nodo.names)
        elif isinstance(nodo, ast.ImportFrom) and nodo.module and not nodo.level:
            nombres.add(nodo.module)
            nombres.update(f"{nodo.module}.{alias.name}" for alias in nodo.names)
    return nombres


def test_hay_ficheros_que_vigilar() -> None:
    assert len(FICHEROS) > 5
    assert all(fichero.is_file() for fichero in FICHEROS)


@pytest.mark.parametrize("fichero", FICHEROS, ids=lambda f: f.name)
def test_no_importa_modulos_exclusivos_de_p7(fichero: Path) -> None:
    assert _importados(fichero) & MODULOS_P7 == set()


def test_el_detector_ve_las_importaciones_prohibidas(tmp_path: Path) -> None:
    falso = tmp_path / "falso.py"
    falso.write_text("from core.checkin import Turno\nimport core.comida\n")
    assert _importados(falso) & MODULOS_P7 == {"core.checkin", "core.comida"}
