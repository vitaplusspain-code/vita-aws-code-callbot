"""Core del fin de llamada: qué resultado tuvo una llamada que Connect cerró."""

import logging
from typing import Any

import pytest

from core.errores import EventoInvalido, PropositoDesconocido
from core.fin_llamada import (
    CODIGO_SIN_RESPUESTA,
    PROPOSITOS_PROTOCOLO,
    CierreLlamada,
    Escalada,
    Escalador,
    EscaladorRegistro,
    EstadoFin,
    FinContacto,
    NivelEscalado,
    RepositorioFinLlamada,
    Resultado,
    ServicioFinLlamada,
    decidir_resultado,
    parsear_evento,
)
from core.protocolos.catalogo import PROTOCOLOS as PROTOCOLOS_CATALOGO
from core.protocolos.modelo import Escalado, Salida

CONTACTO = "11111111-2222-3333-4444-555555555555"
CALL_ID = "44444444-4444-4444-4444-444444444444"
CONECTADO = "2026-11-27T10:00:05.000Z"
FIN = "2026-11-27T10:01:00.000Z"


def _evento(**detalle: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "eventType": "DISCONNECTED",
        "contactId": CONTACTO,
        "channel": "VOICE",
        "initiationMethod": "API",
        "initiationTimestamp": "2026-11-27T10:00:00.000Z",
        "disconnectTimestamp": FIN,
    }
    base.update(detalle)
    return {
        "source": "aws.connect",
        "detail-type": "Connect Customer Contact Event",
        "detail": base,
    }


# --- parsear_evento ----------------------------------------------------------


def test_evento_sin_conectar_es_un_fin_sin_conexion() -> None:
    fin = parsear_evento(_evento())

    assert fin == FinContacto(CONTACTO, False, None, FIN)


def test_evento_conectado_guarda_la_conexion() -> None:
    fin = parsear_evento(_evento(connectedToSystemTimestamp=CONECTADO))

    assert fin is not None
    assert fin.conectado is True


def test_motivo_se_lee_si_viene_y_se_pone_en_mayusculas() -> None:
    fin = parsear_evento(_evento(disconnectReason="telecom_busy"))

    assert fin is not None
    assert fin.motivo == "TELECOM_BUSY"


@pytest.mark.parametrize("metodo", ["API", "OUTBOUND", "api"])
def test_acepta_llamadas_salientes(metodo: str) -> None:
    assert parsear_evento(_evento(initiationMethod=metodo)) is not None


@pytest.mark.parametrize("metodo", ["INBOUND", "TRANSFER", "CALLBACK"])
def test_ignora_llamadas_que_no_son_salientes(metodo: str) -> None:
    assert parsear_evento(_evento(initiationMethod=metodo)) is None


@pytest.mark.parametrize("tipo", ["INITIATED", "CONNECTED_TO_SYSTEM", "COMPLETED"])
def test_ignora_eventos_que_no_son_de_desconexion(tipo: str) -> None:
    assert parsear_evento(_evento(eventType=tipo)) is None


@pytest.mark.parametrize("canal", ["CHAT", "TASK", "EMAIL"])
def test_ignora_otros_canales(canal: str) -> None:
    assert parsear_evento(_evento(channel=canal)) is None


def test_el_canal_se_compara_sin_distinguir_mayusculas() -> None:
    # La doc de AWS muestra «Voice» en el ejemplo de DISCONNECTED.
    assert parsear_evento(_evento(channel="Voice")) is not None


@pytest.mark.parametrize(
    "evento",
    [None, "texto", [], {}, {"detail": None}, {"detail": "x"}],
)
def test_evento_sin_detalle_valido_se_rechaza(evento: Any) -> None:
    with pytest.raises(EventoInvalido):
        parsear_evento(evento)


@pytest.mark.parametrize("contacto", [None, "", 5, "no-es-uuid", "x" * 300, " "])
def test_contacto_invalido_se_rechaza(contacto: Any) -> None:
    evento = _evento(contactId=contacto)

    with pytest.raises(EventoInvalido):
        parsear_evento(evento)


def test_el_error_no_refleja_el_contenido_del_evento() -> None:
    evento = _evento(contactId="secreto-que-no-debe-salir")

    with pytest.raises(EventoInvalido) as error:
        parsear_evento(evento)

    assert "secreto" not in str(error.value)


def test_fin_con_fecha_mal_formada_se_descarta_sin_fallar() -> None:
    fin = parsear_evento(_evento(disconnectTimestamp="ayer por la tarde"))

    assert fin is not None
    assert fin.fin is None


