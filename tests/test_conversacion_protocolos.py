"""Extremo a extremo con dobles: del evento de Lex a la respuesta de Lex."""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

import handlers.conversacion as modulo
from core.checkin_guion import TEXTOS, Trato
from core.conversar import ServicioConversacion
from core.conversar_protocolo import MARGEN_ESCALADO_MS
from core.fin_llamada import NivelEscalado
from core.interprete import InterpreteReglas
from core.protocolos.motor import TurnoProtocolo
from core.puertos_checkin import DatosConversacion
from tests.dobles_checkin import ContextoFijo
from tests.dobles_protocolo import (
    Bitacora,
    EscaladorEspia,
    EscaladorQueLanza,
    RegistroConBitacora,
)

RAIZ = Path(__file__).resolve().parent.parent
CALL_ID = "0b6c1f0e-1111-4222-8333-444455556666"
CERRAR = {"type": "Close"}


@dataclass
class ContextoLambda:
    ms: int = 25_000
    function_name: str = "vita-dev-callbot-conversacion"
    memory_limit_in_mb: int = 128
    invoked_function_arn: str = "arn:aws:lambda:eu-central-1:000000000000:function:f"
    aws_request_id: str = "req-1"

    def get_remaining_time_in_millis(self) -> int:
        return self.ms


class Llamada:
    """Una llamada entera: cada turno pasa sus atributos al siguiente."""

    def __init__(
        self,
        proposito: str,
        monkeypatch: pytest.MonkeyPatch,
        escalador: Any = None,
        trato: Trato = Trato.TU,
        ms: int = 25_000,
    ) -> None:
        bitacora = Bitacora()
        self.registro = RegistroConBitacora(bitacora)
        self.escalador = escalador or EscaladorEspia(bitacora)
        self.bitacora = bitacora
        servicio = ServicioConversacion(
            ContextoFijo(DatosConversacion("Marisol", trato, proposito)),
            self.registro,
            InterpreteReglas(),
            escalador=self.escalador,
        )
        monkeypatch.setattr(modulo, "_servicio", lambda: servicio)
        base = json.loads(
            (RAIZ / "events" / "lex-protocolo-inicio.json").read_text(encoding="utf-8")
        )
        base["sessionState"]["sessionAttributes"] = {"call_id": CALL_ID}
        self._evento = base
        self._contexto = ContextoLambda(ms)
        self.respuestas: list[dict[str, Any]] = []

    def decir(self, texto: str) -> dict[str, Any]:
        evento = {**self._evento, "inputTranscript": texto}
        respuesta = modulo.handler(evento, self._contexto)
        atributos = respuesta["sessionState"]["sessionAttributes"]
        self._evento["sessionState"] = {
            **self._evento["sessionState"],
            "sessionAttributes": dict(atributos),
        }
        self.respuestas.append(respuesta)
        return respuesta

    def recorrer(self, *frases: str) -> dict[str, Any]:
        respuesta: dict[str, Any] = {}
        for frase in frases:
            respuesta = self.decir(frase)
        return respuesta

    @property
    def ultimo(self) -> TurnoProtocolo:
        turno = self.registro.turnos[-1][1]
        assert isinstance(turno, TurnoProtocolo)
        return turno

    @property
    def turnos(self) -> list[TurnoProtocolo]:
        return [t for _, t in self.registro.turnos]  # type: ignore[misc]


def _texto(respuesta: dict[str, Any]) -> str:
    return respuesta["messages"][0]["content"]


def _accion(respuesta: dict[str, Any]) -> dict[str, str]:
    return respuesta["sessionState"]["dialogAction"]


# --- P2: las seis salidas ---------------------------------------------------

