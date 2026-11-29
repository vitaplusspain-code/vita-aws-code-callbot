import json
import logging
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from botocore.exceptions import ClientError

import handlers.conversacion as modulo
from adapters.aurora_checkin import AuroraCheckin
from core.checkin_guion import TEXTOS, Trato


@dataclass
class ContextoFalso:
    function_name: str = "vita-dev-callbot-conversacion"
    memory_limit_in_mb: int = 128
    invoked_function_arn: str = "arn:aws:lambda:eu-central-1:000000000000:function:f"
    aws_request_id: str = "req-1"


RAIZ = Path(__file__).resolve().parent.parent
NOMBRE = "Marisol"
CENTINELA = "zanahoria hervida"
CONTEXTO = ContextoFalso()
URGENCIA = TEXTOS[Trato.USTED].urgencia.replace(", {nombre}", "")


@pytest.fixture(autouse=True)
def _entorno(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("DEMO_PERSONA_NOMBRE", NOMBRE)
    monkeypatch.setenv("DEMO_TRATO", "usted")
    modulo.limpiar_cache()
    yield


def _evento(nombre: str) -> dict[str, Any]:
    return json.loads((RAIZ / "events" / nombre).read_text(encoding="utf-8"))


def _con_texto(evento: dict[str, Any], texto: str) -> dict[str, Any]:
    return {**evento, "inputTranscript": texto}


def _mensaje(respuesta: dict[str, Any]) -> str:
    return respuesta["messages"][0]["content"]


def _atributos(respuesta: dict[str, Any]) -> dict[str, str]:
    return respuesta["sessionState"]["sessionAttributes"]


def test_el_primer_turno_saluda_y_pregunta() -> None:
    respuesta = modulo.handler(_evento("lex-inicio.json"), CONTEXTO)

    assert respuesta["sessionState"]["dialogAction"]["type"] == "ElicitSlot"
    assert f"Qué bien oírle, {NOMBRE}" in _mensaje(respuesta)
    assert _atributos(respuesta)["checkin_paso"] == "animo_hoy"
    assert _atributos(respuesta)["call_id"].startswith("0b6c1f0e")


def test_un_turno_normal_avanza_a_la_siguiente_pregunta() -> None:
    respuesta = modulo.handler(_evento("lex-turno.json"), CONTEXTO)

    assert _atributos(respuesta)["checkin_paso"] == "sueno"
    assert "dormido" in _mensaje(respuesta)


def test_una_urgencia_cierra_la_llamada_con_el_112() -> None:
    evento = _con_texto(_evento("lex-turno.json"), "me he caído y no me levanto")

    respuesta = modulo.handler(evento, CONTEXTO)

    assert respuesta["sessionState"]["dialogAction"] == {"type": "Close"}
    assert respuesta["sessionState"]["intent"]["state"] == "Fulfilled"
    assert "112" in _mensaje(respuesta)


def test_el_riesgo_se_atiende_aunque_falle_la_configuracion_del_contexto(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("DEMO_PERSONA_NOMBRE")
    evento = _con_texto(_evento("lex-turno.json"), "me duele el pecho")

    respuesta = modulo.handler(evento, CONTEXTO)

    assert respuesta["sessionState"]["dialogAction"] == {"type": "Close"}
    assert _mensaje(respuesta) == URGENCIA


def test_sin_contexto_y_sin_riesgo_cierra_con_el_texto_de_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("DEMO_PERSONA_NOMBRE")

    respuesta = modulo.handler(_evento("lex-turno.json"), CONTEXTO)

    assert respuesta["sessionState"]["dialogAction"] == {"type": "Close"}
    assert _mensaje(respuesta) == TEXTOS[Trato.USTED].cierre_error
    assert _atributos(respuesta)["call_id"].startswith("0b6c1f0e")


def test_un_evento_basura_no_rompe_el_handler() -> None:
    respuesta = modulo.handler(None, CONTEXTO)

    assert respuesta["sessionState"]["dialogAction"] == {"type": "Close"}
    assert _mensaje(respuesta) == TEXTOS[Trato.USTED].cierre_error


def test_una_excepcion_inesperada_devuelve_un_close_valido(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def _rompe(*_: object, **__: object) -> None:
        raise RuntimeError(f"fallo con {CENTINELA}")

    monkeypatch.setattr(modulo, "_servicio", _rompe)

    respuesta = modulo.handler(_evento("lex-turno.json"), CONTEXTO)

    assert respuesta["sessionState"]["dialogAction"] == {"type": "Close"}
    assert respuesta["sessionState"]["intent"]["state"] == "Fulfilled"
    assert _mensaje(respuesta) == TEXTOS[Trato.USTED].cierre_error
    assert CENTINELA not in caplog.text


def test_una_excepcion_inesperada_no_oculta_el_riesgo(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _rompe(*_: object, **__: object) -> None:
        raise RuntimeError("fallo")

    monkeypatch.setattr(modulo, "_servicio", _rompe)
    evento = _con_texto(_evento("lex-turno.json"), "no puedo respirar")

    respuesta = modulo.handler(evento, CONTEXTO)

    assert _mensaje(respuesta) == URGENCIA


def test_si_hasta_la_emergencia_falla_devuelve_el_close_fijo(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _rompe(*_: object, **__: object) -> None:
        raise RuntimeError("fallo")

    monkeypatch.setattr(modulo, "_servicio", _rompe)
    monkeypatch.setattr(modulo, "construir_respuesta", _rompe)

    respuesta = modulo.handler(_evento("lex-turno.json"), CONTEXTO)

    assert respuesta["sessionState"]["dialogAction"] == {"type": "Close"}
    assert respuesta["sessionState"]["intent"]["state"] == "Fulfilled"
    assert _mensaje(respuesta) == TEXTOS[Trato.USTED].cierre_error


def test_la_respuesta_fija_no_se_comparte_entre_llamadas(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _rompe(*_: object, **__: object) -> None:
        raise RuntimeError("fallo")

    monkeypatch.setattr(modulo, "_servicio", _rompe)
    monkeypatch.setattr(modulo, "construir_respuesta", _rompe)

    primera = modulo.handler(None, CONTEXTO)
    primera["messages"].clear()

    assert modulo.handler(None, CONTEXTO)["messages"]


def test_los_logs_no_contienen_la_frase_ni_el_nombre(
    capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    turno = _con_texto(_evento("lex-turno.json"), f"bien, como {CENTINELA}")
    urgencia = _con_texto(_evento("lex-turno.json"), f"me he caído con {CENTINELA}")

    for evento in (_evento("lex-inicio.json"), turno, urgencia):
        modulo.handler(evento, CONTEXTO)

    salida = capsys.readouterr()
    registros = " ".join(str(r.__dict__) for r in caplog.records)
    todo = salida.out + salida.err + caplog.text + registros
    assert CENTINELA not in todo
    assert NOMBRE not in todo
    assert "caído" not in todo
    assert "turno" in caplog.text


def test_el_log_del_turno_trae_solo_los_campos_permitidos(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    evento = _con_texto(_evento("lex-turno.json"), "me siento solo, no quiero vivir")

    modulo.handler(evento, CONTEXTO)

    registro = next(r for r in caplog.records if r.getMessage() == "turno")
    assert registro.riesgo == "self_harm"
    assert registro.terminado is True
    assert registro.n_observaciones == 0
    assert registro.session_id == "5f0a9c2e-7777-4888-9999-aaaabbbbcccc"
    assert registro.paso == "fin"
    assert registro.intentos == 0
    assert "vivir" not in str(registro.__dict__)


def test_limpiar_cache_recrea_las_dependencias(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    modulo.handler(_evento("lex-inicio.json"), CONTEXTO)
    monkeypatch.setenv("DEMO_PERSONA_NOMBRE", "Lucía")

    modulo.limpiar_cache()
    respuesta = modulo.handler(_evento("lex-inicio.json"), CONTEXTO)

    assert "Qué bien oírle, Lucía" in _mensaje(respuesta)


def test_el_origen_de_una_excepcion_sin_traza_es_desconocido() -> None:
    assert modulo._origen(RuntimeError("x")) == "desconocido"


def test_un_fallo_de_configuracion_se_distingue_en_el_log(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv("DEMO_PERSONA_NOMBRE", f"{CENTINELA}1")
    caplog.set_level(logging.INFO)

    respuesta = modulo.handler(_evento("lex-turno.json"), CONTEXTO)

    mensajes = [r.getMessage() for r in caplog.records]
    assert "servicio_no_disponible" in mensajes
    assert "fallo_de_turno" not in mensajes
    registro = next(r for r in caplog.records if r.getMessage() == mensajes[0])
    assert registro.tipo == "ErrorConfiguracion"
    assert CENTINELA not in caplog.text
    assert _mensaje(respuesta) == TEXTOS[Trato.USTED].cierre_error


def test_un_fallo_del_turno_se_distingue_en_el_log(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def _rompe(*_: object, **__: object) -> None:
        raise RuntimeError(f"fallo con {CENTINELA}")

    monkeypatch.setattr(modulo.ServicioConversacion, "responder", _rompe)
    caplog.set_level(logging.INFO)

    modulo.handler(_evento("lex-turno.json"), CONTEXTO)

    mensajes = [r.getMessage() for r in caplog.records]
    assert "fallo_de_turno" in mensajes
    assert "servicio_no_disponible" not in mensajes
    assert "error_inesperado" in mensajes
    assert CENTINELA not in caplog.text


def test_un_fallo_del_log_del_turno_no_descarta_la_respuesta(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _rompe(*_: object, **__: object) -> None:
        raise RuntimeError("log roto")

    monkeypatch.setattr(modulo, "_registrar_turno", _rompe)

    respuesta = modulo.handler(_evento("lex-turno.json"), CONTEXTO)

    assert _atributos(respuesta)["checkin_paso"] == "sueno"
    assert "dormido" in _mensaje(respuesta)


def test_los_logs_del_core_salen_por_el_logger_del_handler() -> None:
    nucleo = logging.getLogger("core")

    assert modulo.logger.registered_handler in nucleo.handlers


# --- Aurora (fase 4) ----------------------------------------------------------


CONTACTO_EVENTO = "5f0a9c2e-7777-4888-9999-aaaabbbbcccc"


class _RdsFalso:
    """Cliente de rds-data falso: lee la fila indicada y acepta toda escritura.

    Solo reconoce el contacto `contacto`: con otro, ni lee ni escribe (como el
    SQL real, que exige `connect_contact_id = :contacto_id`).
    """

    def __init__(self, filas: list[dict[str, str]]) -> None:
        self.filas = filas
        self.contacto = CONTACTO_EVENTO
        self.sentencias: list[str] = []
        self.parametros: list[dict[str, str]] = []
        self.fallo: Exception | None = None

    def execute_statement(self, **kwargs: Any) -> dict[str, Any]:
        sql = kwargs["sql"]
        self.sentencias.append(sql)
        if self.fallo is not None:
            raise self.fallo
        parametros = {
            p["name"]: p["value"]["stringValue"]
            for p in kwargs["parameters"]
            if "stringValue" in p["value"]
        }
        self.parametros.append(parametros)
        propio = parametros.get("contacto_id") == self.contacto
        if sql.startswith("SELECT"):
            return {"formattedRecords": json.dumps(self.filas if propio else [])}
        return {"numberOfRecordsUpdated": 1 if propio else 0}


@pytest.fixture
def rds(monkeypatch: pytest.MonkeyPatch) -> _RdsFalso:
    falso = _RdsFalso([{"nombre": "Lucía", "trato": "tu", "proposito": "checkin"}])

    def crear(cls: Any, cluster: str, secreto: str, base: str) -> Any:
        return cls(falso, cluster, secreto, base)

    monkeypatch.setattr(AuroraCheckin, "crear", classmethod(crear))
    monkeypatch.setenv("DB_CLUSTER_ARN", "arn:cluster")
    monkeypatch.setenv("DB_SECRET_ARN", "arn:secreto")
    monkeypatch.setenv("DB_NAME", "vitaplus")
    modulo.limpiar_cache()
    return falso


def test_con_aurora_configurada_el_nombre_sale_de_la_base(rds: _RdsFalso) -> None:
    respuesta = modulo.handler(_evento("lex-inicio.json"), CONTEXTO)

    assert "Lucía" in _mensaje(respuesta)
    assert NOMBRE not in _mensaje(respuesta)
    assert any(s.startswith("SELECT") for s in rds.sentencias)


def test_con_aurora_configurada_se_guardan_las_observaciones(rds: _RdsFalso) -> None:
    modulo.handler(_evento("lex-turno.json"), CONTEXTO)

    assert any("callbot_observation" in s for s in rds.sentencias)
    assert any("callbot_checkin" in s for s in rds.sentencias)


def test_con_aurora_una_llamada_que_no_es_valida_cierra_con_error(
    rds: _RdsFalso,
) -> None:
    rds.filas.clear()

    respuesta = modulo.handler(_evento("lex-turno.json"), CONTEXTO)

    assert _mensaje(respuesta) == TEXTOS[Trato.USTED].cierre_error
    assert not any("callbot_observation" in s for s in rds.sentencias)


def test_con_aurora_una_llamada_que_no_es_valida_atiende_el_riesgo(
    rds: _RdsFalso,
) -> None:
    rds.filas.clear()
    evento = _con_texto(_evento("lex-turno.json"), "me duele el pecho")

    respuesta = modulo.handler(evento, CONTEXTO)

    assert _mensaje(respuesta) == URGENCIA


def test_con_aurora_a_medio_configurar_falla_cerrado_y_atiende_el_riesgo(
    rds: _RdsFalso, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("DB_SECRET_ARN")
    evento = _con_texto(_evento("lex-turno.json"), "me duele el pecho")

    respuesta = modulo.handler(evento, CONTEXTO)

    assert _mensaje(respuesta) == URGENCIA
    assert rds.sentencias == []


def test_con_aurora_el_contacto_del_evento_viaja_a_todas_las_sentencias(
    rds: _RdsFalso,
) -> None:
    modulo.handler(_evento("lex-turno.json"), CONTEXTO)

    assert len(rds.parametros) >= 3
    assert {p["contacto_id"] for p in rds.parametros} == {CONTACTO_EVENTO}


def test_con_aurora_un_call_id_de_otro_contacto_no_lee_ni_escribe(
    rds: _RdsFalso,
) -> None:
    rds.contacto = "11111111-2222-4333-8444-555555555555"

    respuesta = modulo.handler(_evento("lex-turno.json"), CONTEXTO)

    assert _mensaje(respuesta) == TEXTOS[Trato.USTED].cierre_error
    assert "Lucía" not in _mensaje(respuesta)
    assert not any("callbot_observation" in s for s in rds.sentencias)


def test_con_aurora_un_session_id_que_no_es_contacto_no_consulta_nada(
    rds: _RdsFalso,
) -> None:
    evento = {**_evento("lex-turno.json"), "sessionId": "no-es-un-contacto"}

    respuesta = modulo.handler(evento, CONTEXTO)

    assert _mensaje(respuesta) == TEXTOS[Trato.USTED].cierre_error
    assert not any("callbot_observation" in s for s in rds.sentencias)


def test_con_aurora_los_logs_no_contienen_la_frase_ni_el_nombre(
    rds: _RdsFalso,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Los logs del core salen por el handler de Powertools; aquí también a caplog.
    nucleo = logging.getLogger("core")
    monkeypatch.setattr(nucleo, "propagate", True)
    caplog.set_level(logging.DEBUG)
    turno = _con_texto(_evento("lex-turno.json"), f"bien, como {CENTINELA}")
    urgencia = _con_texto(_evento("lex-turno.json"), f"me he caído con {CENTINELA}")

    modulo.handler(_evento("lex-inicio.json"), CONTEXTO)
    modulo.handler(turno, CONTEXTO)
    rds.fallo = ClientError({"Error": {"Code": "ForbiddenException"}}, "x")
    modulo.handler(urgencia, CONTEXTO)  # la base cae: se registra el fallo

    salida = capsys.readouterr()
    registros = " ".join(str(r.__dict__) for r in caplog.records)
    todo = salida.out + salida.err + caplog.text + registros
    assert "Lucía" not in todo
    assert CENTINELA not in todo
    assert "caído" not in todo
    assert "riesgo_no_registrado" in todo
    assert "arn:cluster" not in todo
    assert "arn:secreto" not in todo


def test_el_adaptador_de_aurora_no_se_carga_sin_aurora(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delitem(sys.modules, "adapters.aurora_checkin", raising=False)
    modulo.limpiar_cache()

    modulo.handler(_evento("lex-inicio.json"), CONTEXTO)

    assert "adapters.aurora_checkin" not in sys.modules


def test_calentar_responde_al_momento_sin_pasar_por_lex() -> None:
    respuesta = modulo.handler({"calentar": True}, CONTEXTO)

    assert respuesta == {"calentado": True}


def test_calentar_crea_el_servicio_para_calentar_los_clientes() -> None:
    modulo.handler({"calentar": True}, CONTEXTO)

    assert modulo._servicio.cache_info().currsize == 1


def test_calentar_no_falla_si_el_servicio_no_se_puede_crear(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _rompe() -> None:
        raise RuntimeError("sin configuracion")

    monkeypatch.setattr(modulo, "_servicio", _rompe)

    assert modulo.handler({"calentar": True}, CONTEXTO) == {"calentado": True}


@pytest.mark.parametrize("valor", [False, None, "true", 1, 0])
def test_calentar_solo_con_true_exacto(valor: object) -> None:
    respuesta = modulo.handler(
        {**_evento("lex-inicio.json"), "calentar": valor}, CONTEXTO
    )

    assert "sessionState" in respuesta


def test_un_evento_de_lex_real_sigue_su_camino() -> None:
    respuesta = modulo.handler(_evento("lex-inicio.json"), CONTEXTO)

    assert "calentado" not in respuesta
    assert "sessionState" in respuesta