def test_fin_sin_fecha_queda_vacio() -> None:
    evento = _evento()
    del evento["detail"]["disconnectTimestamp"]

    fin = parsear_evento(evento)

    assert fin is not None
    assert fin.fin is None


@pytest.mark.parametrize("motivo", [7, "A" * 200, "con espacios", "", None])
def test_motivo_que_no_es_un_codigo_se_descarta(motivo: Any) -> None:
    fin = parsear_evento(_evento(disconnectReason=motivo))

    assert fin is not None
    assert fin.motivo is None


# --- decidir_resultado -------------------------------------------------------


def _fin(conectado: bool, motivo: str | None = None) -> FinContacto:
    return FinContacto(CONTACTO, conectado, motivo, FIN)


def test_sin_conexion_ni_motivo_es_no_contesta() -> None:
    assert decidir_resultado(_fin(False)) is Resultado.NO_ANSWER


def test_con_conexion_y_sin_motivo_es_contestada() -> None:
    assert decidir_resultado(_fin(True)) is Resultado.ANSWERED


@pytest.mark.parametrize("conectado", [True, False])
@pytest.mark.parametrize(
    ("motivo", "esperado"),
    [
        ("TELECOM_BUSY", Resultado.BUSY),
        ("TELECOM_UNANSWERED", Resultado.NO_ANSWER),
        ("TELECOM_TIMEOUT", Resultado.NO_ANSWER),
        ("TELECOM_ORIGINATOR_CANCEL", Resultado.NO_ANSWER),
        ("TELECOM_NUMBER_INVALID", Resultado.FAILED),
        ("TELECOM_POTENTIAL_BLOCKING", Resultado.FAILED),
        ("TELECOM_PROBLEM", Resultado.FAILED),
        ("OUTBOUND_ATTEMPT_FAILED", Resultado.FAILED),
        ("OUTBOUND_RESOURCE_ERROR", Resultado.FAILED),
        ("OUTBOUND_DESTINATION_ENDPOINT_ERROR", Resultado.FAILED),
        ("EXPIRED", Resultado.FAILED),
    ],
)
def test_motivo_de_red_manda_sobre_la_conexion(
    conectado: bool, motivo: str, esperado: Resultado
) -> None:
    assert decidir_resultado(_fin(conectado, motivo)) is esperado


@pytest.mark.parametrize(
    "motivo",
    [
        "CUSTOMER_DISCONNECT",
        "THIRD_PARTY_DISCONNECT",
        "CONTACT_FLOW_DISCONNECT",
        "AGENT_DISCONNECT",
        "OTHER",
        "RARO",
    ],
)
def test_motivo_de_conexion_o_desconocido_decide_la_conexion(motivo: str) -> None:
    assert decidir_resultado(_fin(True, motivo)) is Resultado.ANSWERED
    # Sin conexión no se puede dar por contestada, diga lo que diga el motivo.
    assert decidir_resultado(_fin(False, motivo)) is Resultado.NO_ANSWER


def test_los_resultados_coinciden_con_el_check_de_la_base() -> None:
    assert {r.value for r in Resultado} == {
        "answered",
        "no_answer",
        "busy",
        "failed",
    }


# --- Servicio ----------------------------------------------------------------


class RepositorioFalso:
    def __init__(
        self,
        cierre: CierreLlamada | None = None,
        pendiente: CierreLlamada | None = None,
    ) -> None:
        self.cierre = cierre
        self.por_escalar = pendiente
        self.llamadas: list[tuple[str, Resultado, str | None]] = []
        self.consultas_pendiente: list[str] = []
        self.proposito_desconocido = False

    def pendiente_escalado(self, contacto_id: str) -> CierreLlamada | None:
        self.consultas_pendiente.append(contacto_id)
        return self.por_escalar

    def cerrar(
        self, contacto_id: str, resultado: Resultado, fin: str | None
    ) -> CierreLlamada | None:
        self.llamadas.append((contacto_id, resultado, fin))
        if self.proposito_desconocido:
            raise PropositoDesconocido("x")
        return self.cierre


class EscaladorFalso:
    def __init__(self) -> None:
        self.escaladas: list[Escalada] = []

    def escalar(self, escalada: Escalada) -> None:
        self.escaladas.append(escalada)