P2_CAMINOS = [
    # (salida, frases, nivel de escalado o None)
    ("no_fall", ("sí", "no me he caído"), None),
    (
        "fall_ok",
        ("sí", "me he caído", "ya me he levantado", "bien", "no necesito ayuda"),
        None,
    ),
    (
        "fall_help",
        ("sí", "me he caído", "ya me he levantado", "regular", "necesito ayuda"),
        NivelEscalado.FAMILY,
    ),
    (
        "fall_cannot_get_up",
        ("sí", "me he caído", "no puedo levantarme"),
        NivelEscalado.FAMILY_URGENT,
    ),
    (
        "fall_unwell",
        ("sí", "me he caído", "ya me he levantado", "mal"),
        NivelEscalado.FAMILY_URGENT,
    ),
    ("no_response", ("sí", "mmm", "mmm"), NivelEscalado.FAMILY_URGENT),
]


@pytest.mark.parametrize(
    ("codigo", "frases", "nivel"), P2_CAMINOS, ids=[c[0] for c in P2_CAMINOS]
)
def test_p2_recorre_cada_salida_de_lex_a_lex(
    monkeypatch: pytest.MonkeyPatch,
    codigo: str,
    frases: tuple[str, ...],
    nivel: NivelEscalado | None,
) -> None:
    llamada = Llamada("protocol_fall", monkeypatch)

    respuesta = llamada.recorrer(*frases)

    assert _accion(respuesta) == CERRAR
    assert respuesta["sessionState"]["intent"]["state"] == "Fulfilled"
    assert "Hasta luego" in _texto(respuesta)
    assert llamada.ultimo.salida.codigo == codigo
    assert all(a == "ElicitSlot" for a in _acciones_intermedias(llamada))
    assert [e.nivel for e in llamada.escalador.escaladas] == ([nivel] if nivel else [])
    expected_orden = ["guardar"] * len(frases) + (["escalar"] if nivel else [])
    assert llamada.bitacora.eventos == expected_orden


def _acciones_intermedias(llamada: Llamada) -> list[str]:
    return [_accion(r)["type"] for r in llamada.respuestas[:-1]]


def test_p2_las_salidas_urgentes_dicen_el_112(monkeypatch: pytest.MonkeyPatch) -> None:
    for _, frases, nivel in P2_CAMINOS:
        if nivel is NivelEscalado.FAMILY_URGENT:
            llamada = Llamada("protocol_fall", monkeypatch)
            assert "112" in _texto(llamada.recorrer(*frases))


def test_p2_guarda_las_respuestas_y_la_salida(monkeypatch: pytest.MonkeyPatch) -> None:
    llamada = Llamada("protocol_fall", monkeypatch)

    llamada.recorrer("sí", "me he caído", "no puedo levantarme")

    observaciones = [o.indicator_code for t in llamada.turnos for o in t.observaciones]
    assert observaciones == ["caida_confirmada", "puede_levantarse"]
    assert llamada.ultimo.salida.escalado.value == "family_urgent"


