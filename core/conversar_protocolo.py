"""Servicio de la conversación de un protocolo (caída, inactividad, geocerca).

Lo usa `ServicioConversacion` cuando el `purpose` de la llamada, leído de la
base, es el de un protocolo. El protocolo se elige solo por ese `purpose`: lo
que traigan los atributos de sesión (que no son de confianza) nunca decide.
Una sesión con claves `checkin_*` o con la versión de otro protocolo es un
estado roto y va a la salida de error del protocolo, que escala con urgencia.

Escalado en el turno final (E1): primero se guarda el turno y después se llama
al puerto `Escalador`. Un fallo nunca rompe la respuesta a Lex: se registra
`escalado_fallido` y lo recoge el evento de fin de llamada (E2). Si queda poco
tiempo de Lambda no se escala aquí por el mismo motivo.
"""

import logging
from collections.abc import Mapping

from core.checkin import trato_o_usted
from core.checkin_guion import TEXTOS
from core.fin_llamada import Escalada, Escalador, NivelEscalado, Resultado
from core.interprete import InterpreteDeTipo
from core.protocolos.catalogo import PROTOCOLOS
from core.protocolos.modelo import Escalado, Protocolo, Salida
from core.protocolos.motor import (
    EstadoProtocolo,
    TurnoProtocolo,
    avanzar,
    hay_estado,
    iniciar,
)
from core.puertos_checkin import DatosConversacion, RegistroCheckin
from core.riesgo import TipoRiesgo

__all__ = [
    "ACCION_AVISO_FAMILIA",
    "ACCION_AVISO_FAMILIA_URGENTE",
    "ACCION_MENSAJE_112",
    "ACCION_SOLO_REGISTRO",
    "EVENTO_ESCALADO_DIFERIDO",
    "EVENTO_ESCALADO_FALLIDO",
    "MARGEN_ESCALADO_MS",
    "ServicioProtocolo",
    "accion_de_la_senal",
    "escalada_de_salida",
]

logger = logging.getLogger(__name__)

# `callbot_risk_signal.action_taken`: lo que hizo el callbot ante la señal.
ACCION_MENSAJE_112 = "emergency_message"
ACCION_SOLO_REGISTRO = "noted"
ACCION_AVISO_FAMILIA = "family_notice"
ACCION_AVISO_FAMILIA_URGENTE = "family_notice_urgent"

EVENTO_ESCALADO_FALLIDO = "escalado_fallido"
EVENTO_ESCALADO_DIFERIDO = "escalado_diferido"
# Milisegundos de Lambda que hacen falta para escalar sin pasarse de los 25 s de
# la función ni de los 30 s de Lex. Con menos, escala el evento de fin de llamada.
MARGEN_ESCALADO_MS = 12_000

_PREFIJO_CHECKIN = "checkin_"
_NIVELES = {
    Escalado.FAMILY: NivelEscalado.FAMILY,
    Escalado.FAMILY_URGENT: NivelEscalado.FAMILY_URGENT,
}
# Estado que ninguna validación acepta: el motor atiende el riesgo y va al error.
_ESTADO_ROTO = EstadoProtocolo(version="", nodo="")


def accion_de_la_senal(turno: TurnoProtocolo) -> str:
    """`action_taken` de la señal de riesgo de un turno de protocolo.

    - Riesgo absorbido y la conversación sigue, o la salida no escala: `noted`.
    - La salida escala: `family_notice` o `family_notice_urgent`.
    - Riesgo grave sin salida que escale (no debería darse): `emergency_message`.
    """
    salida = turno.salida
    escala = salida is not None and salida.escalado is not Escalado.NONE
    if turno.riesgo_absorbido and (not turno.terminado or not escala):
        return ACCION_SOLO_REGISTRO
    if salida is not None and salida.escalado is Escalado.FAMILY_URGENT:
        return ACCION_AVISO_FAMILIA_URGENTE
    if escala:
        return ACCION_AVISO_FAMILIA
    return ACCION_MENSAJE_112


def _mezclado(atributos: Mapping[str, str]) -> bool:
    """La sesión de un protocolo no debe traer ninguna clave del check-in."""
    return any(clave.startswith(_PREFIJO_CHECKIN) for clave in atributos)


def escalada_de_salida(
    datos: DatosConversacion, call_id: str, salida: Salida
) -> Escalada:
    """`Escalada` de la salida final: su código y la clave del texto familiar."""
    return Escalada(
        call_id=call_id,
        proposito=datos.proposito,
        resultado=Resultado.ANSWERED,
        sin_conversacion=False,
        nivel=_NIVELES[salida.escalado],
        codigo_salida=salida.codigo,
        codigo_texto_familiar=salida.codigo_texto_familiar,
    )


