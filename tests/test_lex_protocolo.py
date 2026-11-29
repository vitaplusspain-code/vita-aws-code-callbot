import pytest

from adapters.conversacion_en_memoria import ContextoEnMemoria
from adapters.lex import TIEMPOS_VOZ, construir_respuesta
from core.checkin import Turno
from core.checkin_guion import TEXTOS, Trato
from core.errores import ErrorConfiguracion
from core.protocolos.catalogo import PROTOCOLOS
from core.protocolos.motor import EstadoProtocolo, TurnoProtocolo
from core.puertos_checkin import PROPOSITO_CHECKIN

CALL_ID = "0b6c1f0e-1111-4222-8333-444455556666"
P2 = PROTOCOLOS["protocol_fall"]


def _turno(nodo: str, texto: str, salida: str | None = None) -> TurnoProtocolo:
    return TurnoProtocolo(
        estado=EstadoProtocolo(P2.version, nodo),
        texto_a_decir=texto,
        salida=P2.salida(salida) if salida else None,
    )


def test_el_estado_de_protocolo_cumple_el_contrato_de_atributos() -> None:
    estado = EstadoProtocolo(P2.version, "p2_ayuda", 1)

    atributos = estado.a_atributos()

    assert atributos == {
        "protocolo_version": "p2-caida-v1",
        "protocolo_nodo": "p2_ayuda",
        "protocolo_intentos": "1",
    }
    assert all(isinstance(k, str) and isinstance(v, str) for k, v in atributos.items())
    assert isinstance(_turno("p2_ayuda", "x"), Turno)


def test_una_pregunta_de_protocolo_pide_el_slot_y_lleva_su_estado() -> None:
    respuesta = construir_respuesta(
        _turno("p2_levantarse", "¿Puedes levantarte?"),
        {"call_id": CALL_ID, "checkin_paso": "comida"},
    )

    estado = respuesta["sessionState"]
    assert estado["dialogAction"] == {"type": "ElicitSlot", "slotToElicit": "respuesta"}
    assert estado["sessionAttributes"] == {
        "call_id": CALL_ID,
        "protocolo_version": P2.version,
        "protocolo_nodo": "p2_levantarse",
        "protocolo_intentos": "0",
        **TIEMPOS_VOZ,
    }


def test_la_salida_de_un_protocolo_cierra_con_su_texto() -> None:
    respuesta = construir_respuesta(
        _turno("fin", "Aviso ahora mismo. Hasta luego.", "fall_cannot_get_up"), {}
    )

    assert respuesta["sessionState"]["dialogAction"] == {"type": "Close"}
    assert respuesta["sessionState"]["intent"]["state"] == "Fulfilled"
    assert respuesta["messages"][0]["content"] == "Aviso ahora mismo. Hasta luego."


def test_un_estado_terminado_sin_texto_nunca_va_mudo() -> None:
    respuesta = construir_respuesta(_turno("fin", ""), {})

    assert respuesta["sessionState"]["dialogAction"] == {"type": "Close"}
    assert respuesta["messages"] == [
        {"contentType": "PlainText", "content": TEXTOS[Trato.USTED].cierre_error}
    ]


def test_el_contexto_en_memoria_acepta_un_proposito_de_protocolo() -> None:
    contexto = ContextoEnMemoria.desde_entorno(
        {"DEMO_PERSONA_NOMBRE": "Marisol", "DEMO_PROPOSITO": "protocol_geofence"}
    )

    datos = contexto.datos(CALL_ID, "c")

    assert datos is not None
    assert datos.proposito == "protocol_geofence"


def test_el_contexto_en_memoria_usa_checkin_por_defecto() -> None:
    contexto = ContextoEnMemoria.desde_entorno({"DEMO_PERSONA_NOMBRE": "Marisol"})

    datos = contexto.datos(CALL_ID, "c")

    assert datos is not None
    assert datos.proposito == PROPOSITO_CHECKIN


@pytest.mark.parametrize("proposito", ["alert_notice", "protocol_watch", ""])
def test_el_contexto_en_memoria_rechaza_un_proposito_desconocido(
    proposito: str,
) -> None:
    with pytest.raises(ErrorConfiguracion) as info:
        ContextoEnMemoria.desde_entorno(
            {"DEMO_PERSONA_NOMBRE": "Marisol", "DEMO_PROPOSITO": proposito}
        )

    assert "DEMO_PROPOSITO" in str(info.value)
    assert proposito not in str(info.value) or proposito == ""
