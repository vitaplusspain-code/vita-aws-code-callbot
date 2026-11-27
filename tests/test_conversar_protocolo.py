import logging

import pytest

from core.checkin import EstadoCheckin
from core.checkin_guion import TEXTOS, Paso, Trato
from core.conversar import ServicioConversacion
from core.conversar_protocolo import (
    ACCION_AVISO_FAMILIA,
    ACCION_AVISO_FAMILIA_URGENTE,
    ACCION_MENSAJE_112,
    ACCION_SOLO_REGISTRO,
    MARGEN_ESCALADO_MS,
    accion_de_la_senal,
)
from core.fin_llamada import NivelEscalado, Resultado
from core.interprete import InterpreteReglas
from core.protocolos.catalogo import PROTOCOLOS
from core.protocolos.motor import EstadoProtocolo, TurnoProtocolo
from core.puertos_checkin import DatosConversacion
from core.riesgo import SenalRiesgo, TipoRiesgo
from tests.dobles_checkin import ContextoFijo, ContextoQueLanza, RegistroQueLanza
from tests.dobles_protocolo import (
    Bitacora,
    EscaladorEspia,
    EscaladorQueLanza,
    RegistroConBitacora,
)

CALL_ID = "0b6c1f0e-1111-4222-8333-444455556666"
CONTACTO = "5f0a9c2e-7777-4888-9999-aaaabbbbcccc"
P2 = PROTOCOLOS["protocol_fall"]
P3 = PROTOCOLOS["protocol_inactivity"]
DATOS_P2 = DatosConversacion("Marisol", Trato.TU, "protocol_fall")
DATOS_CHECKIN = DatosConversacion("Marisol", Trato.USTED)
ESTADO_P2 = EstadoProtocolo(P2.version, "p2_levantarse").a_atributos()
CIERRE_ERROR = TEXTOS[Trato.TU].cierre_error


@pytest.fixture(autouse=True)
def _logs_del_core_hacia_caplog(monkeypatch: pytest.MonkeyPatch) -> None:
    nucleo = logging.getLogger("core")
    monkeypatch.setattr(nucleo, "handlers", [])
    monkeypatch.setattr(nucleo, "propagate", True)


def _montar(datos=DATOS_P2, escalador=None, registro=None, contexto=None):
    bitacora = Bitacora()
    registro = registro or RegistroConBitacora(bitacora)
    escalador = escalador or EscaladorEspia(bitacora)
    servicio = ServicioConversacion(
        contexto or ContextoFijo(datos),
        registro,
        InterpreteReglas(),
        escalador=escalador,
    )
    return servicio, registro, escalador, bitacora


# --- Desvío por propósito ----------------------------------------------------


def test_un_proposito_de_protocolo_delega_en_el_protocolo() -> None:
    servicio, registro, _, _ = _montar()

    turno = servicio.responder(CALL_ID, CONTACTO, {}, "sí, me he caído")

    assert isinstance(turno, TurnoProtocolo)
    assert "¿Puedes levantarte?" in turno.texto_a_decir
    assert turno.estado.version == P2.version
    assert registro.turnos == [(CALL_ID, turno)]
    assert registro.contactos == [CONTACTO]


def test_el_checkin_sigue_igual_con_proposito_checkin() -> None:
    servicio, registro, escalador, _ = _montar(DATOS_CHECKIN)

    turno = servicio.responder(CALL_ID, CONTACTO, {}, "")

    assert not isinstance(turno, TurnoProtocolo)
    assert turno.estado.paso is Paso.ANIMO_HOY
    assert "Qué bien oírle, Marisol" in turno.texto_a_decir
    assert registro.turnos == [(CALL_ID, turno)]
    assert escalador.escaladas == []


def test_el_checkin_avanza_igual_y_nunca_escala() -> None:
    servicio, _, escalador, _ = _montar(DATOS_CHECKIN)

    turno = servicio.responder(
        CALL_ID, CONTACTO, EstadoCheckin(Paso.COMIDA).a_atributos(), "me he caído"
    )

    assert turno.terminado
    assert "112" in turno.texto_a_decir
    assert escalador.escaladas == []


def test_proposito_desconocido_cierra_con_error_sin_protocolo() -> None:
    datos = DatosConversacion("Marisol", Trato.TU, "alert_notice")
    servicio, _, escalador, _ = _montar(datos)

    turno = servicio.responder(CALL_ID, CONTACTO, {}, "")

    assert turno.texto_a_decir == CIERRE_ERROR
    assert escalador.escaladas == []


def test_proposito_de_protocolo_sin_guion_cierra_con_error() -> None:
    datos = DatosConversacion("Marisol", Trato.TU, "protocol_watch")
    servicio, _, _, _ = _montar(datos)

    turno = servicio.responder(CALL_ID, CONTACTO, {}, "")

    assert turno.texto_a_decir == CIERRE_ERROR


# --- El propósito de la base manda, no los atributos --------------------------


