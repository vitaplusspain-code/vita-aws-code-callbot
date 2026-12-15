import logging
from collections.abc import Iterator
from typing import Any

import pytest

import handlers.escalado_nova as modulo
from core.errores import (
    ErrorBaseDatos,
    ErrorConfiguracion,
    ErrorConnect,
    EscaladoEnCurso,
)
from core.escalar import ResultadoEscalado
from tests.dobles_nova import (
    CALL_ID,
    CONTACTO,
    AvisadorFalso,
    LlamadasRecientesFalsas,
    RepositorioNovaFalso,
    SesionFalsa,
)


class Contexto:
    function_name = "f"
    memory_limit_in_mb = 128
    invoked_function_arn = "arn:aws:lambda:eu-central-1:000000000000:function:f"
    aws_request_id = "req-1"


def _escalar(**cambios: Any) -> dict[str, Any]:
    carga = {
        "accion": "escalar",
        "contacto": CONTACTO,
        "motivo": "riesgo",
        "origen": "flujo",
    }
    return {**carga, **cambios}


@pytest.fixture(autouse=True)
def _entorno(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("LLAMADAS_ACTIVAS", "true")
    modulo.limpiar_cache()
    yield
    modulo.limpiar_cache()


@pytest.fixture
def escalado(monkeypatch: pytest.MonkeyPatch) -> tuple[Any, AvisadorFalso]:
    llamadas, avisador = LlamadasRecientesFalsas(), AvisadorFalso()
    monkeypatch.setattr(
        modulo.AuroraNova, "desde_entorno_largo", classmethod(lambda *_: llamadas)
    )
    monkeypatch.setattr(modulo, "construir_servicio_escalado", lambda _: avisador)
    return llamadas, avisador


@pytest.fixture
def despertar(
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[RepositorioNovaFalso, SesionFalsa]:
    repo, sesion = RepositorioNovaFalso(), SesionFalsa()
    monkeypatch.setattr(
        modulo.AuroraNova, "desde_entorno_largo", classmethod(lambda *_: repo)
    )
    monkeypatch.setattr(
        modulo.SesionConnect, "desde_entorno", classmethod(lambda *_: sesion)
    )
    return repo, sesion


def test_escalar_resuelve_la_llamada_y_escala(
    escalado: tuple[Any, AvisadorFalso],
) -> None:
    respuesta = modulo.handler(_escalar(), Contexto())

    assert respuesta == {"resultado": "llamada"}
    assert escalado[1].peticiones == [(CALL_ID, "riesgo", False)]


def test_una_carga_antigua_con_call_id_se_acepta_y_se_ignora(
    escalado: tuple[Any, AvisadorFalso],
) -> None:
    otra = "99999999-9999-4999-8999-999999999999"

    modulo.handler(_escalar(call_id=otra), Contexto())

    assert escalado[1].peticiones[0][0] == CALL_ID


@pytest.mark.parametrize(
    "carga",
    [
        None,
        "texto",
        [],
        {},
        {"accion": "otra"},
        _escalar(contacto="no-uuid"),
        _escalar(contacto=None),
        _escalar(motivo="inventado"),
        _escalar(motivo=3),
        _escalar(origen="otro"),
        _escalar(motivo=["riesgo"]),
        _escalar(motivo={}),
        _escalar(origen=["flujo"]),
        _escalar(origen=None),
        _escalar(contacto=["x"]),
        {"accion": "despertar"},
    ],
)
def test_carga_invalida_no_hace_nada_y_no_lanza(
    escalado: tuple[Any, AvisadorFalso], carga: Any
) -> None:
    assert modulo.handler(carga, Contexto()) == {"resultado": "carga_invalida"}
    assert escalado[1].peticiones == []


@pytest.mark.parametrize("valor", [None, "", "false", "1"])
def test_sin_llamadas_activas_no_escala(
    escalado: tuple[Any, AvisadorFalso],
    monkeypatch: pytest.MonkeyPatch,
    valor: str | None,
) -> None:
    if valor is None:
        monkeypatch.delenv("LLAMADAS_ACTIVAS")
    else:
        monkeypatch.setenv("LLAMADAS_ACTIVAS", valor)

    assert modulo.handler(_escalar(), Contexto()) == {"resultado": "no_aplica"}
    assert escalado[1].peticiones == []


@pytest.mark.parametrize(
    "error",
    [ErrorBaseDatos("x"), EscaladoEnCurso("x"), ErrorConnect("x")],
)
def test_los_fallos_reintentables_se_relanzan(
    escalado: tuple[Any, AvisadorFalso], error: Exception
) -> None:
    escalado[1].error = error

    with pytest.raises(type(error)):
        modulo.handler(_escalar(), Contexto())


def test_un_fallo_de_la_base_al_leer_se_relanza(
    escalado: tuple[Any, AvisadorFalso],
) -> None:
    escalado[0].error = ErrorBaseDatos("x")

    with pytest.raises(ErrorBaseDatos):
        modulo.handler(_escalar(), Contexto())


def test_la_falta_de_configuracion_se_relanza_para_que_acabe_en_la_dlq(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def romper(*_: Any) -> None:
        raise ErrorConfiguracion("falta DB_CLUSTER_ARN")

    monkeypatch.setattr(modulo.AuroraNova, "desde_entorno_largo", classmethod(romper))

    with pytest.raises(ErrorConfiguracion):
        modulo.handler(_escalar(), Contexto())


@pytest.mark.parametrize(
    "resultado",
    [
        ResultadoEscalado.SIN_CONSENTIMIENTO,
        ResultadoEscalado.FUERA_LISTA_BLANCA,
        ResultadoEscalado.NO_APLICA,
        ResultadoEscalado.YA_ESCALADA,
    ],
)
def test_los_resultados_sin_aviso_no_se_reintentan(
    escalado: tuple[Any, AvisadorFalso], resultado: ResultadoEscalado
) -> None:
    escalado[1].resultados = [resultado]

    assert modulo.handler(_escalar(), Contexto()) == {"resultado": resultado.value}


def test_los_logs_no_llevan_datos_personales(
    escalado: tuple[Any, AvisadorFalso], caplog: Any
) -> None:
    escalado[1].error = ErrorConnect(f"Carmen {CONTACTO}")

    with caplog.at_level(logging.DEBUG), pytest.raises(ErrorConnect):
        modulo.handler(_escalar(), Contexto())

    assert CONTACTO not in caplog.text and CALL_ID not in caplog.text
    assert "Carmen" not in caplog.text


def test_despertar_marca_contestada_y_reescribe_la_sesion(
    despertar: tuple[RepositorioNovaFalso, SesionFalsa],
) -> None:
    respuesta = modulo.handler(
        {"accion": "despertar", "contacto": CONTACTO}, Contexto()
    )

    assert respuesta == {"resultado": "ok"}
    assert despertar[0].marcadas == [(CALL_ID, CONTACTO)]
    assert despertar[1].escritas[0][1]["nombre"] == "Carmen"


def test_despertar_sin_llamada_no_escribe(
    despertar: tuple[RepositorioNovaFalso, SesionFalsa],
) -> None:
    despertar[0].llamada = None

    respuesta = modulo.handler(
        {"accion": "despertar", "contacto": CONTACTO}, Contexto()
    )

    assert respuesta == {"resultado": "sin_llamada"}
    assert despertar[1].escritas == []


def test_despertar_nunca_lanza(
    despertar: tuple[RepositorioNovaFalso, SesionFalsa],
) -> None:
    despertar[1].error = ErrorConnect("fallo")

    respuesta = modulo.handler(
        {"accion": "despertar", "contacto": CONTACTO}, Contexto()
    )

    assert respuesta == {"resultado": "error"}


def test_despertar_sin_configuracion_no_lanza(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def romper(*_: Any) -> None:
        raise ErrorConfiguracion("falta algo")

    monkeypatch.setattr(modulo.AuroraNova, "desde_entorno_largo", classmethod(romper))

    assert modulo.handler(
        {"accion": "despertar", "contacto": CONTACTO}, Contexto()
    ) == {"resultado": "error"}


def test_sin_llamada_reciente_se_relanza_para_reintentar(
    escalado: tuple[Any, AvisadorFalso],
) -> None:
    escalado[0].lecturas = [None]

    with pytest.raises(EscaladoEnCurso):
        modulo.handler(_escalar(), Contexto())


@pytest.mark.parametrize("valor", [None, "", "false"])
def test_despertar_respeta_llamadas_activas(
    despertar: tuple[RepositorioNovaFalso, SesionFalsa],
    monkeypatch: pytest.MonkeyPatch,
    valor: str | None,
) -> None:
    if valor is None:
        monkeypatch.delenv("LLAMADAS_ACTIVAS")
    else:
        monkeypatch.setenv("LLAMADAS_ACTIVAS", valor)

    respuesta = modulo.handler(
        {"accion": "despertar", "contacto": CONTACTO}, Contexto()
    )

    assert respuesta == {"resultado": "no_aplica"}
    assert despertar[0].orden == [] and despertar[1].escritas == []
