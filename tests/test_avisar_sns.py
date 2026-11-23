"""Lambda de entrada por SNS: del mensaje de la alerta a la llamada."""

import io
import json
import logging
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

import handlers.avisar_sns as modulo
from adapters.aurora import AuroraAdapter
from adapters.connect import ConnectAdapter
from core.alerta import Alerta
from core.destinatario import Destinatario
from core.errores import DatosInvalidos, ErrorBaseDatos, ErrorConfiguracion
from tests.dobles import CanalFalso, RepositorioFalso

RAIZ = Path(__file__).resolve().parent.parent
ALERT_ID = "0b6f1c1e-4a52-4d0e-9d6a-1f2b3c4d5e6f"
OTRO_ID = "22222222-3333-4444-8555-666666666666"
PERSON_ID = "11111111-1111-4111-8111-111111111111"
TELEFONO = "+447700900001"
# Datos que viajan en el cuerpo y que nunca deben salir en logs ni errores.
SECRETO_CALLE = "Calle Inventada 7"
SECRETO_TEL = "+447700900777"
SECRETO_NOMBRE = "Cuidadora Ficticia"
SECRETOS = (SECRETO_CALLE, SECRETO_TEL, SECRETO_NOMBRE)
ENTORNO = {
    "LLAMADAS_ACTIVAS": "true",
    "LISTA_BLANCA": TELEFONO,
    "DB_CLUSTER_ARN": "arn:aws:rds:eu-west-1:000000000000:cluster:falso",
    "DB_SECRET_ARN": "arn:aws:secretsmanager:eu-west-1:000000000000:secret:falso",
    "DB_NAME": "falsa",
}


@dataclass
class ContextoFalso:
    function_name: str = "vita-dev-callbot-avisar-sns"
    memory_limit_in_mb: int = 128
    invoked_function_arn: str = "arn:aws:lambda:eu-west-1:000000000000:function:f"
    aws_request_id: str = "req-1"


def _alerta(alert_id: str = ALERT_ID) -> Alerta:
    return Alerta(
        alert_id=alert_id,
        person_id=PERSON_ID,
        rule_id="sos",
        severity="critical",
        antiguedad_segundos=10,
        persona_nombre="Persona Prueba",
    )


@pytest.fixture
def canal() -> CanalFalso:
    return CanalFalso(contact_id="contacto-123")


@pytest.fixture
def repo(
    monkeypatch: pytest.MonkeyPatch, canal: CanalFalso
) -> Iterator[RepositorioFalso]:
    for nombre, valor in ENTORNO.items():
        monkeypatch.setenv(nombre, valor)
    falso = RepositorioFalso()
    falso.alertas[ALERT_ID] = _alerta()
    falso.consentimientos.add((PERSON_ID, "alert_calls"))
    falso.contactos[PERSON_ID] = Destinatario(
        contacto_id="33333333-3333-4333-8333-333333333333",
        nombre="Familiar Prueba",
        telefono=TELEFONO,
    )
    monkeypatch.setattr(
        AuroraAdapter, "desde_entorno", classmethod(lambda _c, _e: falso)
    )
    monkeypatch.setattr(
        ConnectAdapter, "desde_entorno", classmethod(lambda _c, _e: canal)
    )
    modulo.limpiar_cache()
    yield falso
    modulo.limpiar_cache()


@pytest.fixture
def salida_logs() -> Iterator[io.StringIO]:
    manejador = modulo.logger.registered_handler
    buffer = io.StringIO()
    anterior = manejador.setStream(buffer)
    yield buffer
    manejador.setStream(anterior)


def _cuerpo(alert_id: str = ALERT_ID) -> str:
    return json.dumps(
        {
            "id": alert_id,
            "rule_id": "sos",
            "address": SECRETO_CALLE,
            "caregivers": [{"name": SECRETO_NOMBRE, "phone": SECRETO_TEL}],
        }
    )


def _record(mensaje: object, atributos: object = None) -> dict[str, Any]:
    sns: dict[str, Any] = {"Type": "Notification", "Message": mensaje}
    if atributos is not None:
        sns["MessageAttributes"] = atributos
    return {"EventSource": "aws:sns", "Sns": sns}


def _evento(*records: dict[str, Any]) -> dict[str, Any]:
    return {"Records": list(records)}


