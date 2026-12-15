"""`POST /pruebas`: handler con dobles (sin AWS ni red)."""

import base64
import io
import json
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import pytest

import handlers.pruebas as modulo
from adapters.connect import ConnectAdapter
from core.avisar import Desenlace, Resultado
from core.destinatario import Destinatario
from core.errores import DatosInvalidos, ErrorBaseDatos, ErrorConnect
from core.pruebas import PersonaPrueba
from tests.dobles_lanzador import CanalCheckinFalso
from tests.dobles_pruebas import AvisadorFalso, RepositorioPruebasFalso

PERSONA = "d3e00000-0000-4000-8000-000000000014"
MOVIL = "+447700900001"
MOVIL_FAMILIAR = "+447700900002"
ALERT_ID = "0b6f1c1e-4a52-4d0e-9d6a-1f2b3c4d5e6f"
FLUJO_NOVA = "aaaa1111-bbbb-2222-cccc-333344445555"
ENTORNO = {
    "LLAMADAS_ACTIVAS": "true",
    "PRUEBAS_ACTIVAS": "true",
    "LISTA_BLANCA": f"{MOVIL},{MOVIL_FAMILIAR}",
    "PROTOCOLOS_ACTIVOS": "P2",
    "CONNECT_FLUJO_CONVERSACION_ID": "bbbb1111-2222-3333-4444-555566667777",
    "CONNECT_FLUJO_CHECKIN_NOVA_ID": FLUJO_NOVA,
    "DB_CLUSTER_ARN": "arn:aws:rds:eu-west-1:000000000000:cluster:falso",
    "DB_SECRET_ARN": "arn:aws:secretsmanager:eu-west-1:000000000000:secret:falso",
    "DB_NAME": "falsa",
}
FAMILIAR = Destinatario(
    contacto_id="22222222-2222-4222-8222-222222222222",
    nombre="Gabriela",
    telefono=MOVIL_FAMILIAR,
)


@dataclass
class ContextoFalso:
    function_name: str = "vita-dev-callbot-pruebas"
    memory_limit_in_mb: int = 128
    invoked_function_arn: str = "arn:aws:lambda:eu-west-1:000000000000:function:f"
    aws_request_id: str = "req-1"


@dataclass
class Entorno:
    repo: RepositorioPruebasFalso
    canal: CanalCheckinFalso
    avisador: AvisadorFalso
    entornos_connect: list[dict[str, str]]


@pytest.fixture
def mundo(monkeypatch: pytest.MonkeyPatch) -> Iterator[Entorno]:
    for nombre, valor in ENTORNO.items():
        monkeypatch.setenv(nombre, valor)
    repo = RepositorioPruebasFalso(
        personas={PERSONA: PersonaPrueba(PERSONA, MOVIL)},
        contactos={PERSONA: FAMILIAR},
        id_alerta=ALERT_ID,
    )
    canal = CanalCheckinFalso()
    avisador = AvisadorFalso(Desenlace(Resultado.PROTOCOLO_LLAMADA, contact_id="c"))
    entornos: list[dict[str, str]] = []

    def _connect(_c: Any, entorno: Any, lista_blanca: Any = None) -> CanalCheckinFalso:
        entornos.append(dict(entorno))
        return canal

    monkeypatch.setattr(
        modulo.AuroraPruebas, "desde_entorno", classmethod(lambda _c, _e: repo)
    )
    monkeypatch.setattr(ConnectAdapter, "desde_entorno", classmethod(_connect))
    monkeypatch.setattr(modulo, "avisar_alerta", avisador)
    modulo.limpiar_cache()
    yield Entorno(repo, canal, avisador, entornos)
    modulo.limpiar_cache()


@pytest.fixture
def salida_logs() -> Iterator[io.StringIO]:
    manejador = modulo.logger.registered_handler
    buffer = io.StringIO()
    anterior = manejador.setStream(buffer)
    yield buffer
    manejador.setStream(anterior)


def _evento(cuerpo: Any = None, **extra: Any) -> dict[str, Any]:
    datos = {"persona_id": PERSONA, "carril": "compania"} if cuerpo is None else cuerpo
    texto = datos if isinstance(datos, str) else json.dumps(datos)
    return {"httpMethod": "POST", "path": "/pruebas", "body": texto, **extra}


def _lanzar(evento: Any) -> dict[str, Any]:
    return modulo.handler(evento, ContextoFalso())


def _json(respuesta: dict[str, Any]) -> dict[str, Any]:
    return json.loads(respuesta["body"])


def _carril(carril: str) -> dict[str, Any]:
    return _evento({"persona_id": PERSONA, "carril": carril})


# -- Éxito: 202 --------------------------------------------------------------