class ServicioProtocolo:
    """Un turno de un protocolo: decide, guarda y, al final, escala."""

    def __init__(
        self,
        registro: RegistroCheckin,
        interprete: InterpreteDeTipo,
        escalador: Escalador,
    ) -> None:
        """Guarda el registro, el intérprete por tipo y el escalador."""
        self._registro = registro
        self._interprete = interprete
        self._escalador = escalador

    def responder(
        self,
        datos: DatosConversacion,
        call_id: str,
        contacto_id: str,
        atributos: Mapping[str, str],
        texto: str,
        ms_restantes: int | None = None,
    ) -> TurnoProtocolo | None:
        """Procesa el turno; `None` si el `purpose` no tiene protocolo.

        `ms_restantes` es el tiempo que queda de Lambda (`None` si no se sabe).
        Nunca lanza por fallos del registro ni del escalador.
        """
        protocolo = PROTOCOLOS.get(datos.proposito)
        if protocolo is None:
            return None
        turno = self._decidir(protocolo, datos, atributos, texto)
        self._guardar(call_id, contacto_id, turno)
        self._escalar(datos, call_id, turno, ms_restantes)
        return turno

    def _decidir(
        self,
        protocolo: Protocolo,
        datos: DatosConversacion,
        atributos: Mapping[str, str],
        texto: str,
    ) -> TurnoProtocolo:
        trato = trato_o_usted(datos.trato)
        try:
            if _mezclado(atributos):
                return self._avanzar(protocolo, _ESTADO_ROTO, datos, texto)
            if not hay_estado(atributos):
                return iniciar(protocolo, datos.nombre, trato, texto)
            estado = EstadoProtocolo.desde_atributos(atributos, protocolo)
        except Exception as error:  # nunca se pierde la urgencia ni el trato
            logger.warning("turno_fallido: %s", type(error).__name__)
            return self._avanzar(protocolo, _ESTADO_ROTO, datos, texto)
        if estado.terminado:
            return self._ya_terminado(estado, datos, texto)
        return self._avanzar(protocolo, estado, datos, texto)

    def _avanzar(
        self,
        protocolo: Protocolo,
        estado: EstadoProtocolo,
        datos: DatosConversacion,
        texto: str,
    ) -> TurnoProtocolo:
        return avanzar(
            protocolo,
            estado,
            texto,
            self._interprete,
            datos.nombre,
            trato_o_usted(datos.trato),
        )

    def _ya_terminado(
        self, estado: EstadoProtocolo, datos: DatosConversacion, texto: str
    ) -> TurnoProtocolo:
        """Lex vuelve a llamar con el protocolo cerrado: se cierra, sin silencio.

        El riesgo se atiende igual (lo decide el motor). Sin riesgo no hay
        salida nueva: no se guarda ni se escala otra vez.
        """
        turno = self._avanzar(PROTOCOLOS[datos.proposito], estado, datos, texto)
        if turno.texto_a_decir:
            return turno
        cierre = TEXTOS[trato_o_usted(datos.trato)].cierre_error
        return TurnoProtocolo(estado=estado, texto_a_decir=cierre)

    def _guardar(self, call_id: str, contacto_id: str, turno: TurnoProtocolo) -> None:
        if turno.terminado and turno.salida is None and turno.senal_riesgo is None:
            return  # cierre repetido: nada nuevo que guardar
        try:
            self._registro.guardar_turno(call_id, contacto_id, turno)
        except Exception as error:  # guardar no debe tumbar la llamada
            logger.error("registro_fallido: %s", type(error).__name__)
            self._alarma_de_riesgo(turno)

    def _alarma_de_riesgo(self, turno: TurnoProtocolo) -> None:
        """Evento fijo si una señal de riesgo pudo perderse; solo el tipo."""
        senal = turno.senal_riesgo
        if senal is None or senal.kind is TipoRiesgo.NEEDS_HELP:
            return
        logger.error("riesgo_no_registrado", extra={"tipo_riesgo": senal.kind.value})

    def _escalar(
        self,
        datos: DatosConversacion,
        call_id: str,
        turno: TurnoProtocolo,
        ms_restantes: int | None,
    ) -> None:
        salida = turno.salida
        if salida is None or salida.escalado is Escalado.NONE:
            return
        if ms_restantes is not None and ms_restantes < MARGEN_ESCALADO_MS:
            logger.warning(EVENTO_ESCALADO_DIFERIDO)
            return
        try:
            self._escalador.escalar(escalada_de_salida(datos, call_id, salida))
        except Exception as error:  # el fin de llamada recoge lo que falle
            logger.error(EVENTO_ESCALADO_FALLIDO, extra={"tipo": type(error).__name__})