def test_checkin_con_estado_de_protocolo_se_rechaza() -> None:
    servicio, registro, _, _ = _montar(DATOS_CHECKIN)

    turno = servicio.responder(CALL_ID, CONTACTO, ESTADO_P2, "")

    assert turno.terminado
    assert turno.texto_a_decir == TEXTOS[Trato.USTED].cierre_error
    assert len(registro.turnos) == 1


def test_checkin_con_estado_mezclado_atiende_el_riesgo() -> None:
    atributos = {**ESTADO_P2, **EstadoCheckin(Paso.COMIDA).a_atributos()}
    servicio, _, _, _ = _montar(DATOS_CHECKIN)

    turno = servicio.responder(CALL_ID, CONTACTO, atributos, "me duele el pecho")

    assert "112" in turno.texto_a_decir
    assert turno.senal_riesgo is not None


def test_protocolo_con_claves_de_checkin_va_a_la_salida_de_error() -> None:
    atributos = {**ESTADO_P2, **EstadoCheckin(Paso.COMIDA).a_atributos()}
    servicio, registro, escalador, _ = _montar()

    turno = servicio.responder(CALL_ID, CONTACTO, atributos, "sí")

    assert turno.salida is not None
    assert turno.salida.codigo == P2.salida_error
    assert registro.turnos[0][1].salida.codigo == P2.salida_error
    assert escalador.escaladas[0].nivel is NivelEscalado.FAMILY_URGENT


def test_protocolo_solo_con_claves_de_checkin_tambien_se_rechaza() -> None:
    servicio, _, _, _ = _montar()

    turno = servicio.responder(
        CALL_ID, CONTACTO, EstadoCheckin(Paso.COMIDA).a_atributos(), "sí"
    )

    assert turno.salida.codigo == P2.salida_error


def test_version_de_otro_protocolo_no_casa_con_el_proposito() -> None:
    estado_p3 = EstadoProtocolo(P3.version, "p3_bien").a_atributos()
    servicio, _, escalador, _ = _montar()

    turno = servicio.responder(CALL_ID, CONTACTO, estado_p3, "estoy bien")

    assert turno.salida.codigo == P2.salida_error
    assert len(escalador.escaladas) == 1


def test_estado_mezclado_atiende_antes_el_riesgo() -> None:
    atributos = {**ESTADO_P2, **EstadoCheckin(Paso.COMIDA).a_atributos()}
    servicio, _, _, _ = _montar()

    turno = servicio.responder(CALL_ID, CONTACTO, atributos, "me duele el pecho")

    assert turno.salida.codigo == P2.salida_riesgo
    assert turno.senal_riesgo.kind is TipoRiesgo.CHEST_PAIN


def test_estado_roto_va_a_error() -> None:
    roto = {"protocolo_version": P2.version, "protocolo_nodo": "inventado"}
    servicio, _, _, _ = _montar()

    turno = servicio.responder(CALL_ID, CONTACTO, roto, "sí")

    assert turno.salida.codigo == P2.salida_error


# --- Escalado en el turno final (E1) ------------------------------------------


def test_salida_que_escala_guarda_primero_y_escala_despues() -> None:
    servicio, registro, escalador, bitacora = _montar()

    turno = servicio.responder(CALL_ID, CONTACTO, ESTADO_P2, "no puedo levantarme")

    assert bitacora.eventos == ["guardar", "escalar"]
    (escalada,) = escalador.escaladas
    assert escalada.call_id == CALL_ID
    assert escalada.proposito == "protocol_fall"
    assert escalada.resultado is Resultado.ANSWERED
    assert escalada.sin_conversacion is False
    assert escalada.nivel is NivelEscalado.FAMILY_URGENT
    assert escalada.codigo_salida == turno.salida.codigo
    assert escalada.codigo_salida == "fall_cannot_get_up"
    assert escalada.codigo_texto_familiar == "p2_fall_cannot_get_up"
    assert registro.turnos[0][1] is turno


def test_salida_de_familia_escala_con_nivel_family() -> None:
    estado = EstadoProtocolo(P2.version, "p2_ayuda").a_atributos()
    servicio, _, escalador, _ = _montar()

    servicio.responder(CALL_ID, CONTACTO, estado, "necesito ayuda")

    assert escalador.escaladas[0].nivel is NivelEscalado.FAMILY


def test_salida_sin_escalado_no_llama_al_escalador() -> None:
    servicio, _, escalador, _ = _montar()
    estado = EstadoProtocolo(P2.version, "p2_caido").a_atributos()

    turno = servicio.responder(CALL_ID, CONTACTO, estado, "no me he caído")

    assert turno.salida.codigo == "no_fall"
    assert escalador.escaladas == []


def test_un_turno_intermedio_no_escala() -> None:
    servicio, _, escalador, _ = _montar()

    servicio.responder(CALL_ID, CONTACTO, {}, "sí")

    assert escalador.escaladas == []


