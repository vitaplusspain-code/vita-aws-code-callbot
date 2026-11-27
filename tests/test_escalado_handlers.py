"""Construcción compartida del escalador y su uso en la conversación."""

import logging

import pytest

import handlers.conversacion as conversacion
from adapters.aurora_escalado import AuroraEscalado
from adapters.connect import ConnectAdapter
from core.checkin_guion import Trato
from core.conversar import ServicioConversacion
from core.errores import ErrorConfiguracion
from core.escalar import EscaladorDesactivado, ServicioEscalado
from core.interprete import InterpreteReglas
from core.protocolos.catalogo import PROTOCOLOS
from core.protocolos.motor import EstadoProtocolo
from core.puertos_checkin import DatosConversacion
from handlers.escalado import EscaladorRoto, construir_escalador
from tests.dobles import CanalFalso
from tests.dobles_checkin import ContextoFijo
from tests.dobles_escalado import RepositorioEscaladoFalso
from tests.dobles_protocolo import RegistroConBitacora

ENTORNO = {
    "LLAMADAS_ACTIVAS": "true",
    "LISTA_BLANCA": "+34600000001",
    "CONNECT_INSTANCE_ID": "12345678-1234-1234-1234-123456789012",
    "CONNECT_CONTACT_FLOW_ID": "flujo-aviso",
    "CONNECT_NUMERO_ORIGEN": "+34910000000",
}
P2 = PROTOCOLOS["protocol_fall"]


@pytest.fixture
def reales(
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[RepositorioEscaladoFalso, CanalFalso]:
    aurora = RepositorioEscaladoFalso()
    canal = CanalFalso()
    monkeypatch.setattr(AuroraEscalado, "desde_entorno", classmethod(lambda *_: aurora))
    monkeypatch.setattr(ConnectAdapter, "desde_entorno", classmethod(lambda *_: canal))
    return aurora, canal


@pytest.mark.parametrize("valor", [None, "", "false", "1", "TRUEE"])
def test_sin_interruptor_el_escalador_esta_desactivado(valor: str | None) -> None:
    entorno = {} if valor is None else {"LLAMADAS_ACTIVAS": valor}

    assert isinstance(construir_escalador(entorno), EscaladorDesactivado)


def test_con_interruptor_construye_el_servicio_real(reales) -> None:
    aurora, canal = reales

    escalador = construir_escalador(ENTORNO)

    assert isinstance(escalador, ServicioEscalado)
    assert escalador.repositorio is aurora
    assert escalador.canal is canal
    assert escalador.lista_blanca.permite("+34600000001")


def test_sin_entorno_explicito_lee_os_environ(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("LLAMADAS_ACTIVAS", raising=False)

    assert isinstance(construir_escalador(), EscaladorDesactivado)


@pytest.mark.parametrize(
    "falta", ["LISTA_BLANCA", "CONNECT_INSTANCE_ID", "CONNECT_CONTACT_FLOW_ID"]
)
def test_con_interruptor_y_sin_variable_falla_cerrado(
    falta: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    aurora = RepositorioEscaladoFalso()
    monkeypatch.setattr(AuroraEscalado, "desde_entorno", classmethod(lambda *_: aurora))
    entorno = {k: v for k, v in ENTORNO.items() if k != falta}

    with pytest.raises(ErrorConfiguracion):
        construir_escalador(entorno)


# --- Conversación -------------------------------------------------------------


@pytest.fixture(autouse=True)
def _limpio(monkeypatch: pytest.MonkeyPatch):
    for nombre in ENTORNO:
        monkeypatch.delenv(nombre, raising=False)
    conversacion.limpiar_cache()
    yield
    conversacion.limpiar_cache()


def test_la_conversacion_sin_interruptor_usa_el_desactivado() -> None:
    assert isinstance(conversacion._escalador(), EscaladorDesactivado)


def test_la_conversacion_con_interruptor_usa_el_servicio_real(
    monkeypatch: pytest.MonkeyPatch, reales
) -> None:
    for nombre, valor in ENTORNO.items():
        monkeypatch.setenv(nombre, valor)

    assert isinstance(conversacion._escalador(), ServicioEscalado)


def test_la_conversacion_con_configuracion_rota_no_lanza_y_lo_registra(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv("LLAMADAS_ACTIVAS", "true")  # falta todo lo demás
    caplog.set_level(logging.INFO)

    escalador = conversacion._escalador()

    assert isinstance(escalador, EscaladorRoto)
    assert "escalado_fallido" in caplog.text
    assert "LISTA_BLANCA" not in caplog.text


def test_un_turno_final_con_escalador_roto_responde_y_registra_el_fallo(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    nucleo = logging.getLogger("core")
    monkeypatch.setattr(nucleo, "handlers", [])
    monkeypatch.setattr(nucleo, "propagate", True)
    caplog.set_level(logging.INFO)
    servicio = ServicioConversacion(
        ContextoFijo(DatosConversacion("Marisol", Trato.TU, "protocol_fall")),
        RegistroConBitacora(),
        InterpreteReglas(),
        escalador=EscaladorRoto(ErrorConfiguracion("Falta la variable X.")),
    )
    estado = EstadoProtocolo(P2.version, "p2_levantarse").a_atributos()

    turno = servicio.responder("c", "k", estado, "no puedo levantarme")

    assert turno.terminado
    assert turno.texto_a_decir
    registros = [r for r in caplog.records if r.getMessage() == "escalado_fallido"]
    assert [r.tipo for r in registros] == ["ErrorConfiguracion"]
    assert "Falta la variable" not in caplog.text
