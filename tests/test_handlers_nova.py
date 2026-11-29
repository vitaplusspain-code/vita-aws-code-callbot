from collections.abc import Iterator
from typing import Any

import pytest

import handlers.datos_sesion_nova as sesion_mod
import handlers.herramientas_nova as tools_mod
from core.errores import ErrorConfiguracion, ErrorConnect
from core.escalar import ResultadoEscalado
from handlers.datos_sesion_nova import contacto_de_evento, instancia_de_arn
from handlers.herramientas_nova import Solicitud, solicitud_de_evento
from tests.dobles_nova import (
    CALL_ID,
    CONTACTO,
    AvisadorFalso,
    RepositorioNovaFalso,
    SesionFalsa,
)

INSTANCIA = "12345678-1234-1234-1234-123456789012"
ARN = f"arn:aws:connect:eu-central-1:000000000000:instance/{INSTANCIA}"
AJENO = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"


class Contexto:
    function_name = "f"
    memory_limit_in_mb = 128
    invoked_function_arn = "arn:aws:lambda:eu-central-1:000000000000:function:f"
    aws_request_id = "req-1"


def _flujo(accion: str | None = None, contacto: str = CONTACTO, arn: str = ARN) -> Any:
    detalle: dict[str, Any] = {
        "ContactData": {"ContactId": contacto, "InstanceARN": arn},
        "Parameters": {} if accion is None else {"accion": accion},
    }
    return {"Details": detalle, "Name": "ContactFlowEvent"}


