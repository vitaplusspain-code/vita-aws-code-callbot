import json
import logging
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

import handlers.fin_llamada as modulo
from adapters.aurora_escalado import AuroraEscalado
from adapters.connect import ConnectAdapter
from core.errores import (
    ErrorBaseDatos,
    ErrorConfiguracion,
    ErrorConnect,
    EscaladoEnCurso,
    PropositoDesconocido,
)
from core.escalar import EscaladorDesactivado, IntentosAviso
from core.fin_llamada import CierreLlamada, Escalada, NivelEscalado, Resultado
from handlers.config import (
    VAR_CONNECT_INSTANCE_ARN,
    VAR_FIN_LLAMADA_ACTIVA,
    fin_llamada_activa,
)
from tests.dobles import CanalFalso
from tests.dobles_escalado import RepositorioEscaladoFalso

RAIZ = Path(__file__).resolve().parent.parent
CONTACTO = "11111111-2222-3333-4444-555555555555"
CALL_ID = "44444444-4444-4444-4444-444444444444"
TELEFONO_FAMILIAR = "+34600000001"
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


def test_escalado_en_curso_se_relanza_para_que_lambda_reintente(
    repo: RepoFalso, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    repo.error = EscaladoEnCurso(f"en curso {CALL_ID} {CONTACTO}")

    with pytest.raises(EscaladoEnCurso):
        _lanzar(_evento())

    registros = [r for r in caplog.records if r.message == "fin_llamada_en_curso"]
    assert len(registros) == 1
    assert registros[0].levelno == logging.WARNING
    assert registros[0].codigo == "escalado_en_curso"  # type: ignore[attr-defined]
    assert CONTACTO not in caplog.text
    assert CALL_ID not in caplog.text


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
        EscaladorDesactivado, "escalar", lambda _, e: recibidas.append(e)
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
            desde_fin_llamada=True,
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
        EscaladorDesactivado, "escalar", lambda _, e: recibidas.append(e)
    )
    modulo.limpiar_cache()

    assert _lanzar(_evento()) == {"estado": "reescalada"}
    assert recibidas[0].nivel is NivelEscalado.FAMILY_URGENT


# --- Escalado real (LLAMADAS_ACTIVAS=true) -------------------------------------

ENTORNO_LLAMADAS = {
    "LLAMADAS_ACTIVAS": "true",
    "LISTA_BLANCA": TELEFONO_FAMILIAR,
    "CONNECT_INSTANCE_ID": "12345678-1234-1234-1234-123456789012",
    "CONNECT_CONTACT_FLOW_ID": "flujo-aviso",
    "CONNECT_NUMERO_ORIGEN": "+34910000000",
}


@pytest.fixture
def escalado(
    repo: RepoFalso, monkeypatch: pytest.MonkeyPatch
) -> tuple[RepositorioEscaladoFalso, CanalFalso]:
    """Escalado encendido, con Aurora y Connect de mentira."""
    for nombre, valor in ENTORNO_LLAMADAS.items():
        monkeypatch.setenv(nombre, valor)
    repo.cierre = CierreLlamada(CALL_ID, "protocol_fall", True, None)
    aurora = RepositorioEscaladoFalso()
    canal = CanalFalso()
    monkeypatch.setattr(AuroraEscalado, "desde_entorno", classmethod(lambda *_: aurora))
    monkeypatch.setattr(ConnectAdapter, "desde_entorno", classmethod(lambda *_: canal))
    modulo.limpiar_cache()
    return aurora, canal


