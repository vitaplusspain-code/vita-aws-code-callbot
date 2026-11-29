"""La versión de pyproject.toml debe ser válida según PEP 440."""

import re
import tomllib
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
SUBCONJUNTO = re.compile(r"^\d+\.\d+\.\d+(\.dev\d+)?$")


def _version() -> str:
    with (RAIZ / "pyproject.toml").open("rb") as f:
        return tomllib.load(f)["project"]["version"]


def test_version_usa_el_subconjunto_x_y_z_o_dev() -> None:
    assert SUBCONJUNTO.match(_version())


def test_version_es_valida_segun_pep_440() -> None:
    version = pytest.importorskip("packaging.version")
    assert str(version.Version(_version())) == _version()


def test_version_de_la_fase_1() -> None:
    assert _version() == "1.0.0.dev0"