def _servicio(
    cierre: CierreLlamada | None,
    pendiente: CierreLlamada | None = None,
    instancia_arn: str | None = None,
) -> tuple[ServicioFinLlamada, RepositorioFalso, EscaladorFalso]:
    repo, esc = RepositorioFalso(cierre, pendiente), EscaladorFalso()
    return ServicioFinLlamada(repo, esc, instancia_arn), repo, esc


def test_los_dobles_cumplen_los_puertos() -> None:
    assert isinstance(RepositorioFalso(), RepositorioFinLlamada)
    assert isinstance(EscaladorFalso(), Escalador)
    assert isinstance(EscaladorRegistro(), Escalador)


def test_no_contesta_cierra_y_escala() -> None:
    servicio, repo, esc = _servicio(CierreLlamada(CALL_ID, "checkin", True))

    estado = servicio.procesar(_evento())

    assert estado is EstadoFin.CERRADA
    assert repo.llamadas == [(CONTACTO, Resultado.NO_ANSWER, FIN)]
    assert esc.escaladas == [
        Escalada(
            CALL_ID,
            "checkin",
            Resultado.NO_ANSWER,
            sin_conversacion=True,
            nivel=NivelEscalado.FAMILY,
            codigo_salida="no_response",
            desde_fin_llamada=True,
        )
    ]


def test_ocupado_escala_tambien_en_un_aviso_a_familiar() -> None:
    servicio, _, esc = _servicio(CierreLlamada(CALL_ID, "alert_notice", False))

    servicio.procesar(_evento(disconnectReason="TELECOM_BUSY"))

    assert [e.resultado for e in esc.escaladas] == [Resultado.BUSY]


def test_fallo_de_red_escala() -> None:
    servicio, _, esc = _servicio(CierreLlamada(CALL_ID, "checkin", True))

    servicio.procesar(_evento(disconnectReason="TELECOM_PROBLEM"))

    assert [e.resultado for e in esc.escaladas] == [Resultado.FAILED]


def test_contestada_con_conversacion_no_escala() -> None:
    servicio, repo, esc = _servicio(CierreLlamada(CALL_ID, "checkin", False))

    estado = servicio.procesar(_evento(connectedToSystemTimestamp=CONECTADO))

    assert estado is EstadoFin.CERRADA
    assert repo.llamadas[0][1] is Resultado.ANSWERED
    assert esc.escaladas == []


def test_contestada_y_colgada_sin_hablar_escala_en_el_checkin() -> None:
    servicio, _, esc = _servicio(CierreLlamada(CALL_ID, "checkin", True))

    servicio.procesar(_evento(connectedToSystemTimestamp=CONECTADO))

    assert esc.escaladas == [
        Escalada(
            CALL_ID,
            "checkin",
            Resultado.ANSWERED,
            sin_conversacion=True,
            nivel=NivelEscalado.FAMILY,
            codigo_salida="no_response",
            desde_fin_llamada=True,
        )
    ]


def test_contestada_en_aviso_a_familiar_sin_marca_de_conversacion_no_escala() -> None:
    # Nadie escribe `answered_at` en los avisos: no vale como señal.
    servicio, _, esc = _servicio(CierreLlamada(CALL_ID, "alert_notice", True))

    servicio.procesar(_evento(connectedToSystemTimestamp=CONECTADO))

    assert esc.escaladas == []


def test_llamada_ya_cerrada_o_ajena_no_escala_ni_duplica() -> None:
    servicio, repo, esc = _servicio(None)

    estado = servicio.procesar(_evento())

    assert estado is EstadoFin.SIN_CAMBIOS
    assert len(repo.llamadas) == 1
    assert esc.escaladas == []


@pytest.mark.parametrize(
    "evento", [_evento(eventType="COMPLETED"), _evento(initiationMethod="INBOUND")]
)
def test_evento_ajeno_no_toca_la_base(evento: dict[str, Any]) -> None:
    servicio, repo, esc = _servicio(CierreLlamada(CALL_ID, "checkin", True))

    assert servicio.procesar(evento) is EstadoFin.IGNORADO
    assert repo.llamadas == []
    assert esc.escaladas == []


def test_el_escalador_por_defecto_solo_registra_sin_datos_personales(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)

    EscaladorRegistro().escalar(
        Escalada(CALL_ID, "checkin", Resultado.NO_ANSWER, sin_conversacion=True)
    )

    assert "escalada_pendiente" in caplog.text
    registro = caplog.records[0]
    assert registro.resultado == "no_answer"  # type: ignore[attr-defined]
    assert CALL_ID not in caplog.text
    assert not hasattr(registro, "call_id")


# --- Protocolos, escalado pendiente, instancia --------------------------------