def _lanzar(evento: object) -> None:
    modulo.handler(evento, ContextoFalso())


def _todo_el_log(buffer: io.StringIO, caplog: pytest.LogCaptureFixture) -> str:
    return buffer.getvalue() + caplog.text


def test_mensaje_valido_llama_una_vez(
    repo: RepositorioFalso, canal: CanalFalso
) -> None:
    _lanzar(_evento(_record(_cuerpo())))

    assert [d for d, _ in canal.llamadas] == [TELEFONO]
    assert repo.recibidas == [ALERT_ID]


def test_id_por_atributo_de_mensaje(repo: RepositorioFalso) -> None:
    atributos = {"alert_id": {"Type": "String", "Value": ALERT_ID}}

    _lanzar(_evento(_record("texto libre", atributos)))

    assert repo.recibidas == [ALERT_ID]


def test_mismo_aviso_dos_veces_llama_una_sola(
    repo: RepositorioFalso, canal: CanalFalso
) -> None:
    _lanzar(_evento(_record(_cuerpo())))
    _lanzar(_evento(_record(_cuerpo())))

    assert len(canal.llamadas) == 1


def test_varios_records_se_procesan_todos(
    repo: RepositorioFalso, canal: CanalFalso
) -> None:
    repo.alertas[OTRO_ID] = _alerta(OTRO_ID)

    _lanzar(_evento(_record(_cuerpo()), _record(_cuerpo(OTRO_ID))))

    assert repo.recibidas == [ALERT_ID, OTRO_ID]


def test_un_record_invalido_no_impide_los_demas(
    repo: RepositorioFalso, canal: CanalFalso
) -> None:
    _lanzar(_evento(_record("no es json"), _record(_cuerpo())))

    assert repo.recibidas == [ALERT_ID]
    assert len(canal.llamadas) == 1


@pytest.mark.parametrize(
    "evento",
    [None, {}, {"Records": None}, {"Records": []}, {"Records": ["x", 1, None]}],
)
def test_evento_sin_records_utiles_se_descarta(
    repo: RepositorioFalso, evento: Any
) -> None:
    _lanzar(evento)

    assert repo.recibidas == []


@pytest.mark.parametrize(
    "mensaje", ["", "no es json", "{}", '{"id": "no-uuid"}', "[1, 2]", None]
)
def test_mensaje_invalido_se_descarta_sin_datos_en_el_log(
    repo: RepositorioFalso,
    salida_logs: io.StringIO,
    caplog: pytest.LogCaptureFixture,
    mensaje: Any,
) -> None:
    caplog.set_level(logging.DEBUG)

    _lanzar(_evento(_record(mensaje)))

    assert repo.recibidas == []
    registros = [json.loads(x) for x in salida_logs.getvalue().splitlines()]
    assert [r["message"] for r in registros] == ["aviso_sns_descartado"]
    assert registros[0]["codigo"] == "aviso_invalido"


def test_llamadas_desactivadas_descarta_sin_tocar_nada(
    repo: RepositorioFalso,
    canal: CanalFalso,
    monkeypatch: pytest.MonkeyPatch,
    salida_logs: io.StringIO,
) -> None:
    monkeypatch.setenv("LLAMADAS_ACTIVAS", "false")

    _lanzar(_evento(_record(_cuerpo())))

    assert repo.recibidas == []
    assert canal.llamadas == []
    assert "llamadas_desactivadas" in salida_logs.getvalue()


