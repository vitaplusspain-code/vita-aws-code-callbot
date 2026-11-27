import json
import logging
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

import handlers.fin_llamada as modulo
from core.errores import ErrorBaseDatos, ErrorConfiguracion, PropositoDesconocido
from core.fin_llamada import CierreLlamada, Escalada, NivelEscalado, Resultado
from handlers.config import (
    VAR_CONNECT_INSTANCE_ARN,
    VAR_FIN_LLAMADA_ACTIVA,
    fin_llamada_activa,
)

RAIZ = Path(__file__).resolve().parent.parent
CONTACTO = "11111111-2222-3333-4444-555555555555"
CALL_ID = "44444444-4444-4444-4444-444444444444"
ARN = (
    "arn:aws:connect:eu-central-1:000000000000:instance/"
    "12345678-1234-1234-1234-123456789012"
)
ENTORNO = {
    VAR_CONNECT_INSTANCE_ARN: ARN,
    VAR_FIN_LLAMADA_ACTIVA: "true",
    "DB_CLUSTER_ARN": "arn:cluster",
    "DB_SECRET_ARN": "arn:secreto",
    "DB_NAME": "vitaplus",
}


class ContextoFalso:
    function_name = "vita-dev-callbot-fin-llamada"
    memory_limit_in_mb = 256
    invoked_function_arn = "arn:aws:lambda:eu-central-1:000000000000:function:f"
    aws_request_id = "req-1"


class RepoFalso:
    def __init__(self) -> None:
        self.cierre: CierreLlamada | None = CierreLlamada(CALL_ID, "checkin", True)
        self.error: Exception | None = None
        self.pendiente: CierreLlamada | None = None
        self.llamadas: list[tuple[str, Resultado, str | None]] = []

    def pendiente_escalado(self, contacto_id: str) -> CierreLlamada | None:
        return self.pendiente

    def cerrar(
        self, contacto_id: str, resultado: Resultado, fin: str | None
    ) -> CierreLlamada | None:
        if self.error:
            raise self.error
        self.llamadas.append((contacto_id, resultado, fin))
        return self.cierre


@pytest.fixture
def repo(monkeypatch: pytest.MonkeyPatch) -> Iterator[RepoFalso]:
    falso = RepoFalso()
    for nombre, valor in ENTORNO.items():
        monkeypatch.setenv(nombre, valor)
    monkeypatch.setattr(
        modulo.AuroraFinLlamada, "desde_entorno", classmethod(lambda *_: falso)
    )
    modulo.limpiar_cache()
    yield falso
    modulo.limpiar_cache()


def _evento(**detalle: Any) -> dict[str, Any]:
    base = {
        "eventType": "DISCONNECTED",
        "contactId": CONTACTO,
        "channel": "VOICE",
        "instanceArn": ARN,
        "initiationMethod": "API",
        "disconnectTimestamp": "2026-11-27T10:01:00.000Z",
        **detalle,
    }
    return {"source": "aws.connect", "detail": base}


def _lanzar(evento: Any) -> dict[str, Any]:
    return modulo.handler(evento, ContextoFalso())


def test_activa_solo_con_true_exacto() -> None:
    assert fin_llamada_activa({VAR_FIN_LLAMADA_ACTIVA: " TRUE "}) is True
    for valor in ("", "false", "1", "yes"):
        assert fin_llamada_activa({VAR_FIN_LLAMADA_ACTIVA: valor}) is False
    assert fin_llamada_activa({}) is False


def test_cierra_la_llamada_sin_contestar(repo: RepoFalso) -> None:
    respuesta = _lanzar(_evento())

    assert respuesta == {"estado": "cerrada"}
    assert repo.llamadas == [
        (CONTACTO, Resultado.NO_ANSWER, "2026-11-27T10:01:00.000Z")
    ]


def test_llamada_ya_cerrada_responde_sin_cambios(repo: RepoFalso) -> None:
    repo.cierre = None

    assert _lanzar(_evento()) == {"estado": "sin_cambios"}


def test_evento_ajeno_se_ignora(repo: RepoFalso) -> None:
    assert _lanzar(_evento(eventType="COMPLETED")) == {"estado": "ignorado"}
    assert repo.llamadas == []


