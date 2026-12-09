"""Interruptor de `avisar_alerta` (compartido por `POST /avisos` y SNS)."""

import logging
from collections.abc import Iterator
from datetime import time
from typing import Any

import pytest

import handlers.avisar_sns as modulo_sns
import handlers.servicio_aviso as modulo
from adapters.aurora import AuroraAdapter
from adapters.connect import ConnectAdapter
from core.alerta import Alerta
from core.avisar import Resultado
from core.destinatario import Destinatario
from core.errores import ErrorConfiguracion
from tests.dobles import CanalFalso
from tests.dobles_alerta import CanalConversacionFalso, RepositorioAlertasFalso

ALERT_ID = "0b6f1c1e-4a52-4d0e-9d6a-1f2b3c4d5e6f"
PERSON_ID = "11111111-1111-4111-8111-111111111111"
CONTACTO_ID = "22222222-2222-4222-8222-222222222222"
FLUJO_CONVERSACION = "b3f1c2d4-1111-4222-8333-444455556666"
FLUJO_AVISO = "aaaaaaaa-1111-4222-8333-444455556666"
MOVIL = "+447700900002"
FAMILIAR = "+447700900001"
ENTORNO = {
    "LLAMADAS_ACTIVAS": "true",
    "LISTA_BLANCA": f"{MOVIL},{FAMILIAR}",
    "DB_CLUSTER_ARN": "arn:aws:rds:eu-west-1:000000000000:cluster:falso",
    "DB_SECRET_ARN": "arn:aws:secretsmanager:eu-west-1:000000000000:secret:falso",
    "DB_NAME": "falsa",
    "CONNECT_INSTANCE_ID": "instancia",
    "CONNECT_CONTACT_FLOW_ID": FLUJO_AVISO,
    "CONNECT_NUMERO_ORIGEN": "+34900000000",
}


def _alerta(**cambios: Any) -> Alerta:
    datos: dict[str, Any] = {
        "alert_id": ALERT_ID,
        "person_id": PERSON_ID,
        "rule_id": "fall_confirmed",
        "severity": "critical",
        "antiguedad_segundos": 10,
        "persona_nombre": "Persona Prueba",
    }
    return Alerta(**{**datos, **cambios})


class Entorno:
    """Dobles de Aurora y de las dos instancias de Connect."""

    def __init__(self) -> None:
        self.repo = RepositorioAlertasFalso()
        self.repo.alertas[ALERT_ID] = _alerta()
        self.repo.consentimientos |= {(PERSON_ID, "alert_calls"), (PERSON_ID, "calls")}
        self.repo.contactos[PERSON_ID] = Destinatario(
            contacto_id=CONTACTO_ID, nombre="Familiar Prueba", telefono=FAMILIAR
        )
        self.repo.moviles[PERSON_ID] = MOVIL
        self.canal_aviso = CanalFalso(contact_id="contacto-aviso")
        self.canal_persona = CanalConversacionFalso()
        self.flujos_pedidos: list[str] = []


@pytest.fixture
def entorno(monkeypatch: pytest.MonkeyPatch) -> Iterator[Entorno]:
    for nombre, valor in ENTORNO.items():
        monkeypatch.setenv(nombre, valor)
    monkeypatch.delenv("PROTOCOLOS_ACTIVOS", raising=False)
    monkeypatch.delenv("CONNECT_FLUJO_CONVERSACION_ID", raising=False)
    e = Entorno()

    def _connect(_clase: Any, env: Any, _lista: Any = None) -> Any:
        e.flujos_pedidos.append(env["CONNECT_CONTACT_FLOW_ID"])
        if env["CONNECT_CONTACT_FLOW_ID"] == FLUJO_CONVERSACION:
            return e.canal_persona
        return e.canal_aviso

    monkeypatch.setattr(
        AuroraAdapter, "desde_entorno", classmethod(lambda _c, _e: e.repo)
    )
    monkeypatch.setattr(ConnectAdapter, "desde_entorno", classmethod(_connect))
    modulo.limpiar_cache()
    yield e
    modulo.limpiar_cache()


def _activar(monkeypatch: pytest.MonkeyPatch, protocolos: str) -> None:
    monkeypatch.setenv("PROTOCOLOS_ACTIVOS", protocolos)
    monkeypatch.setenv("CONNECT_FLUJO_CONVERSACION_ID", FLUJO_CONVERSACION)


# --- Regresión: interruptor vacío = comportamiento de hoy -----------------------