def test_fuera_de_lista_blanca_no_llama(
    repo: RepositorioFalso, canal: CanalFalso, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LISTA_BLANCA", "+447700900099")
    modulo.limpiar_cache()

    _lanzar(_evento(_record(_cuerpo())))

    assert canal.llamadas == []


def test_datos_invalidos_se_descarta_sin_reintentar(
    repo: RepositorioFalso, monkeypatch: pytest.MonkeyPatch
) -> None:
    def falla(_alert_id: str) -> None:
        raise DatosInvalidos("fila con datos mal formados")

    monkeypatch.setattr(repo, "registrar_recepcion", falla)

    _lanzar(_evento(_record(_cuerpo())))  # no lanza


def test_error_transitorio_se_propaga_para_reintentar(
    repo: RepositorioFalso, monkeypatch: pytest.MonkeyPatch
) -> None:
    def falla(_alert_id: str) -> None:
        raise ErrorBaseDatos(f"fallo con {SECRETO_CALLE}")

    monkeypatch.setattr(repo, "registrar_recepcion", falla)

    with pytest.raises(modulo.ErrorEntradaSns) as info:
        _lanzar(_evento(_record(_cuerpo())))

    assert info.value.codigo == "error_base_datos"
    assert SECRETO_CALLE not in str(info.value)
    assert info.value.__cause__ is None
    assert info.value.__suppress_context__


def test_error_de_configuracion_se_propaga(
    monkeypatch: pytest.MonkeyPatch, repo: RepositorioFalso
) -> None:
    def falla(_c: object, _e: object) -> None:
        raise ErrorConfiguracion("falta DB_NAME")

    monkeypatch.setattr(AuroraAdapter, "desde_entorno", classmethod(falla))
    modulo.limpiar_cache()

    with pytest.raises(modulo.ErrorEntradaSns) as info:
        _lanzar(_evento(_record(_cuerpo())))

    assert info.value.codigo == "error_configuracion"


def test_error_inesperado_se_propaga_saneado(
    repo: RepositorioFalso,
    monkeypatch: pytest.MonkeyPatch,
    salida_logs: io.StringIO,
    caplog: pytest.LogCaptureFixture,
) -> None:
    def falla(_alert_id: str) -> None:
        raise RuntimeError(f"{SECRETO_NOMBRE} {SECRETO_TEL}")

    monkeypatch.setattr(repo, "registrar_recepcion", falla)
    caplog.set_level(logging.DEBUG)

    with pytest.raises(modulo.ErrorEntradaSns) as info:
        _lanzar(_evento(_record(_cuerpo())))

    assert info.value.codigo == "error_interno"
    texto = str(info.value) + repr(info.value) + _todo_el_log(salida_logs, caplog)
    assert not any(s in texto for s in SECRETOS)
    assert "RuntimeError" in salida_logs.getvalue()


def test_con_varios_records_el_fallo_transitorio_no_corta_a_los_demas(
    repo: RepositorioFalso, canal: CanalFalso, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo.alertas[OTRO_ID] = _alerta(OTRO_ID)
    original = repo.registrar_recepcion

    def falla_la_primera(alert_id: str) -> None:
        if alert_id == ALERT_ID:
            raise ErrorBaseDatos("caido")
        original(alert_id)

    monkeypatch.setattr(repo, "registrar_recepcion", falla_la_primera)

    with pytest.raises(modulo.ErrorEntradaSns):
        _lanzar(_evento(_record(_cuerpo()), _record(_cuerpo(OTRO_ID))))

    assert repo.recibidas == [OTRO_ID]
    assert len(canal.llamadas) == 1


def test_el_cuerpo_nunca_acaba_en_los_logs(
    repo: RepositorioFalso,
    salida_logs: io.StringIO,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)

    _lanzar(_evento(_record(_cuerpo())))
    _lanzar(_evento(_record(_cuerpo() + "{roto")))
    _lanzar(_evento(_record(_cuerpo("no-uuid"))))

    texto = _todo_el_log(salida_logs, caplog)
    assert texto
    assert not any(s in texto for s in SECRETOS)
    assert "caregivers" not in texto
    assert "Records" not in texto


def test_el_evento_no_se_registra_aunque_lo_pida_el_entorno(
    repo: RepositorioFalso,
    monkeypatch: pytest.MonkeyPatch,
    salida_logs: io.StringIO,
) -> None:
    monkeypatch.setenv("POWERTOOLS_LOGGER_LOG_EVENT", "true")

    _lanzar(_evento(_record(_cuerpo())))

    assert not any(s in salida_logs.getvalue() for s in SECRETOS)


def test_evento_de_ejemplo_es_un_evento_sns_valido(
    repo: RepositorioFalso,
) -> None:
    evento = json.loads((RAIZ / "events" / "aviso-sns.json").read_text("utf-8"))
    mensaje = json.loads(evento["Records"][0]["Sns"]["Message"])
    repo.alertas[mensaje["id"]] = _alerta(mensaje["id"])

    _lanzar(evento)

    assert repo.recibidas == [mensaje["id"]]
    assert evento["Records"][0]["EventSource"] == "aws:sns"
    assert evento["Records"][0]["Sns"]["TopicArn"].endswith(":vita-dev-alerts")
