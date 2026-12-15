"""La guía de pruebas por terminal debe coincidir con el código y no filtrar nada."""

import re
from pathlib import Path

import pytest

from core.pruebas import Carril
from demo.personas import PERSONAS
from handlers.pruebas import _RESPUESTAS_ERROR

RUTA_GUIA = Path(__file__).resolve().parent.parent / "docs" / "guia-pruebas-terminal.md"
UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
CAMPOS_DEL_CUERPO = {"persona_id", "carril"}


@pytest.fixture(scope="module")
def guia() -> str:
    return RUTA_GUIA.read_text(encoding="utf-8")


def test_los_persona_id_son_los_de_la_demo(guia: str) -> None:
    en_la_guia = set(re.findall(UUID, guia))
    assert en_la_guia == {persona.mayor_id for persona in PERSONAS}


@pytest.mark.parametrize("persona", PERSONAS, ids=lambda p: p.etiqueta)
def test_cada_persona_aparece_con_su_mayor(guia: str, persona) -> None:
    linea = next(x for x in guia.splitlines() if persona.mayor_id in x)
    assert persona.nombre_mayor in linea
    assert persona.nombre_familiar in linea


def test_los_carriles_son_los_del_codigo(guia: str) -> None:
    ejemplos = set(re.findall(r"\$carril\s*=\s*'([^']+)'", guia))
    assert ejemplos == {carril.value for carril in Carril}
    for carril in Carril:
        assert f"`{carril.value}`" in guia


def test_los_codigos_de_error_son_los_del_handler(guia: str) -> None:
    mencionados = set(re.findall(r"`([a-z]+(?:_[a-z]+)+)`", guia))
    mencionados -= CAMPOS_DEL_CUERPO
    assert mencionados <= set(_RESPUESTAS_ERROR)
    for codigo, (estado, _) in _RESPUESTAS_ERROR.items():
        if estado != 500:
            assert codigo in mencionados


def test_distingue_los_dos_403(guia: str) -> None:
    assert "Forbidden" in guia
    assert "telefono_no_permitido" in guia


def test_explica_el_cupo_diario(guia: str) -> None:
    assert "429" in guia
    assert "20" in guia


def test_no_hay_nada_con_forma_de_clave(guia: str) -> None:
    sin_uuid = re.sub(UUID, "", guia)
    assert re.search(r"[A-Za-z0-9]{30,}", sin_uuid) is None


def test_no_hay_url_real_ni_telefonos(guia: str) -> None:
    assert "execute-api" not in guia
    assert "<URL_PRUEBAS>" in guia
    assert re.search(r"\+?\d[\d ]{8,}\d", re.sub(UUID, "", guia)) is None


@pytest.mark.parametrize("prohibido", ["aws configure", "sso", "aws cli"])
def test_no_pide_nada_de_aws(guia: str, prohibido: str) -> None:
    assert prohibido not in guia.lower()


def test_pide_la_clave_sin_dejarla_en_pantalla(guia: str) -> None:
    assert re.search(r"Read-Host .*-AsSecureString", guia)
    assert "Marshal" in guia
    assert "application/json; charset=utf-8" in guia