@pytest.fixture(autouse=True)
def _entorno(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("CONNECT_INSTANCE_ID", INSTANCIA)
    monkeypatch.setenv("LLAMADAS_ACTIVAS", "true")
    sesion_mod.limpiar_cache()
    tools_mod.limpiar_cache()
    yield
    sesion_mod.limpiar_cache()
    tools_mod.limpiar_cache()


@pytest.fixture
def sesion(monkeypatch: pytest.MonkeyPatch) -> tuple[RepositorioNovaFalso, SesionFalsa]:
    repo, falsa = RepositorioNovaFalso(), SesionFalsa()
    monkeypatch.setattr(
        sesion_mod.AuroraNova, "desde_entorno", classmethod(lambda *_: repo)
    )
    monkeypatch.setattr(
        sesion_mod.SesionConnect, "desde_entorno", classmethod(lambda *_: falsa)
    )
    return repo, falsa


@pytest.fixture
def herramientas(
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[RepositorioNovaFalso, AvisadorFalso]:
    repo, avisador = RepositorioNovaFalso(), AvisadorFalso()
    monkeypatch.setattr(
        tools_mod.AuroraNova, "desde_entorno", classmethod(lambda *_: repo)
    )
    monkeypatch.setattr(tools_mod, "construir_servicio_escalado", lambda _: avisador)
    return repo, avisador


def test_instancia_de_arn() -> None:
    assert instancia_de_arn(ARN) == INSTANCIA
    assert instancia_de_arn(ARN + "/contact/x") == INSTANCIA
    for malo in (None, 3, "", "arn:sin-instancia", "x/instance/y", "arn:a:instance/"):
        assert instancia_de_arn(malo) is None


def test_contacto_de_evento() -> None:
    assert contacto_de_evento(_flujo()) == (INSTANCIA, CONTACTO)
    for malo in (None, {}, {"Details": 1}, {"Details": {"ContactData": []}}):
        assert contacto_de_evento(malo) == (None, None)
    assert contacto_de_evento({"Details": {"ContactData": {"ContactId": 5}}}) == (
        None,
        None,
    )


def test_datos_sesion_ok(sesion: tuple[RepositorioNovaFalso, SesionFalsa]) -> None:
    repo, falsa = sesion

    assert sesion_mod.handler(_flujo(), Contexto()) == {"resultado": "ok"}
    assert falsa.escritas[0][1]["contacto"] == CONTACTO
    assert repo.marcadas == [(CALL_ID, CONTACTO)]


def test_datos_sesion_contacto_ajeno_o_cerrada(
    sesion: tuple[RepositorioNovaFalso, SesionFalsa],
) -> None:
    repo, falsa = sesion

    assert sesion_mod.handler(_flujo(contacto=AJENO), Contexto()) == {
        "resultado": "sin_llamada"
    }
    repo.llamada = None
    assert sesion_mod.handler(_flujo(), Contexto()) == {"resultado": "sin_llamada"}
    assert falsa.escritas == []


def test_datos_sesion_instancia_ajena(
    sesion: tuple[RepositorioNovaFalso, SesionFalsa],
) -> None:
    otra = ARN.replace(INSTANCIA, "99999999-9999-9999-9999-999999999999")

    assert sesion_mod.handler(_flujo(arn=otra), Contexto()) == {
        "resultado": "sin_llamada"
    }
    assert sesion[0].orden == []


@pytest.mark.parametrize("evento", [None, {}, "texto", {"Details": {}}])
def test_datos_sesion_evento_raro(
    sesion: tuple[RepositorioNovaFalso, SesionFalsa], evento: Any
) -> None:
    assert sesion_mod.handler(evento, Contexto()) == {"resultado": "sin_llamada"}


def test_datos_sesion_fallo_de_qconnect_no_lanza(
    sesion: tuple[RepositorioNovaFalso, SesionFalsa],
) -> None:
    sesion[1].error = ErrorConnect("fallo")

    assert sesion_mod.handler(_flujo(), Contexto()) == {"resultado": "error"}


def test_datos_sesion_sin_configuracion_no_lanza(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def romper(*_: Any) -> None:
        raise ErrorConfiguracion("falta DB_CLUSTER_ARN")

    monkeypatch.setattr(sesion_mod.AuroraNova, "desde_entorno", classmethod(romper))

    assert sesion_mod.handler(_flujo(), Contexto()) == {"resultado": "error"}


def test_solicitud_del_flujo() -> None:
    assert solicitud_de_evento(_flujo("emergencia")) == Solicitud(
        True, CONTACTO, "riesgo", INSTANCIA
    )


@pytest.mark.parametrize(
    "evento",
    [
        None,
        3,
        {},
        _flujo(),
        _flujo("otra"),
        {"Details": {"Parameters": []}},
        {"motivo": "ayuda"},
        {"arguments": {"motivo": "ayuda"}},
    ],
)
def test_solicitud_no_reconocida(evento: Any) -> None:
    assert solicitud_de_evento(evento) is None


@pytest.mark.parametrize(
    "evento",
    [
        {"motivo": "ayuda", "llamada": CONTACTO},
        {"arguments": {"motivo": "ayuda", "llamada": CONTACTO}},
        {"input": {"motivo": "ayuda", "llamada": CONTACTO}},
        {"params": {"motivo": "ayuda", "llamada": CONTACTO}},
    ],
)
def test_solicitud_mcp_en_las_formas_aceptadas(evento: Any) -> None:
    assert solicitud_de_evento(evento) == Solicitud(False, CONTACTO, "ayuda")


def test_emergencia_del_flujo_escala_con_riesgo(
    herramientas: tuple[RepositorioNovaFalso, AvisadorFalso],
) -> None:
    _, avisador = herramientas

    respuesta = tools_mod.handler(_flujo("emergencia"), Contexto())

    assert respuesta == {"resultado": "avisado"}
    assert avisador.peticiones == [(CALL_ID, "riesgo")]


def test_emergencia_de_contacto_ajeno_no_escala(
    herramientas: tuple[RepositorioNovaFalso, AvisadorFalso],
) -> None:
    respuesta = tools_mod.handler(_flujo("emergencia", contacto=AJENO), Contexto())

    assert respuesta == {"resultado": "no_aplica"}
    assert herramientas[1].peticiones == []


def test_emergencia_de_instancia_ajena_no_escala(
    herramientas: tuple[RepositorioNovaFalso, AvisadorFalso],
) -> None:
    otra = ARN.replace(INSTANCIA, "99999999-9999-9999-9999-999999999999")

    respuesta = tools_mod.handler(_flujo("emergencia", arn=otra), Contexto())

    assert respuesta == {"resultado": "no_aplica"}
    assert herramientas[1].peticiones == []


def test_flujo_con_accion_desconocida_devuelve_dict(
    herramientas: tuple[RepositorioNovaFalso, AvisadorFalso],
) -> None:
    assert tools_mod.handler(_flujo("otra"), Contexto()) == {"resultado": "no_aplica"}


def test_mcp_avisado_devuelve_texto(
    herramientas: tuple[RepositorioNovaFalso, AvisadorFalso],
) -> None:
    respuesta = tools_mod.handler({"motivo": "caida", "llamada": CONTACTO}, Contexto())

    assert respuesta == "avisado"
    assert herramientas[1].peticiones == [(CALL_ID, "caida")]


def test_mcp_motivo_invalido_es_no_aplica(
    herramientas: tuple[RepositorioNovaFalso, AvisadorFalso],
) -> None:
    herramientas[1].resultado = ResultadoEscalado.MOTIVO_NO_VALIDO

    respuesta = tools_mod.handler({"motivo": "x", "llamada": CONTACTO}, Contexto())

    assert respuesta == "no_aplica"


@pytest.mark.parametrize("llamada", ["no-uuid", "", None, 5, AJENO])
def test_mcp_llamada_invalida_o_ajena_es_no_aplica(
    herramientas: tuple[RepositorioNovaFalso, AvisadorFalso], llamada: Any
) -> None:
    respuesta = tools_mod.handler({"motivo": "ayuda", "llamada": llamada}, Contexto())

    assert respuesta == "no_aplica"
    assert herramientas[1].peticiones == []


def test_mcp_llamada_cerrada_es_no_aplica(
    herramientas: tuple[RepositorioNovaFalso, AvisadorFalso],
) -> None:
    herramientas[0].llamada = None

    assert (
        tools_mod.handler({"motivo": "ayuda", "llamada": CONTACTO}, Contexto())
        == "no_aplica"
    )


def test_evento_mcp_no_reconocido_devuelve_texto(
    herramientas: tuple[RepositorioNovaFalso, AvisadorFalso],
) -> None:
    assert tools_mod.handler({"otra": 1}, Contexto()) == "no_aplica"
    assert tools_mod.handler(None, Contexto()) == "no_aplica"


def test_fallo_del_escalado_es_error_sin_lanzar(
    herramientas: tuple[RepositorioNovaFalso, AvisadorFalso],
) -> None:
    herramientas[1].error = ErrorConnect("fallo")

    assert tools_mod.handler(_flujo("emergencia"), Contexto()) == {"resultado": "error"}
    assert tools_mod.handler({"motivo": "ayuda", "llamada": CONTACTO}, Contexto()) == (
        "error"
    )


@pytest.mark.parametrize("valor", [None, "", "false", "1"])
def test_sin_llamadas_activas_no_escala(
    herramientas: tuple[RepositorioNovaFalso, AvisadorFalso],
    monkeypatch: pytest.MonkeyPatch,
    valor: str | None,
) -> None:
    if valor is None:
        monkeypatch.delenv("LLAMADAS_ACTIVAS")
    else:
        monkeypatch.setenv("LLAMADAS_ACTIVAS", valor)

    assert tools_mod.handler(_flujo("emergencia"), Contexto()) == {
        "resultado": "no_aplica"
    }
    assert herramientas[1].peticiones == []


def test_sin_configuracion_devuelve_error_sin_lanzar(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def romper(*_: Any) -> None:
        raise ErrorConfiguracion("falta algo")

    monkeypatch.setattr(tools_mod.AuroraNova, "desde_entorno", classmethod(romper))

    assert tools_mod.handler({"motivo": "ayuda", "llamada": CONTACTO}, Contexto()) == (
        "error"
    )
