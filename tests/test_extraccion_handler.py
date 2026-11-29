from collections.abc import Iterator
from datetime import date
from typing import Any

import pytest

import handlers.extraccion as modulo
from core.errores import (
    ErrorAlmacenamiento,
    ErrorExtractor,
    EventoInvalido,
    TranscripcionInvalida,
)
from core.evento_extraccion import SolicitudExtraccion
from core.extraer import EstadoExtraccion, ResumenExtraccion

ID = "9b1f6c1e-0a54-4d52-8f3a-2f6e7c1d4a10"
CLAVE = f"Analysis/Voice/2026/11/29/{ID}_analysis_2026-11-29T10:00:00Z.json"
EVENTO_S3 = {"Records": [{"s3": {"object": {"key": CLAVE}}}]}
EVENTO_LENS = {
    "detail-type": "Contact Lens Post Call Rules Matched",
    "time": "2026-11-29T10:05:00Z",
    "detail": {
        "contactArn": (
            "arn:aws:connect:eu-central-1:000000000000:instance/"
            f"12345678-1234-1234-1234-123456789012/contact/{ID}"
        )
    },
}


class ContextoFalso:
    function_name = "vita-dev-callbot-extraccion"
    memory_limit_in_mb = 256
    invoked_function_arn = "arn:aws:lambda:eu-west-1:000000000000:function:f"
    aws_request_id = "req-1"


class _ServicioFalso:
    def __init__(self, fallo: Exception | None = None) -> None:
        self.fallo = fallo
        self.llamadas: list[tuple[str, str]] = []

    def procesar(self, contacto_id: str, clave: str) -> ResumenExtraccion:
        self.llamadas.append((contacto_id, clave))
        if self.fallo:
            raise self.fallo
        return ResumenExtraccion(EstadoExtraccion.EXTRAIDA, 2, 1, ("chest_pain",))


class _LectorFalso:
    def __init__(self, fallo: Exception | None = None) -> None:
        self.fallo = fallo
        self.busquedas: list[tuple[str, date]] = []

    def localizar(self, contacto_id: str, dia: date) -> str:
        self.busquedas.append((contacto_id, dia))
        if self.fallo:
            raise self.fallo
        return CLAVE


@pytest.fixture
def servicio(monkeypatch: pytest.MonkeyPatch) -> Iterator[_ServicioFalso]:
    falso = _ServicioFalso()
    monkeypatch.setattr(
        modulo, "_dependencias", lambda: modulo._Dependencias(falso, _LectorFalso())
    )
    yield falso


def _con(monkeypatch: pytest.MonkeyPatch, servicio: Any, lector: Any) -> None:
    monkeypatch.setattr(
        modulo, "_dependencias", lambda: modulo._Dependencias(servicio, lector)
    )


def test_evento_de_s3_procesa_la_clave(servicio: _ServicioFalso) -> None:
    respuesta = modulo.handler(EVENTO_S3, ContextoFalso())

    assert respuesta == {"estado": "procesado", "resultados": ["extraida"]}
    assert servicio.llamadas == [(ID, CLAVE)]


def test_evento_de_contact_lens_busca_el_objeto(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    servicio, lector = _ServicioFalso(), _LectorFalso()
    _con(monkeypatch, servicio, lector)

    respuesta = modulo.handler(EVENTO_LENS, ContextoFalso())

    assert respuesta["resultados"] == ["extraida"]
    assert lector.busquedas == [(ID, date(2026, 11, 29))]
    assert servicio.llamadas == [(ID, CLAVE)]


def test_si_aun_no_hay_objeto_se_relanza_para_reintentar(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _con(monkeypatch, _ServicioFalso(), _LectorFalso(ErrorAlmacenamiento("aún no")))

    with pytest.raises(ErrorAlmacenamiento):
        modulo.handler(EVENTO_LENS, ContextoFalso())


def test_evento_invalido_se_descarta_sin_crear_dependencias(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _no_debe_llamarse() -> None:
        raise AssertionError("no se crean dependencias")

    monkeypatch.setattr(modulo, "_dependencias", _no_debe_llamarse)

    assert modulo.handler({"x": 1}, ContextoFalso()) == {
        "estado": "evento_invalido",
        "resultados": [],
    }


def test_objeto_ignorado_no_procesa_nada(servicio: _ServicioFalso) -> None:
    censurada = CLAVE.replace("Voice/", "Voice/Redacted/").replace(
        "_analysis_", "_analysis_redacted_"
    )

    respuesta = modulo.handler(
        {"Records": [{"s3": {"object": {"key": censurada}}}]}, ContextoFalso()
    )

    assert respuesta == {"estado": "procesado", "resultados": []}
    assert servicio.llamadas == []


def test_la_censurada_se_elige_por_entorno(
    monkeypatch: pytest.MonkeyPatch, servicio: _ServicioFalso
) -> None:
    monkeypatch.setenv("TRANSCRIPCION_CENSURADA", "true")
    censurada = CLAVE.replace("Voice/", "Voice/Redacted/").replace(
        "_analysis_", "_analysis_redacted_"
    )

    modulo.handler(
        {"Records": [{"s3": {"object": {"key": censurada}}}]}, ContextoFalso()
    )

    assert servicio.llamadas == [(ID, censurada)]


def test_solicitud_sin_clave_ni_dia_es_un_error_de_programa(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _con(monkeypatch, _ServicioFalso(), _LectorFalso())

    with pytest.raises(EventoInvalido):
        modulo._clave(SolicitudExtraccion(ID), _LectorFalso())  # type: ignore[arg-type]


def test_transcripcion_ilegible_se_descarta(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _con(monkeypatch, _ServicioFalso(TranscripcionInvalida("x")), _LectorFalso())

    respuesta = modulo.handler(EVENTO_S3, ContextoFalso())

    assert respuesta["resultados"] == ["transcripcion_invalida"]


@pytest.mark.parametrize("fallo", [ErrorExtractor("x"), RuntimeError("x")])
def test_otros_fallos_se_relanzan(
    monkeypatch: pytest.MonkeyPatch, fallo: Exception
) -> None:
    _con(monkeypatch, _ServicioFalso(fallo), _LectorFalso())

    with pytest.raises(type(fallo)):
        modulo.handler(EVENTO_S3, ContextoFalso())


def test_las_dependencias_reales_se_crean_del_entorno_y_se_cachean(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for variable, valor in {
        "DB_CLUSTER_ARN": "arn:cluster",
        "DB_SECRET_ARN": "arn:secreto",
        "DB_NAME": "vitaplus",
        "TRANSCRIPCIONES_BUCKET": "bucket",
        "BEDROCK_MODEL_ID": "eu.anthropic.modelo",
    }.items():
        monkeypatch.setenv(variable, valor)
    modulo.limpiar_cache()
    try:
        primera = modulo._dependencias()

        assert modulo._dependencias() is primera
        assert primera.lector.bucket == "bucket"
    finally:
        modulo.limpiar_cache()
