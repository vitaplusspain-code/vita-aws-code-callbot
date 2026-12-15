from collections.abc import Iterator
from typing import Any

import pytest

import handlers.datos_sesion_nova as sesion_mod
import handlers.herramientas_nova as tools_mod
from adapters.cola_escalado import CONFIG_DESPERTAR
from core.errores import ErrorConfiguracion, ErrorConnect
from handlers.herramientas_nova import Solicitud, solicitud_de_evento
from tests.dobles_nova import (
    CALL_ID,
    CONTACTO,
    ColaFalsa,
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
    restante_ms = 8000

    def get_remaining_time_in_millis(self) -> int:
        return self.restante_ms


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
def sesion(
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[RepositorioNovaFalso, SesionFalsa, ColaFalsa]:
    repo, falsa, cola = RepositorioNovaFalso(), SesionFalsa(), ColaFalsa()
    monkeypatch.setattr(
        sesion_mod.AuroraNova, "desde_entorno", classmethod(lambda *_: repo)
    )
    monkeypatch.setattr(
        sesion_mod.SesionConnect, "desde_entorno", classmethod(lambda *_: falsa)
    )
    monkeypatch.setattr(
        sesion_mod.ColaEscaladoLambda, "desde_entorno", classmethod(lambda *_: cola)
    )
    return repo, falsa, cola


@pytest.fixture
def herramientas(monkeypatch: pytest.MonkeyPatch) -> ColaFalsa:
    cola = ColaFalsa()
    monkeypatch.setattr(
        tools_mod.ColaEscaladoLambda, "desde_entorno", classmethod(lambda *_: cola)
    )
    return cola


def test_datos_sesion_ok(
    sesion: tuple[RepositorioNovaFalso, SesionFalsa, ColaFalsa],
) -> None:
    repo, falsa, cola = sesion

    assert sesion_mod.handler(_flujo(), Contexto()) == {"resultado": "ok"}
    assert falsa.escritas[0][1]["contacto"] == CONTACTO
    assert repo.marcadas == [(CALL_ID, CONTACTO)]
    assert cola.despertadas == [CONTACTO]


def test_datos_sesion_contacto_ajeno_o_cerrada(
    sesion: tuple[RepositorioNovaFalso, SesionFalsa, ColaFalsa],
) -> None:
    repo, falsa, cola = sesion

    assert sesion_mod.handler(_flujo(contacto=AJENO), Contexto()) == {
        "resultado": "sin_llamada"
    }
    repo.llamada = None
    assert sesion_mod.handler(_flujo(), Contexto()) == {"resultado": "sin_llamada"}
    assert falsa.escritas == []


def test_datos_sesion_instancia_ajena(
    sesion: tuple[RepositorioNovaFalso, SesionFalsa, ColaFalsa],
) -> None:
    otra = ARN.replace(INSTANCIA, "99999999-9999-9999-9999-999999999999")

    assert sesion_mod.handler(_flujo(arn=otra), Contexto()) == {
        "resultado": "sin_llamada"
    }
    assert sesion[0].orden == []


@pytest.mark.parametrize("evento", [None, {}, "texto", {"Details": {}}])
def test_datos_sesion_evento_raro(
    sesion: tuple[RepositorioNovaFalso, SesionFalsa, ColaFalsa], evento: Any
) -> None:
    assert sesion_mod.handler(evento, Contexto()) == {"resultado": "sin_llamada"}


def test_datos_sesion_fallo_de_qconnect_no_lanza(
    sesion: tuple[RepositorioNovaFalso, SesionFalsa, ColaFalsa],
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
    solicitud = solicitud_de_evento(evento)

    assert solicitud.reconocida is False
    assert solicitud.desde_flujo is (isinstance(evento, dict) and "Details" in evento)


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


def test_el_modulo_de_herramientas_no_toca_aurora() -> None:
    assert not hasattr(tools_mod, "AuroraNova")
    assert not hasattr(tools_mod, "construir_servicio_escalado")


def test_emergencia_del_flujo_encola_con_riesgo_y_responde_en_curso(
    herramientas: ColaFalsa,
) -> None:
    respuesta = tools_mod.handler(_flujo("emergencia"), Contexto())

    assert respuesta == {"resultado": "en_curso"}
    assert herramientas.encoladas == [(CONTACTO, "riesgo", None, "flujo")]


def test_emergencia_del_flujo_pasa_la_pista_del_call_id(
    herramientas: ColaFalsa,
) -> None:
    evento = _flujo("emergencia")
    evento["Details"]["ContactData"]["Attributes"] = {"call_id": CALL_ID}

    tools_mod.handler(evento, Contexto())

    assert herramientas.encoladas == [(CONTACTO, "riesgo", CALL_ID, "flujo")]


@pytest.mark.parametrize("atributos", [None, "x", {}, {"call_id": 3}, {"call_id": "x"}])
def test_una_pista_rara_se_ignora(herramientas: ColaFalsa, atributos: Any) -> None:
    evento = _flujo("emergencia")
    evento["Details"]["ContactData"]["Attributes"] = atributos

    assert tools_mod.handler(evento, Contexto()) == {"resultado": "en_curso"}
    assert herramientas.encoladas[0][2] is None


def test_emergencia_de_instancia_ajena_no_encola(herramientas: ColaFalsa) -> None:
    otra = ARN.replace(INSTANCIA, "99999999-9999-9999-9999-999999999999")

    respuesta = tools_mod.handler(_flujo("emergencia", arn=otra), Contexto())

    assert respuesta == {"resultado": "no_aplica"}
    assert herramientas.encoladas == []


def test_emergencia_con_contacto_invalido_no_encola(herramientas: ColaFalsa) -> None:
    respuesta = tools_mod.handler(_flujo("emergencia", contacto="x"), Contexto())

    assert respuesta == {"resultado": "no_aplica"}
    assert herramientas.encoladas == []


def test_flujo_con_accion_desconocida_devuelve_dict(herramientas: ColaFalsa) -> None:
    assert tools_mod.handler(_flujo("otra"), Contexto()) == {"resultado": "no_aplica"}
    assert herramientas.encoladas == []


def test_mcp_encola_con_origen_mcp_y_devuelve_texto(herramientas: ColaFalsa) -> None:
    respuesta = tools_mod.handler({"motivo": "caida", "llamada": CONTACTO}, Contexto())

    assert respuesta == "en_curso"
    assert herramientas.encoladas == [(CONTACTO, "caida", None, "mcp")]


def test_mcp_motivo_invalido_es_no_aplica(herramientas: ColaFalsa) -> None:
    respuesta = tools_mod.handler({"motivo": "x", "llamada": CONTACTO}, Contexto())

    assert respuesta == "no_aplica"
    assert herramientas.encoladas == []


@pytest.mark.parametrize("llamada", ["no-uuid", "", None, 5])
def test_mcp_llamada_invalida_es_no_aplica(
    herramientas: ColaFalsa, llamada: Any
) -> None:
    respuesta = tools_mod.handler({"motivo": "ayuda", "llamada": llamada}, Contexto())

    assert respuesta == "no_aplica"
    assert herramientas.encoladas == []


def test_evento_mcp_no_reconocido_devuelve_texto(herramientas: ColaFalsa) -> None:
    assert tools_mod.handler({"otra": 1}, Contexto()) == "no_aplica"
    assert tools_mod.handler(None, Contexto()) == "no_aplica"


def test_fallo_del_encolado_es_error_sin_lanzar(herramientas: ColaFalsa) -> None:
    herramientas.error_encolar = ErrorConnect("fallo")

    assert tools_mod.handler(_flujo("emergencia"), Contexto()) == {"resultado": "error"}
    assert tools_mod.handler({"motivo": "ayuda", "llamada": CONTACTO}, Contexto()) == (
        "error"
    )


@pytest.mark.parametrize("valor", [None, "", "false", "1"])
def test_sin_llamadas_activas_no_encola(
    herramientas: ColaFalsa, monkeypatch: pytest.MonkeyPatch, valor: str | None
) -> None:
    if valor is None:
        monkeypatch.delenv("LLAMADAS_ACTIVAS")
    else:
        monkeypatch.setenv("LLAMADAS_ACTIVAS", valor)

    assert tools_mod.handler(_flujo("emergencia"), Contexto()) == {
        "resultado": "no_aplica"
    }
    assert herramientas.encoladas == []


def test_sin_configuracion_devuelve_error_sin_lanzar(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def romper(*_: Any) -> None:
        raise ErrorConfiguracion("falta ESCALADO_FUNCION_ARN")

    monkeypatch.setattr(
        tools_mod.ColaEscaladoLambda, "desde_entorno", classmethod(romper)
    )

    assert tools_mod.handler({"motivo": "ayuda", "llamada": CONTACTO}, Contexto()) == (
        "error"
    )
    assert tools_mod.handler(_flujo("emergencia"), Contexto()) == {"resultado": "error"}


def _sin_arn() -> Any:
    evento = _flujo("emergencia")
    del evento["Details"]["ContactData"]["InstanceARN"]
    return evento


@pytest.mark.parametrize(
    "evento",
    [_sin_arn(), _flujo("emergencia", arn="arn:aws:connect:malformado")],
    ids=["arn_ausente", "arn_malformado"],
)
def test_emergencia_sin_instancia_valida_no_escala(
    herramientas: ColaFalsa, evento: Any
) -> None:
    assert tools_mod.handler(evento, Contexto()) == {"resultado": "no_aplica"}
    assert herramientas.encoladas == []


def test_emergencia_con_variable_de_instancia_vacia_es_error(
    herramientas: ColaFalsa,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CONNECT_INSTANCE_ID", " ")

    assert tools_mod.handler(_flujo("emergencia"), Contexto()) == {"resultado": "error"}
    assert herramientas.encoladas == []


def test_mcp_sin_arn_sigue_permitido_aunque_no_haya_variable(
    herramientas: ColaFalsa,
) -> None:
    assert (
        tools_mod.handler({"motivo": "ayuda", "llamada": CONTACTO}, Contexto())
        == "en_curso"
    )


def test_evento_de_flujo_ilegible_responde_con_dict(
    herramientas: ColaFalsa,
) -> None:
    assert tools_mod.handler({"Details": "raro"}, Contexto()) == {
        "resultado": "no_aplica"
    }


@pytest.mark.parametrize(
    "evento",
    [_sin_arn(), _flujo(arn="arn:aws:connect:malformado")],
    ids=["arn_ausente", "arn_malformado"],
)
def test_datos_sesion_sin_instancia_valida_es_sin_llamada(
    sesion: tuple[RepositorioNovaFalso, SesionFalsa, ColaFalsa], evento: Any
) -> None:
    assert sesion_mod.handler(evento, Contexto()) == {"resultado": "sin_llamada"}
    assert (
        sesion[0].orden == []
        and sesion[1].escritas == []
        and sesion[2].despertadas == []
    )


def test_datos_sesion_con_variable_de_instancia_vacia_es_error(
    sesion: tuple[RepositorioNovaFalso, SesionFalsa, ColaFalsa],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CONNECT_INSTANCE_ID", "")

    assert sesion_mod.handler(_flujo(), Contexto()) == {"resultado": "error"}
    assert sesion[0].orden == []


def test_datos_sesion_respeta_el_tiempo_que_queda(
    sesion: tuple[RepositorioNovaFalso, SesionFalsa, ColaFalsa],
) -> None:
    contexto = Contexto()
    contexto.restante_ms = 1000

    assert sesion_mod.handler(_flujo(), contexto) == {"resultado": "error"}
    assert sesion[0].orden == [] and sesion[1].escritas == []
    assert sesion[2].despertadas == [] and sesion[2].despertadas == []


def test_datos_sesion_sin_metodo_de_tiempo_no_limita(
    sesion: tuple[RepositorioNovaFalso, SesionFalsa, ColaFalsa],
) -> None:
    class SinTiempo(Contexto):
        get_remaining_time_in_millis = None  # type: ignore[assignment]

    assert sesion_mod.handler(_flujo(), SinTiempo()) == {"resultado": "ok"}


def test_datos_sesion_sin_arn_de_escalado_sigue_funcionando(
    sesion: tuple[RepositorioNovaFalso, SesionFalsa, ColaFalsa],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def romper(*_: Any) -> None:
        raise ErrorConfiguracion("falta ESCALADO_FUNCION_ARN")

    monkeypatch.setattr(
        sesion_mod.ColaEscaladoLambda, "desde_entorno", classmethod(romper)
    )

    assert sesion_mod.handler(_flujo(), Contexto()) == {"resultado": "ok"}


def test_datos_sesion_usa_la_config_corta_para_despertar(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recibidas: list[Any] = []

    def crear(cls: Any, entorno: Any, config: Any = None) -> ColaFalsa:
        recibidas.append(config)
        return ColaFalsa()

    monkeypatch.setattr(
        sesion_mod.AuroraNova,
        "desde_entorno",
        classmethod(lambda *_: RepositorioNovaFalso()),
    )
    monkeypatch.setattr(
        sesion_mod.SesionConnect, "desde_entorno", classmethod(lambda *_: SesionFalsa())
    )
    monkeypatch.setattr(
        sesion_mod.ColaEscaladoLambda, "desde_entorno", classmethod(crear)
    )

    sesion_mod.handler(_flujo(), Contexto())

    assert recibidas == [CONFIG_DESPERTAR]


def test_precalentar_crea_los_servicios_fuera_de_la_ruta_critica(
    sesion: tuple[RepositorioNovaFalso, SesionFalsa, ColaFalsa],
    herramientas: ColaFalsa,
) -> None:
    sesion_mod.precalentar()
    tools_mod.precalentar()

    assert sesion_mod._servicio.cache_info().currsize == 1
    assert tools_mod._servicio.cache_info().currsize == 1


def test_precalentar_sin_configuracion_no_lanza_ni_cachea(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def romper(*_: Any) -> None:
        raise ErrorConfiguracion("falta algo")

    monkeypatch.setattr(sesion_mod.AuroraNova, "desde_entorno", classmethod(romper))
    monkeypatch.setattr(
        tools_mod.ColaEscaladoLambda, "desde_entorno", classmethod(romper)
    )

    sesion_mod.precalentar()
    tools_mod.precalentar()

    assert sesion_mod._servicio.cache_info().currsize == 0
    assert tools_mod._servicio.cache_info().currsize == 0
