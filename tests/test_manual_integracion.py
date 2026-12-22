"""El manual de integración dice lo que hace el código y no filtra secretos."""

import json
import re
from pathlib import Path

import pytest

from core.avisar import Resultado
from core.lanzador import ResultadoLlamada
from core.motivos import texto_saludo
from core.pruebas import Carril
from handlers import pruebas

MANUAL = Path(__file__).resolve().parents[1] / "docs" / "manual-integracion.md"
_CODIGOS_DE_ERROR = sorted(pruebas._RESPUESTAS_ERROR)
_FLUJOS = MANUAL.parents[1] / "connect"
# Desenlaces que `/pruebas` no puede devolver con un 202: los fallos del canal
# son un 500, y la gravedad y la noche no filtran en la caída ni el SOS.
_NO_LLEGAN_A_LA_WEB = {
    "fallo_canal",
    "fallo_canal_sin_registro",
    "no_grave",
    "inactividad_nocturna",
}
_RESULTADOS = sorted(
    {r.value for r in (*Resultado, *ResultadoLlamada)} - _NO_LLEGAN_A_LA_WEB
)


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


def test_no_contiene_url_real_de_api_gateway(texto: str) -> None:
    sin_marcador = texto.replace("<api-id>.execute-api.", "")

    assert "execute-api" not in sin_marcador


def test_no_contiene_telefonos(texto: str) -> None:
    assert (
        re.search(r"\+\d{6,}|\b\d{9,}\b|\b[6-9]\d{2}[ .-]?\d{3}[ .-]?\d{3}\b", texto)
        is None
    )


@pytest.mark.parametrize("resultado", _RESULTADOS)
def test_explica_cada_resultado_de_un_202(texto: str, resultado: str) -> None:
    assert f"`{resultado}`" in texto


def test_produccion_entra_por_sns(texto: str) -> None:
    assert "`vita-dev-alerts`" in texto
    assert "`vita-dev-callbot-avisar-sns`" in texto


@pytest.mark.parametrize(
    "flujo",
    ["flujo-checkin.json", "nova/flujo-checkin-nova.json"],
)
def test_cita_las_locuciones_fijas_del_flujo(texto: str, flujo: str) -> None:
    acciones = json.loads((_FLUJOS / flujo).read_text(encoding="utf-8"))["Actions"]
    saludo = next(
        a["Parameters"]["Text"]
        for a in acciones
        if a["Type"] == "ConnectParticipantWithLexBot"
    )

    assert saludo in texto


def test_cita_el_saludo_al_familiar(texto: str) -> None:
    assert texto_saludo("<familiar>") in texto


@pytest.mark.parametrize(
    "locucion", ["Estamos avisando a su familia.", "Por favor, cuelgue y llame"]
)
def test_cita_los_cierres_de_emergencia(texto: str, locucion: str) -> None:
    flujo = (_FLUJOS / "nova" / "flujo-checkin-nova.json").read_text(encoding="utf-8")
    frase = next(
        a["Parameters"]["Text"]
        for a in json.loads(flujo)["Actions"]
        if a["Parameters"].get("Text", "").startswith(locucion)
    )

    assert frase in texto


def test_el_ejemplo_de_servidor_es_python_valido(texto: str) -> None:
    ejemplo = texto.split("```python\n", 1)[1].split("```", 1)[0]

    compile(ejemplo, "ejemplo", "exec")
    assert 'os.environ["CALLBOT_API_KEY"]' in ejemplo
    assert "timeout=30" in ejemplo


def test_no_tiene_restos_internos(texto: str) -> None:
    assert re.search(r"Jaime|Francisco|no_subir|[Dd]ecisión \d", texto) is None