@pytest.mark.parametrize("valor", [None, "", "  "])
def test_con_el_interruptor_vacio_la_caida_va_directa_al_familiar(
    entorno: Entorno, monkeypatch: pytest.MonkeyPatch, valor: str | None
) -> None:
    if valor is not None:
        monkeypatch.setenv("PROTOCOLOS_ACTIVOS", valor)

    desenlace = modulo.avisar_alerta(ALERT_ID)

    assert desenlace is not None
    assert desenlace.resultado is Resultado.LLAMADA
    assert desenlace.contact_id == "contacto-aviso"
    # Exactamente las llamadas de hoy a los dobles.
    assert entorno.repo.recibidas == [ALERT_ID]
    assert len(entorno.repo.reservas) == 1
    assert entorno.repo.reservas[0].destinatario.telefono == FAMILIAR
    assert [d for d, _ in entorno.canal_aviso.llamadas] == [FAMILIAR]
    assert entorno.repo.contactos_registrados[0][1] == "contacto-aviso"
    assert entorno.repo.fallos == []
    assert entorno.repo.reservas_protocolo == []
    assert entorno.canal_persona.llamadas == []
    # No se crea la segunda instancia de Connect ni el servicio de protocolos.
    assert entorno.flujos_pedidos == [FLUJO_AVISO]


def test_con_el_interruptor_vacio_la_gravedad_sigue_filtrando(
    entorno: Entorno,
) -> None:
    entorno.repo.alertas[ALERT_ID] = _alerta(severity="low")

    desenlace = modulo.avisar_alerta(ALERT_ID)

    assert desenlace is not None
    assert desenlace.resultado is Resultado.NO_GRAVE
    assert entorno.canal_aviso.llamadas == []


def test_con_el_interruptor_vacio_el_sos_va_directo(entorno: Entorno) -> None:
    entorno.repo.alertas[ALERT_ID] = _alerta(rule_id="watch_alarm", tipo_alerta="sos")

    desenlace = modulo.avisar_alerta(ALERT_ID)

    assert desenlace is not None
    assert desenlace.resultado is Resultado.LLAMADA


def test_el_log_con_el_interruptor_vacio_no_cambia(
    entorno: Entorno, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO):
        modulo.avisar_alerta(ALERT_ID)

    registro = next(r for r in caplog.records if r.getMessage() == "aviso_procesado")
    assert registro.resultado == "llamada"  # type: ignore[attr-defined]
    assert not hasattr(registro, "motivo_directo")


# --- Modo protocolo ------------------------------------------------------------


def test_con_p2_activo_la_caida_llama_a_la_persona_con_el_flujo_de_conversacion(
    entorno: Entorno, monkeypatch: pytest.MonkeyPatch
) -> None:
    _activar(monkeypatch, "P2")

    desenlace = modulo.avisar_alerta(ALERT_ID)

    assert desenlace is not None
    assert desenlace.resultado is Resultado.PROTOCOLO_LLAMADA
    assert [d for d, _ in entorno.canal_persona.llamadas] == [MOVIL]
    assert entorno.canal_aviso.llamadas == []
    assert sorted(entorno.flujos_pedidos) == sorted([FLUJO_AVISO, FLUJO_CONVERSACION])


def test_con_p2_activo_el_sos_sigue_directo(
    entorno: Entorno, monkeypatch: pytest.MonkeyPatch
) -> None:
    _activar(monkeypatch, "P2")
    entorno.repo.alertas[ALERT_ID] = _alerta(rule_id="watch_alarm", tipo_alerta="sos")

    desenlace = modulo.avisar_alerta(ALERT_ID)

    assert desenlace is not None
    assert desenlace.resultado is Resultado.LLAMADA
    assert entorno.canal_persona.llamadas == []