def test_fallo_del_escalador_no_rompe_la_respuesta(
    caplog: pytest.LogCaptureFixture,
) -> None:
    servicio, registro, _, _ = _montar(escalador=EscaladorQueLanza())

    with caplog.at_level(logging.ERROR):
        turno = servicio.responder(CALL_ID, CONTACTO, ESTADO_P2, "no puedo levantarme")

    assert turno.terminado
    assert len(registro.turnos) == 1
    assert "escalado_fallido" in caplog.text
    assert "Connect caído" not in caplog.text
    assert "Marisol" not in caplog.text


@pytest.mark.parametrize(
    ("ms", "escala"),
    [
        (0, False),
        (MARGEN_ESCALADO_MS - 1, False),
        (MARGEN_ESCALADO_MS, True),
        (25_000, True),
        (None, True),
    ],
)
def test_presupuesto_de_tiempo(
    ms: int | None, escala: bool, caplog: pytest.LogCaptureFixture
) -> None:
    servicio, registro, escalador, _ = _montar()

    with caplog.at_level(logging.WARNING):
        servicio.responder(
            CALL_ID, CONTACTO, ESTADO_P2, "no puedo levantarme", ms_restantes=ms
        )

    assert bool(escalador.escaladas) is escala
    assert len(registro.turnos) == 1  # se guarda siempre
    assert ("escalado_diferido" in caplog.text) is (not escala)


def test_el_margen_es_de_12_segundos() -> None:
    assert MARGEN_ESCALADO_MS == 12_000


def test_si_falla_el_registro_se_escala_igualmente(
    caplog: pytest.LogCaptureFixture,
) -> None:
    servicio, _, escalador, _ = _montar(registro=RegistroQueLanza())

    with caplog.at_level(logging.ERROR):
        turno = servicio.responder(CALL_ID, CONTACTO, ESTADO_P2, "no puedo levantarme")

    assert turno.terminado
    assert len(escalador.escaladas) == 1
    assert "registro_fallido" in caplog.text


def test_riesgo_no_guardado_deja_la_alarma_sin_datos(
    caplog: pytest.LogCaptureFixture,
) -> None:
    servicio, _, _, _ = _montar(registro=RegistroQueLanza())

    with caplog.at_level(logging.ERROR):
        servicio.responder(CALL_ID, CONTACTO, ESTADO_P2, "me duele el pecho")

    assert "riesgo_no_registrado" in caplog.text
    assert "pecho" not in caplog.text


def test_sin_contexto_solo_se_atiende_el_riesgo() -> None:
    servicio, _, escalador, _ = _montar(contexto=ContextoQueLanza())

    turno = servicio.responder(CALL_ID, CONTACTO, ESTADO_P2, "me duele el pecho")

    assert "112" in turno.texto_a_decir
    assert escalador.escaladas == []


# --- Estado ya terminado ------------------------------------------------------


def test_protocolo_terminado_responde_con_cierre_sin_guardar_ni_escalar() -> None:
    terminado = EstadoProtocolo(P2.version, "fin").a_atributos()
    servicio, registro, escalador, _ = _montar()

    turno = servicio.responder(CALL_ID, CONTACTO, terminado, "hola")

    assert turno.terminado
    assert turno.texto_a_decir == CIERRE_ERROR
    assert registro.turnos == []
    assert escalador.escaladas == []


def test_protocolo_terminado_con_riesgo_atiende_el_riesgo() -> None:
    terminado = EstadoProtocolo(P2.version, "fin").a_atributos()
    servicio, _, _, _ = _montar()

    turno = servicio.responder(CALL_ID, CONTACTO, terminado, "me duele el pecho")

    assert "112" in turno.texto_a_decir


# --- action_taken ---------------------------------------------------------------


def _turno(codigo: str | None, absorbido: bool, kind: TipoRiesgo) -> TurnoProtocolo:
    salida = P2.salida(codigo) if codigo else None
    return TurnoProtocolo(
        estado=EstadoProtocolo(P2.version, "fin" if salida else "p2_ayuda"),
        texto_a_decir="x",
        senal_riesgo=SenalRiesgo(kind, "frase"),
        salida=salida,
        riesgo_absorbido=absorbido,
    )


@pytest.mark.parametrize(
    ("codigo", "absorbido", "kind", "esperada"),
    [
        (None, True, TipoRiesgo.FALL, ACCION_SOLO_REGISTRO),
        ("fall_help", True, TipoRiesgo.OTHER, ACCION_AVISO_FAMILIA),
        ("fall_cannot_get_up", True, TipoRiesgo.FALL, ACCION_AVISO_FAMILIA_URGENTE),
        ("fall_ok", True, TipoRiesgo.OTHER, ACCION_SOLO_REGISTRO),
        ("fall_unwell", False, TipoRiesgo.CHEST_PAIN, ACCION_AVISO_FAMILIA_URGENTE),
        ("no_fall", False, TipoRiesgo.OTHER, ACCION_MENSAJE_112),
    ],
)
def test_accion_de_la_senal(
    codigo: str | None, absorbido: bool, kind: TipoRiesgo, esperada: str
) -> None:
    assert accion_de_la_senal(_turno(codigo, absorbido, kind)) == esperada