def test_compania_responde_202_con_la_llamada_como_referencia(mundo: Entorno) -> None:
    respuesta = _lanzar(_carril("compania"))

    assert respuesta["statusCode"] == 202
    assert respuesta["headers"] == {"Content-Type": "application/json"}
    cuerpo = _json(respuesta)
    assert set(cuerpo) == {"estado", "carril", "referencia", "resultado"}
    assert cuerpo["estado"] == "lanzada"
    assert cuerpo["carril"] == "compania"
    assert cuerpo["resultado"] == "llamada"
    assert mundo.repo.reservas[0][0] == cuerpo["referencia"]
    assert [d for d, _ in mundo.canal.llamadas] == [MOVIL]


def test_compania_llama_siempre_con_el_flujo_de_nova(mundo: Entorno) -> None:
    _lanzar(_carril("compania"))

    assert [e["CONNECT_CONTACT_FLOW_ID"] for e in mundo.entornos_connect] == [
        FLUJO_NOVA
    ]


@pytest.mark.parametrize(
    ("carril", "tipo"), [("comprobacion", "fall"), ("emergencia", "sos")]
)
def test_los_carriles_de_alerta_responden_202_con_la_alerta(
    mundo: Entorno, carril: str, tipo: str
) -> None:
    respuesta = _lanzar(_carril(carril))

    assert respuesta["statusCode"] == 202
    assert _json(respuesta) == {
        "estado": "lanzada",
        "carril": carril,
        "referencia": ALERT_ID,
        "resultado": "protocolo_llamada",
    }
    assert mundo.repo.alertas == [(PERSONA, tipo)]
    assert mundo.avisador.alertas == [ALERT_ID]


def test_cuerpo_en_base64(mundo: Entorno) -> None:
    cuerpo = base64.b64encode(
        json.dumps({"persona_id": PERSONA, "carril": "compania"}).encode()
    ).decode()

    respuesta = _lanzar(_evento(cuerpo, isBase64Encoded=True))

    assert respuesta["statusCode"] == 202


def test_la_respuesta_y_los_logs_no_llevan_telefonos(
    mundo: Entorno, salida_logs: io.StringIO
) -> None:
    respuesta = _lanzar(_carril("emergencia"))

    assert MOVIL not in respuesta["body"] + salida_logs.getvalue()
    assert MOVIL_FAMILIAR not in respuesta["body"] + salida_logs.getvalue()


# -- Errores -----------------------------------------------------------------


def _error(respuesta: dict[str, Any], estado: int, codigo: str) -> None:
    assert respuesta["statusCode"] == estado
    cuerpo = _json(respuesta)
    assert set(cuerpo) == {"error"}
    assert cuerpo["error"]["codigo"] == codigo
    assert isinstance(cuerpo["error"]["mensaje"], str)
    assert set(cuerpo["error"]) == {"codigo", "mensaje"}


@pytest.mark.parametrize(
    "cuerpo",
    [
        None,
        "",
        "no es json",
        "[]",
        {"persona_id": PERSONA},
        {"carril": "compania"},
        {"persona_id": PERSONA, "carril": "otro"},
        {"persona_id": "no-uuid", "carril": "compania"},
        {"persona_id": PERSONA, "carril": "compania", "telefono": MOVIL},
    ],
)
def test_cuerpo_invalido_es_400_aviso_invalido(mundo: Entorno, cuerpo: Any) -> None:
    evento = {"httpMethod": "POST", "path": "/pruebas", "body": cuerpo}
    if cuerpo is not None and not isinstance(cuerpo, str):
        evento["body"] = json.dumps(cuerpo)

    _error(_lanzar(evento), 400, "aviso_invalido")

    assert mundo.repo.alertas == [] and mundo.repo.reservas == []


def test_un_evento_que_no_es_un_mapa_es_aviso_invalido(mundo: Entorno) -> None:
    _error(_lanzar("raro"), 400, "aviso_invalido")


def test_base64_roto_es_aviso_invalido(mundo: Entorno) -> None:
    _error(_lanzar(_evento("###", isBase64Encoded=True)), 400, "aviso_invalido")


def test_persona_inexistente_es_400(mundo: Entorno) -> None:
    mundo.repo.personas.clear()

    _error(_lanzar(_carril("compania")), 400, "persona_no_encontrada")