def test_el_log_del_modo_protocolo_lleva_el_motivo_del_aviso_directo(
    entorno: Entorno, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    _activar(monkeypatch, "P2")
    entorno.repo.moviles.clear()

    with caplog.at_level(logging.INFO):
        modulo.avisar_alerta(ALERT_ID)

    registro = next(r for r in caplog.records if r.getMessage() == "aviso_procesado")
    assert registro.motivo_directo == "sin_movil"  # type: ignore[attr-defined]
    assert MOVIL not in caplog.text


def test_interruptor_invalido_falla_cerrado_a_aviso_directo(
    entorno: Entorno, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PROTOCOLOS_ACTIVOS", "P9")
    monkeypatch.setenv("CONNECT_FLUJO_CONVERSACION_ID", FLUJO_CONVERSACION)

    desenlace = modulo.avisar_alerta(ALERT_ID)

    assert desenlace is not None
    assert desenlace.resultado is Resultado.LLAMADA
    assert entorno.canal_persona.llamadas == []


def test_sin_flujo_de_conversacion_falla_cerrado_a_aviso_directo(
    entorno: Entorno, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PROTOCOLOS_ACTIVOS", "P2")

    desenlace = modulo.avisar_alerta(ALERT_ID)

    assert desenlace is not None
    assert desenlace.resultado is Resultado.LLAMADA
    assert entorno.canal_persona.llamadas == []


def test_el_interruptor_se_lee_en_cada_peticion(
    entorno: Entorno, monkeypatch: pytest.MonkeyPatch
) -> None:
    _activar(monkeypatch, "P2")
    modulo.avisar_alerta(ALERT_ID)
    monkeypatch.setenv("PROTOCOLOS_ACTIVOS", "")
    entorno.repo.alertas[ALERT_ID] = _alerta(alert_id=ALERT_ID)
    entorno.repo.reservas_protocolo.clear()

    desenlace = modulo.avisar_alerta(ALERT_ID)

    assert desenlace is not None
    assert desenlace.resultado is Resultado.LLAMADA


def test_el_repositorio_sin_modo_protocolo_es_error_de_configuracion(
    entorno: Entorno, monkeypatch: pytest.MonkeyPatch
) -> None:
    _activar(monkeypatch, "P2")
    monkeypatch.setattr(
        AuroraAdapter, "desde_entorno", classmethod(lambda _c, _e: object())
    )
    modulo.limpiar_cache()

    with pytest.raises(ErrorConfiguracion):
        modulo.servicio_alerta()


# --- Misma ruta desde SNS ------------------------------------------------------


def test_sns_usa_el_mismo_interruptor(
    entorno: Entorno, monkeypatch: pytest.MonkeyPatch
) -> None:
    _activar(monkeypatch, "P2")
    evento = {"Records": [{"Sns": {"Message": f'{{"alert_id": "{ALERT_ID}"}}'}}]}

    modulo_sns.handler(evento, _Contexto())

    assert [d for d, _ in entorno.canal_persona.llamadas] == [MOVIL]
    assert entorno.canal_aviso.llamadas == []


def test_sns_con_el_interruptor_vacio_va_directo(entorno: Entorno) -> None:
    evento = {"Records": [{"Sns": {"Message": f'{{"alert_id": "{ALERT_ID}"}}'}}]}

    modulo_sns.handler(evento, _Contexto())

    assert [d for d, _ in entorno.canal_aviso.llamadas] == [FAMILIAR]
    assert entorno.canal_persona.llamadas == []


def test_doble_entrega_de_sns_llama_una_vez_a_la_persona(
    entorno: Entorno, monkeypatch: pytest.MonkeyPatch
) -> None:
    _activar(monkeypatch, "P2")
    evento = {"Records": [{"Sns": {"Message": f'{{"alert_id": "{ALERT_ID}"}}'}}]}

    modulo_sns.handler(evento, _Contexto())
    modulo_sns.handler(evento, _Contexto())

    assert len(entorno.canal_persona.llamadas) == 1
    assert entorno.canal_aviso.llamadas == []


class _Contexto:
    function_name = "vita-dev-callbot-avisar-sns"
    memory_limit_in_mb = 128
    invoked_function_arn = "arn:aws:lambda:eu-west-1:000000000000:function:f"
    aws_request_id = "req-1"


# --- horarios configurables (hotfix 1.0.1, decisión 60) -------------------------


def test_sin_variables_el_servicio_de_protocolos_no_tiene_regla_de_noche(
    entorno: Entorno, monkeypatch: pytest.MonkeyPatch
) -> None:
    _activar(monkeypatch, "P2,P3,P4")
    for variable in ("NOCHE_P3_ACTIVA", "INICIO_NOCHE", "FIN_NOCHE"):
        monkeypatch.delenv(variable, raising=False)

    servicio = modulo.servicio_alerta()

    assert servicio.noche_p3_activa is False
    assert servicio.inicio_noche == time(21, 0)
    assert servicio.fin_noche == time(9, 0)


def test_con_los_valores_de_produccion_la_noche_de_p3_queda_activa(
    entorno: Entorno, monkeypatch: pytest.MonkeyPatch
) -> None:
    _activar(monkeypatch, "P2,P3,P4")
    monkeypatch.setenv("NOCHE_P3_ACTIVA", "true")
    monkeypatch.setenv("INICIO_NOCHE", "21:00")
    monkeypatch.setenv("FIN_NOCHE", "09:00")

    servicio = modulo.servicio_alerta()

    assert servicio.noche_p3_activa is True
    assert servicio.inicio_noche == time(21, 0)
    assert servicio.fin_noche == time(9, 0)


def test_el_servicio_de_protocolos_lee_las_horas_de_la_noche_del_entorno(
    entorno: Entorno, monkeypatch: pytest.MonkeyPatch
) -> None:
    _activar(monkeypatch, "P2,P3,P4")
    monkeypatch.setenv("NOCHE_P3_ACTIVA", "true")
    monkeypatch.setenv("INICIO_NOCHE", "23:00")
    monkeypatch.setenv("FIN_NOCHE", "07:30")

    servicio = modulo.servicio_alerta()

    assert servicio.inicio_noche == time(23, 0)
    assert servicio.fin_noche == time(7, 30)


def test_con_valores_invalidos_el_servicio_respeta_la_noche_de_produccion(
    entorno: Entorno, monkeypatch: pytest.MonkeyPatch
) -> None:
    _activar(monkeypatch, "P2,P3,P4")
    monkeypatch.setenv("NOCHE_P3_ACTIVA", "quizas")
    monkeypatch.setenv("INICIO_NOCHE", "madrugada")
    monkeypatch.setenv("FIN_NOCHE", "25:00")

    servicio = modulo.servicio_alerta()

    assert servicio.noche_p3_activa is True
    assert servicio.inicio_noche == time(21, 0)
    assert servicio.fin_noche == time(9, 0)