PROTOCOLOS = sorted(PROPOSITOS_PROTOCOLO)
ARN = (
    "arn:aws:connect:eu-central-1:000000000000:instance/"
    "12345678-1234-1234-1234-123456789012"
)
OTRO_ARN = ARN.replace("12345678", "00000000")


def test_hay_cuatro_propositos_de_protocolo() -> None:
    assert PROPOSITOS_PROTOCOLO == {
        "protocol_fall",
        "protocol_inactivity",
        "protocol_geofence",
        "protocol_watch",
    }


@pytest.mark.parametrize("proposito", PROTOCOLOS)
@pytest.mark.parametrize(
    "detalle",
    [
        {},
        {"connectedToSystemTimestamp": CONECTADO},
        {"disconnectReason": "TELECOM_BUSY"},
    ],
)
def test_protocolo_sin_salida_escala_siempre_como_urgente(
    proposito: str, detalle: dict[str, Any]
) -> None:
    servicio, _, esc = _servicio(CierreLlamada(CALL_ID, proposito, False, None))

    estado = servicio.procesar(_evento(**detalle))

    assert estado is EstadoFin.CERRADA
    assert len(esc.escaladas) == 1
    assert esc.escaladas[0].nivel is NivelEscalado.FAMILY_URGENT
    assert esc.escaladas[0].codigo_salida == "no_response"


SALIDAS_DEL_CATALOGO = [
    (proposito, salida)
    for proposito, protocolo in PROTOCOLOS_CATALOGO.items()
    for salida in protocolo.salidas
]
NIVELES = {
    Escalado.FAMILY: NivelEscalado.FAMILY,
    Escalado.FAMILY_URGENT: NivelEscalado.FAMILY_URGENT,
}


@pytest.mark.parametrize(
    ("proposito", "salida"),
    [par for par in SALIDAS_DEL_CATALOGO if par[1].escalado is Escalado.NONE],
)
def test_salida_sin_escalado_no_escala(proposito: str, salida: Salida) -> None:
    cierre = CierreLlamada(CALL_ID, proposito, False, salida.codigo)
    servicio, _, esc = _servicio(cierre)

    servicio.procesar(_evento(connectedToSystemTimestamp=CONECTADO))

    assert esc.escaladas == []


@pytest.mark.parametrize(
    ("proposito", "salida"),
    [par for par in SALIDAS_DEL_CATALOGO if par[1].escalado is not Escalado.NONE],
)
def test_salida_que_escala_y_no_se_hizo_en_e1_escala_con_su_nivel_y_texto(
    proposito: str, salida: Salida
) -> None:
    """E1 falló o se difirió: E2 recoge el aviso con lo que dice el catálogo."""
    cierre = CierreLlamada(CALL_ID, proposito, False, salida.codigo)
    servicio, _, esc = _servicio(cierre)

    servicio.procesar(_evento(connectedToSystemTimestamp=CONECTADO))

    assert len(esc.escaladas) == 1
    escalada = esc.escaladas[0]
    assert escalada.nivel is NIVELES[salida.escalado]
    assert escalada.codigo_salida == salida.codigo
    assert escalada.codigo_texto_familiar == salida.codigo_texto_familiar
    assert escalada.desde_fin_llamada is True


def test_salida_que_escala_se_recoge_tambien_en_la_reevaluacion() -> None:
    pendiente = CierreLlamada(CALL_ID, "protocol_fall", False, "fall_unwell")
    servicio, _, esc = _servicio(None, pendiente)

    assert servicio.procesar(_evento()) is EstadoFin.REESCALADA
    assert [e.codigo_salida for e in esc.escaladas] == ["fall_unwell"]


@pytest.mark.parametrize("proposito", PROTOCOLOS)
def test_salida_desconocida_escala_como_urgente_sin_datos_en_el_log(
    proposito: str, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.WARNING)
    cierre = CierreLlamada(CALL_ID, proposito, False, "salida_inventada")
    servicio, _, esc = _servicio(cierre)

    servicio.procesar(_evento(connectedToSystemTimestamp=CONECTADO))

    assert len(esc.escaladas) == 1
    assert esc.escaladas[0].nivel is NivelEscalado.FAMILY_URGENT
    assert esc.escaladas[0].codigo_salida == CODIGO_SIN_RESPUESTA
    assert esc.escaladas[0].codigo_texto_familiar is None
    assert "fin_llamada_salida_desconocida" in caplog.text
    assert "salida_inventada" not in caplog.text
    assert CALL_ID not in caplog.text