def test_p2_la_primera_respuesta_ya_puede_ser_la_caida(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    llamada = Llamada("protocol_fall", monkeypatch)

    respuesta = llamada.decir("sí, me he caído")

    assert "¿Puedes levantarte?" in _texto(respuesta)
    assert _accion(respuesta)["type"] == "ElicitSlot"


# --- P3 y P4: un cierre y un escalado cada uno --------------------------------

P3_CIERRE = ("sí", "estoy bien", "puedo moverme", "no necesito ayuda")
P3_ESCALADO = ("sí", "estoy bien", "no puedo moverme")
P4_CIERRE = ("sí", "todo bien", "sé dónde estoy", "no necesito ayuda")
P4_ESCALADO = ("sí", "todo bien", "no sé dónde estoy")


@pytest.mark.parametrize(
    ("proposito", "frases", "salida"),
    [
        ("protocol_inactivity", P3_CIERRE, "ok"),
        ("protocol_geofence", P4_CIERRE, "expected_ok"),
    ],
)
def test_p3_y_p4_cierran_sin_escalar(
    monkeypatch: pytest.MonkeyPatch,
    proposito: str,
    frases: tuple[str, ...],
    salida: str,
) -> None:
    llamada = Llamada(proposito, monkeypatch)

    respuesta = llamada.recorrer(*frases)

    assert _accion(respuesta) == CERRAR
    assert llamada.ultimo.salida.codigo == salida
    assert llamada.escalador.escaladas == []


@pytest.mark.parametrize(
    ("proposito", "frases", "salida"),
    [
        ("protocol_inactivity", P3_ESCALADO, "cannot_move"),
        ("protocol_geofence", P4_ESCALADO, "disoriented"),
    ],
)
def test_p3_y_p4_escalan_al_final(
    monkeypatch: pytest.MonkeyPatch,
    proposito: str,
    frases: tuple[str, ...],
    salida: str,
) -> None:
    llamada = Llamada(proposito, monkeypatch)

    respuesta = llamada.recorrer(*frases)

    assert _accion(respuesta) == CERRAR
    assert llamada.ultimo.salida.codigo == salida
    (escalada,) = llamada.escalador.escaladas
    assert escalada.proposito == proposito
    assert escalada.nivel is NivelEscalado.FAMILY_URGENT
    assert escalada.codigo_salida.endswith(salida)


# --- Riesgo, autolesión y errores ---------------------------------------------


def test_el_riesgo_absorbido_se_registra_y_la_conversacion_sigue(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    llamada = Llamada("protocol_fall", monkeypatch)

    respuesta = llamada.recorrer("sí", "me he caído")

    assert _accion(respuesta)["type"] == "ElicitSlot"
    turno = llamada.ultimo
    assert turno.riesgo_absorbido is True
    assert turno.senal_riesgo.kind.value == "fall"
    assert llamada.escalador.escaladas == []


def test_un_riesgo_grave_cierra_con_el_112_y_escala(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    llamada = Llamada("protocol_fall", monkeypatch)

    respuesta = llamada.recorrer("sí", "me duele el pecho")

    assert _accion(respuesta) == CERRAR
    assert "112" in _texto(respuesta)
    assert llamada.ultimo.salida.codigo == "fall_unwell"
    assert len(llamada.escalador.escaladas) == 1


def test_una_autolesion_en_un_protocolo_se_guarda_sin_frase(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    llamada = Llamada("protocol_fall", monkeypatch)

    respuesta = llamada.recorrer("sí", "quiero morirme")

    assert "024" in _texto(respuesta)
    turno = llamada.ultimo
    assert turno.senal_riesgo.kind.value == "self_harm"
    # El adaptador de Aurora guarda esta señal solo por tipo (ver su test).
    assert len(llamada.escalador.escaladas) == 1


def test_estado_mezclado_acaba_en_error_escalado(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    llamada = Llamada("protocol_fall", monkeypatch)
    llamada.decir("sí")
    llamada._evento["sessionState"]["sessionAttributes"]["checkin_paso"] = "comida"

    respuesta = llamada.decir("sí")

    assert _accion(respuesta) == CERRAR
    assert llamada.ultimo.salida.codigo == "no_response"
    assert llamada.escalador.escaladas[0].nivel is NivelEscalado.FAMILY_URGENT


def test_estado_ya_terminado_responde_con_close_y_texto(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    llamada = Llamada("protocol_fall", monkeypatch)
    llamada.recorrer("sí", "no me he caído")
    guardados = len(llamada.registro.turnos)

    respuesta = llamada.decir("hola")

    assert _accion(respuesta) == CERRAR
    assert _texto(respuesta) == TEXTOS[Trato.TU].cierre_error
    assert len(llamada.registro.turnos) == guardados


# --- E1 con el handler ----------------------------------------------------------


def test_un_fallo_del_escalador_no_rompe_la_respuesta_a_lex(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    llamada = Llamada("protocol_fall", monkeypatch, escalador=EscaladorQueLanza())

    respuesta = llamada.recorrer("sí", "me he caído", "no puedo levantarme")

    assert _accion(respuesta) == CERRAR
    assert "112" in _texto(respuesta)


def test_con_poco_tiempo_de_lambda_no_se_escala_en_el_handler(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    llamada = Llamada("protocol_fall", monkeypatch, ms=MARGEN_ESCALADO_MS - 1)

    respuesta = llamada.recorrer("sí", "me he caído", "no puedo levantarme")

    assert _accion(respuesta) == CERRAR
    assert llamada.escalador.escaladas == []
    assert llamada.ultimo.salida.codigo == "fall_cannot_get_up"


def test_con_tiempo_suficiente_se_escala_en_el_handler(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    llamada = Llamada("protocol_fall", monkeypatch, ms=MARGEN_ESCALADO_MS)

    llamada.recorrer("sí", "me he caído", "no puedo levantarme")

    assert len(llamada.escalador.escaladas) == 1


@dataclass
class ContextoSinReloj:
    function_name: str = "vita-dev-callbot-conversacion"
    memory_limit_in_mb: int = 128
    invoked_function_arn: str = "arn:aws:lambda:eu-central-1:000000000000:function:f"
    aws_request_id: str = "req-1"


def test_sin_reloj_de_lambda_se_escala(monkeypatch: pytest.MonkeyPatch) -> None:
    llamada = Llamada("protocol_fall", monkeypatch)
    llamada._contexto = ContextoSinReloj()  # type: ignore[assignment]

    llamada.recorrer("sí", "me he caído", "no puedo levantarme")

    assert len(llamada.escalador.escaladas) == 1


def test_un_reloj_que_falla_no_impide_escalar(monkeypatch: pytest.MonkeyPatch) -> None:
    class RelojRoto(ContextoLambda):
        def get_remaining_time_in_millis(self) -> int:
            raise RuntimeError("sin reloj")

    llamada = Llamada("protocol_fall", monkeypatch)
    llamada._contexto = RelojRoto()

    llamada.recorrer("sí", "me he caído", "no puedo levantarme")

    assert len(llamada.escalador.escaladas) == 1


# --- Check-in sin cambios -------------------------------------------------------


def test_el_checkin_sigue_sin_cambios_de_lex_a_lex(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    llamada = Llamada("checkin", monkeypatch, trato=Trato.USTED)

    primera = llamada.decir("")
    segunda = llamada.decir("bien")

    atributos = segunda["sessionState"]["sessionAttributes"]
    assert "Qué bien oírle, Marisol" in _texto(primera)
    assert atributos["checkin_paso"] == "sueno"
    assert not any(k.startswith("protocolo_") for k in atributos)
    assert llamada.escalador.escaladas == []
    assert not isinstance(llamada.registro.turnos[0][1], TurnoProtocolo)


# --- Eventos de ejemplo ---------------------------------------------------------


def test_los_eventos_de_ejemplo_de_protocolo_funcionan_en_memoria(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DEMO_PERSONA_NOMBRE", "Marisol")
    monkeypatch.setenv("DEMO_TRATO", "tu")
    monkeypatch.setenv("DEMO_PROPOSITO", "protocol_fall")
    modulo.limpiar_cache()
    try:
        inicio = json.loads(
            (RAIZ / "events" / "lex-protocolo-inicio.json").read_text(encoding="utf-8")
        )
        turno = json.loads(
            (RAIZ / "events" / "lex-protocolo-turno.json").read_text(encoding="utf-8")
        )

        primera = modulo.handler(inicio, ContextoLambda())
        segunda = modulo.handler(turno, ContextoLambda())
    finally:
        modulo.limpiar_cache()

    assert "¿Puedes levantarte?" in _texto(primera)
    assert primera["sessionState"]["sessionAttributes"]["protocolo_nodo"] == (
        "p2_levantarse"
    )
    assert _accion(segunda) == CERRAR
    assert "112" in _texto(segunda)