def test_sin_interruptor_de_llamadas_solo_deja_constancia(
    repo: RepoFalso,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    repo.cierre = CierreLlamada(CALL_ID, "protocol_fall", True, None)
    monkeypatch.delenv("LLAMADAS_ACTIVAS", raising=False)
    modulo.limpiar_cache()
    caplog.set_level(logging.INFO)

    assert _lanzar(_evento()) == {"estado": "cerrada"}

    assert "escalado_desactivado" in caplog.text
    assert CALL_ID not in caplog.text


@pytest.mark.parametrize("valor", ["", "false", "1", "yes", "TRUEE"])
def test_con_otro_valor_del_interruptor_tampoco_llama(
    repo: RepoFalso,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    valor: str,
) -> None:
    repo.cierre = CierreLlamada(CALL_ID, "protocol_fall", True, None)
    monkeypatch.setenv("LLAMADAS_ACTIVAS", valor)
    modulo.limpiar_cache()
    caplog.set_level(logging.INFO)

    _lanzar(_evento())

    assert "escalado_desactivado" in caplog.text


def test_con_el_interruptor_encendido_llama_al_familiar_una_vez(
    escalado: tuple[RepositorioEscaladoFalso, CanalFalso],
) -> None:
    aurora, canal = escalado

    assert _lanzar(_evento()) == {"estado": "cerrada"}

    assert len(canal.llamadas) == 1
    assert canal.llamadas[0][0] == TELEFONO_FAMILIAR
    assert "no ha contestado a nuestra llamada" in canal.llamadas[0][1].detalle
    assert aurora.reservas[0].parent_call_id == CALL_ID
    assert aurora.reclamadas == [(CALL_ID, "family_urgent")]


def test_un_evento_repetido_no_llama_dos_veces(
    escalado: tuple[RepositorioEscaladoFalso, CanalFalso],
    repo: RepoFalso,
) -> None:
    aurora, canal = escalado
    _lanzar(_evento())
    repo.cierre = None
    repo.pendiente = CierreLlamada(CALL_ID, "protocol_fall", True, None)

    assert _lanzar(_evento()) == {"estado": "reescalada"}

    assert len(canal.llamadas) == 1


def test_el_fallo_del_escalado_se_registra_y_se_relanza_para_reintentar(
    escalado: tuple[RepositorioEscaladoFalso, CanalFalso],
    caplog: pytest.LogCaptureFixture,
) -> None:
    aurora, canal = escalado
    canal.error = ErrorConnect("rechazada")
    caplog.set_level(logging.INFO)

    with pytest.raises(ErrorConnect):
        _lanzar(_evento())

    assert "escalado_fallido" in caplog.text
    assert aurora.liberadas == [CALL_ID]
    assert TELEFONO_FAMILIAR not in caplog.text
    assert CALL_ID not in caplog.text


def test_el_reintento_tras_el_fallo_vuelve_a_escalar(
    escalado: tuple[RepositorioEscaladoFalso, CanalFalso],
    repo: RepoFalso,
) -> None:
    aurora, canal = escalado
    canal.error = ErrorConnect("rechazada")
    with pytest.raises(ErrorConnect):
        _lanzar(_evento())
    canal.error = None
    repo.cierre = None
    repo.pendiente = CierreLlamada(CALL_ID, "protocol_fall", True, None)
    aurora.intentos = IntentosAviso(1, 1, 1)

    assert _lanzar(_evento()) == {"estado": "reescalada"}

    assert len(canal.llamadas) == 2
    assert aurora.reservas[-1].intento == 2


def test_un_checkin_sin_contestar_no_llama_a_nadie(
    escalado: tuple[RepositorioEscaladoFalso, CanalFalso],
    repo: RepoFalso,
    caplog: pytest.LogCaptureFixture,
) -> None:
    aurora, canal = escalado
    repo.cierre = CierreLlamada(CALL_ID, "checkin", True, None)
    caplog.set_level(logging.INFO)

    _lanzar(_evento())

    assert canal.llamadas == []
    assert aurora.orden == []
    registro = [r for r in caplog.records if r.message == "escalado_procesado"]
    assert registro[0].resultado == "no_aplica"  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    "faltante",
    ["CONNECT_INSTANCE_ID", "CONNECT_CONTACT_FLOW_ID", "CONNECT_NUMERO_ORIGEN"],
)
def test_encendido_sin_configuracion_de_connect_falla_cerrado(
    escalado: tuple[RepositorioEscaladoFalso, CanalFalso],
    monkeypatch: pytest.MonkeyPatch,
    faltante: str,
) -> None:
    monkeypatch.undo()
    for nombre, valor in {**ENTORNO, **ENTORNO_LLAMADAS}.items():
        monkeypatch.setenv(nombre, valor)
    monkeypatch.delenv(faltante)
    modulo.limpiar_cache()

    with pytest.raises(ErrorConfiguracion):
        _lanzar(_evento())


def test_encendido_sin_lista_blanca_falla_cerrado(
    escalado: tuple[RepositorioEscaladoFalso, CanalFalso],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("LISTA_BLANCA")
    modulo.limpiar_cache()

    with pytest.raises(ErrorConfiguracion):
        _lanzar(_evento())