def test_sin_salida_marca_la_escalada_como_del_fin_de_llamada() -> None:
    servicio, _, esc = _servicio(CierreLlamada(CALL_ID, "protocol_fall", False, None))

    servicio.procesar(_evento())

    assert esc.escaladas[0].desde_fin_llamada is True


def test_proposito_desconocido_se_ignora_sin_relanzar(
    caplog: pytest.LogCaptureFixture,
) -> None:
    servicio, repo, esc = _servicio(None)
    repo.proposito_desconocido = True
    caplog.set_level(logging.WARNING)

    estado = servicio.procesar(_evento())

    assert estado is EstadoFin.IGNORADO
    assert esc.escaladas == []
    assert "fin_llamada_proposito_desconocido" in caplog.text
    assert CONTACTO not in caplog.text


def test_evento_repetido_reevalua_el_escalado_pendiente() -> None:
    pendiente = CierreLlamada(CALL_ID, "protocol_fall", False, None)
    servicio, repo, esc = _servicio(None, pendiente)

    estado = servicio.procesar(_evento())

    assert estado is EstadoFin.REESCALADA
    assert repo.consultas_pendiente == [CONTACTO]
    assert [e.nivel for e in esc.escaladas] == [NivelEscalado.FAMILY_URGENT]


def test_reintento_tras_fallar_el_escalador_acaba_escalando() -> None:
    cierre = CierreLlamada(CALL_ID, "protocol_fall", False, None)
    repo, esc = RepositorioFalso(cierre, None), EscaladorFalso()
    servicio = ServicioFinLlamada(repo, esc)
    guardar = esc.escalar
    esc.escalar = lambda _: (_ for _ in ()).throw(RuntimeError("cae"))  # type: ignore[method-assign]

    with pytest.raises(RuntimeError):
        servicio.procesar(_evento())

    # La llamada ya está cerrada: el reintento no la cierra, pero sigue pendiente.
    repo.cierre, repo.por_escalar = None, cierre
    esc.escalar = guardar  # type: ignore[method-assign]
    assert servicio.procesar(_evento()) is EstadoFin.REESCALADA
    assert len(esc.escaladas) == 1


def test_evento_repetido_sin_nada_pendiente_no_hace_nada() -> None:
    servicio, repo, esc = _servicio(None, None)

    assert servicio.procesar(_evento()) is EstadoFin.SIN_CAMBIOS
    assert repo.consultas_pendiente == [CONTACTO]
    assert esc.escaladas == []


def test_pendiente_de_checkin_sin_conversacion_escala_como_familia() -> None:
    pendiente = CierreLlamada(CALL_ID, "checkin", True)
    servicio, _, esc = _servicio(None, pendiente)

    servicio.procesar(_evento())

    assert [e.nivel for e in esc.escaladas] == [NivelEscalado.FAMILY]


def test_pendiente_de_checkin_con_conversacion_no_escala() -> None:
    pendiente = CierreLlamada(CALL_ID, "checkin", False)
    servicio, _, esc = _servicio(None, pendiente)

    servicio.procesar(_evento(connectedToSystemTimestamp=CONECTADO))

    assert esc.escaladas == []


def test_el_nivel_de_escalado_son_los_de_la_base() -> None:
    assert {n.value for n in NivelEscalado} == {"family", "family_urgent"}


def test_evento_de_otra_instancia_se_ignora() -> None:
    servicio, repo, _ = _servicio(CierreLlamada(CALL_ID, "checkin", True), None, ARN)

    estado = servicio.procesar(_evento(instanceArn=OTRO_ARN))

    assert estado is EstadoFin.IGNORADO
    assert repo.llamadas == []


def test_evento_sin_instancia_con_instancia_esperada_se_ignora() -> None:
    servicio, repo, _ = _servicio(CierreLlamada(CALL_ID, "checkin", True), None, ARN)

    assert servicio.procesar(_evento()) is EstadoFin.IGNORADO
    assert repo.llamadas == []


def test_evento_de_la_instancia_esperada_se_procesa() -> None:
    servicio, repo, _ = _servicio(CierreLlamada(CALL_ID, "checkin", True), None, ARN)

    assert servicio.procesar(_evento(instanceArn=ARN)) is EstadoFin.CERRADA
    assert len(repo.llamadas) == 1


def test_sin_instancia_esperada_no_se_comprueba() -> None:
    assert parsear_evento(_evento(instanceArn="lo-que-sea")) is not None