def test_apagado_no_toca_la_base(
    repo: RepoFalso, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(VAR_FIN_LLAMADA_ACTIVA, "false")

    assert _lanzar(_evento()) == {"estado": "desactivado"}
    assert repo.llamadas == []


def test_sin_variable_de_interruptor_falla_cerrado(
    repo: RepoFalso, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(VAR_FIN_LLAMADA_ACTIVA)

    assert _lanzar(_evento()) == {"estado": "desactivado"}


def test_evento_invalido_se_registra_y_no_se_reintenta(
    repo: RepoFalso, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)

    respuesta = _lanzar(_evento(contactId="secreto"))

    assert respuesta == {"estado": "evento_invalido"}
    assert "secreto" not in caplog.text


def test_fallo_de_base_de_datos_se_relanza_para_que_reintente(
    repo: RepoFalso,
) -> None:
    repo.error = ErrorBaseDatos("x")

    with pytest.raises(ErrorBaseDatos):
        _lanzar(_evento())


def test_error_inesperado_se_relanza_sin_datos_en_el_log(
    repo: RepoFalso, caplog: pytest.LogCaptureFixture
) -> None:
    repo.error = RuntimeError(f"boom {CONTACTO}")

    with pytest.raises(RuntimeError):
        _lanzar(_evento())

    assert CONTACTO not in caplog.text


def test_falta_de_configuracion_se_relanza(
    repo: RepoFalso, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _falla(*_: object) -> None:
        raise ErrorConfiguracion("Falta la variable DB_NAME.")

    monkeypatch.setattr(modulo.AuroraFinLlamada, "desde_entorno", classmethod(_falla))
    modulo.limpiar_cache()

    with pytest.raises(ErrorConfiguracion):
        _lanzar(_evento())


def test_los_logs_no_llevan_contacto_ni_llamada(
    repo: RepoFalso, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)

    _lanzar(_evento())

    assert CONTACTO not in caplog.text
    assert CALL_ID not in caplog.text


def test_el_escalador_recibe_la_llamada_sin_respuesta(
    repo: RepoFalso, monkeypatch: pytest.MonkeyPatch
) -> None:
    recibidas: list[Escalada] = []
    monkeypatch.setattr(
        modulo.EscaladorRegistro, "escalar", lambda _, e: recibidas.append(e)
    )
    modulo.limpiar_cache()

    _lanzar(_evento())

    assert recibidas == [
        Escalada(
            CALL_ID,
            "checkin",
            Resultado.NO_ANSWER,
            True,
            NivelEscalado.FAMILY,
            "no_response",
        )
    ]


@pytest.mark.parametrize(
    "nombre", ["fin-llamada-api.json", "fin-llamada-sin-conexion.json"]
)
def test_los_eventos_de_ejemplo_se_procesan(repo: RepoFalso, nombre: str) -> None:
    evento = json.loads((RAIZ / "events" / nombre).read_text(encoding="utf-8"))

    assert _lanzar(evento)["estado"] == "cerrada"


def test_el_ejemplo_sin_conexion_es_no_contesta_y_el_otro_contestada(
    repo: RepoFalso,
) -> None:
    for nombre in ("fin-llamada-sin-conexion.json", "fin-llamada-api.json"):
        evento = json.loads((RAIZ / "events" / nombre).read_text(encoding="utf-8"))
        _lanzar(evento)

    assert [r for _, r, _ in repo.llamadas] == [Resultado.NO_ANSWER, Resultado.ANSWERED]


def test_evento_de_otra_instancia_se_ignora(repo: RepoFalso) -> None:
    otro = ARN.replace("12345678", "00000000")

    assert _lanzar(_evento(instanceArn=otro)) == {"estado": "ignorado"}
    assert repo.llamadas == []


def test_sin_arn_de_instancia_configurado_falla_cerrado(
    repo: RepoFalso, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(VAR_CONNECT_INSTANCE_ARN)

    with pytest.raises(ErrorConfiguracion):
        _lanzar(_evento())
    assert repo.llamadas == []


def test_proposito_desconocido_responde_ignorado_sin_relanzar(
    repo: RepoFalso,
) -> None:
    repo.error = PropositoDesconocido("x")

    assert _lanzar(_evento()) == {"estado": "ignorado"}


def test_evento_repetido_reescala_si_queda_pendiente(
    repo: RepoFalso, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo.cierre = None
    repo.pendiente = CierreLlamada(CALL_ID, "protocol_fall", False, None)
    recibidas: list[Escalada] = []
    monkeypatch.setattr(
        modulo.EscaladorRegistro, "escalar", lambda _, e: recibidas.append(e)
    )
    modulo.limpiar_cache()

    assert _lanzar(_evento()) == {"estado": "reescalada"}
    assert recibidas[0].nivel is NivelEscalado.FAMILY_URGENT