def test_movil_fuera_de_la_lista_blanca_es_403(
    mundo: Entorno, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LISTA_BLANCA", MOVIL_FAMILIAR)
    modulo.limpiar_cache()

    _error(_lanzar(_carril("compania")), 403, "telefono_no_permitido")

    assert mundo.canal.llamadas == []


def test_comprobacion_sin_p2_es_409(
    mundo: Entorno, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PROTOCOLOS_ACTIVOS", "")
    modulo.limpiar_cache()

    _error(_lanzar(_carril("comprobacion")), 409, "carril_no_disponible")

    assert mundo.repo.alertas == []


def test_llamada_en_curso_es_409(mundo: Entorno) -> None:
    mundo.repo.en_curso.add(PERSONA)

    _error(_lanzar(_carril("compania")), 409, "llamada_en_curso")


def test_compania_repetida_hoy_es_409(mundo: Entorno) -> None:
    mundo.repo.companias_hoy.add(PERSONA)

    _error(_lanzar(_carril("compania")), 409, "compania_ya_hecha_hoy")


def test_llamadas_apagadas_es_503(
    mundo: Entorno, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LLAMADAS_ACTIVAS", "false")

    _error(_lanzar(_carril("compania")), 503, "llamadas_desactivadas")


def test_pruebas_apagadas_es_503(
    mundo: Entorno, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PRUEBAS_ACTIVAS", "false")

    _error(_lanzar(_carril("compania")), 503, "pruebas_desactivadas")

    assert mundo.canal.llamadas == []


def test_sin_interruptor_de_pruebas_falla_cerrado(
    mundo: Entorno, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("PRUEBAS_ACTIVAS")

    _error(_lanzar(_carril("compania")), 503, "pruebas_desactivadas")


def test_se_mira_llamadas_activas_antes_que_pruebas_activas(
    mundo: Entorno, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LLAMADAS_ACTIVAS", "false")
    monkeypatch.setenv("PRUEBAS_ACTIVAS", "false")

    _error(_lanzar(_carril("compania")), 503, "llamadas_desactivadas")


def test_los_interruptores_se_miran_antes_de_validar_el_cuerpo(
    mundo: Entorno, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PRUEBAS_ACTIVAS", "false")

    _error(_lanzar(_evento("no es json")), 503, "pruebas_desactivadas")


def test_error_de_base_de_datos_es_500_error_base_datos(mundo: Entorno) -> None:
    def _falla(_person_id: str) -> None:
        raise ErrorBaseDatos("detalle interno con " + MOVIL)

    mundo.repo.persona_de_prueba = _falla  # type: ignore[method-assign]

    respuesta = _lanzar(_carril("compania"))

    _error(respuesta, 500, "error_base_datos")
    assert MOVIL not in respuesta["body"]


def test_error_de_connect_es_500_error_connect(mundo: Entorno) -> None:
    mundo.canal.error = ErrorConnect("detalle interno")

    _error(_lanzar(_carril("compania")), 500, "error_connect")


def test_un_fallo_del_canal_en_el_aviso_es_error_connect(mundo: Entorno) -> None:
    mundo.avisador.desenlace = Desenlace(Resultado.FALLO_CANAL)

    _error(_lanzar(_carril("emergencia")), 500, "error_connect")


def test_datos_mal_formados_de_la_alerta_son_error_interno_como_en_avisos(
    mundo: Entorno,
) -> None:
    mundo.avisador.desenlace = None

    _error(_lanzar(_carril("comprobacion")), 500, "error_interno")


def test_datos_invalidos_de_aurora_son_error_interno(mundo: Entorno) -> None:
    def _falla(_person_id: str) -> None:
        raise DatosInvalidos("respuesta rara")

    mundo.repo.persona_de_prueba = _falla  # type: ignore[method-assign]

    _error(_lanzar(_carril("compania")), 500, "error_interno")


def test_falta_el_flujo_de_nova_es_error_configuracion(
    mundo: Entorno, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("CONNECT_FLUJO_CHECKIN_NOVA_ID")

    _error(_lanzar(_carril("compania")), 500, "error_configuracion")


def test_lista_blanca_mal_configurada_es_error_configuracion(
    mundo: Entorno, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LISTA_BLANCA", "no-es-un-telefono")

    _error(_lanzar(_carril("compania")), 500, "error_configuracion")


def test_error_inesperado_es_500_error_interno_sin_filtrar_nada(
    mundo: Entorno, salida_logs: io.StringIO
) -> None:
    mundo.canal.error = RuntimeError("secreto " + MOVIL)

    respuesta = _lanzar(_carril("compania"))

    _error(respuesta, 500, "error_interno")
    assert "secreto" not in respuesta["body"]
    registros = salida_logs.getvalue()
    assert "error_inesperado" in registros
    assert MOVIL not in registros
    assert "secreto" not in registros


def test_un_error_del_dominio_sin_texto_publico_es_error_interno(
    mundo: Entorno,
) -> None:
    from core.errores import EscaladoEnCurso

    mundo.canal.error = EscaladoEnCurso("x")

    _error(_lanzar(_carril("compania")), 500, "error_interno")


def test_el_503_deliberado_se_registra_como_aviso_no_como_error(
    mundo: Entorno, monkeypatch: pytest.MonkeyPatch, salida_logs: io.StringIO
) -> None:
    monkeypatch.setenv("PRUEBAS_ACTIVAS", "false")

    _lanzar(_carril("compania"))

    registro = json.loads(salida_logs.getvalue().splitlines()[-1])
    assert registro["level"] == "WARNING"
    assert registro["codigo"] == "pruebas_desactivadas"


def test_un_5xx_real_se_registra_como_error(
    mundo: Entorno, salida_logs: io.StringIO
) -> None:
    mundo.canal.error = ErrorConnect("x")

    _lanzar(_carril("compania"))

    registro = json.loads(salida_logs.getvalue().splitlines()[-1])
    assert registro["level"] == "ERROR"
    assert registro["codigo"] == "error_connect"
