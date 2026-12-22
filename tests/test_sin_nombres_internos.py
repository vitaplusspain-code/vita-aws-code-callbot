"""Los ficheros publicados nombran roles, no a personas del equipo."""

import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
CARPETAS = ("core", "adapters", "handlers", "connect", "prompts", "docs", "scripts")
EXTENSIONES = {".py", ".sql", ".md", ".yaml", ".json"}
INTERNOS = re.compile(r"\b(Jaime|Francisco)\b|\bClaude\b(?! Haiku)|no_subir")


def _ficheros() -> list[Path]:
    sueltos = [f for f in RAIZ.iterdir() if f.is_file()]
    en_carpetas = [f for c in CARPETAS for f in (RAIZ / c).rglob("*")]
    return [
        f
        for f in sueltos + en_carpetas
        if f.suffix in EXTENSIONES
        and ".local." not in f.name
        # La guía dice de quién es cada móvil de la demo: hace falta.
        and f.name != "guia-pruebas-terminal.md"
    ]


def test_no_quedan_nombres_del_equipo_ni_rutas_internas() -> None:
    ficheros = _ficheros()
    assert ficheros
    con_restos = [
        f"{f.relative_to(RAIZ)}:{n}"
        for f in ficheros
        for n, linea in enumerate(f.read_text(encoding="utf-8").splitlines(), 1)
        if INTERNOS.search(linea)
    ]
    assert con_restos == []
