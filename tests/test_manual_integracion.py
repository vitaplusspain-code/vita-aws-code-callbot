"""El manual de integración dice lo que hace el código y no filtra secretos."""

import re
from pathlib import Path

import pytest

from core.pruebas import Carril
from handlers import pruebas

MANUAL = Path(__file__).resolve().parents[1] / "docs" / "manual-integracion.md"
_CODIGOS_DE_ERROR = sorted(pruebas._RESPUESTAS_ERROR)


@pytest.fixture(scope="module")
def texto() -> str:
    """Contenido del manual."""
    return MANUAL.read_text(encoding="utf-8")


@pytest.mark.parametrize("codigo", _CODIGOS_DE_ERROR)
def test_menciona_cada_codigo_de_error_de_pruebas(texto: str, codigo: str) -> None:
    assert f"`{codigo}`" in texto


@pytest.mark.parametrize("carril", list(Carril))
def test_menciona_cada_carril(texto: str, carril: Carril) -> None:
    assert f"`{carril.value}`" in texto


def test_menciona_los_estados_http_de_cada_error(texto: str) -> None:
    for estado, _ in pruebas._RESPUESTAS_ERROR.values():
        assert str(estado) in texto


def test_no_contiene_nada_con_forma_de_clave(texto: str) -> None:
    assert re.search(r"[A-Za-z0-9]{30,}", texto) is None


def test_no_contiene_arn(texto: str) -> None:
    assert "arn:" not in texto


def test_no_contiene_url_de_api_gateway(texto: str) -> None:
    assert "execute-api" not in texto


def test_no_contiene_telefonos(texto: str) -> None:
    assert (
        re.search(r"\+\d{6,}|\b\d{9,}\b|\b[6-9]\d{2}[ .-]?\d{3}[ .-]?\d{3}\b", texto)
        is None
    )
