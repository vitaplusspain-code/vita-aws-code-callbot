"""Servicio de la conversación diaria: un turno de Lex de principio a fin.

El detector de riesgo corre siempre primero, también cuando falla el contexto
o el estado viene roto: una urgencia nunca se queda sin atender.
"""

import logging
from collections.abc import Callable, Mapping
from datetime import date, datetime
from zoneinfo import ZoneInfo

from core.checkin import (
    EstadoCheckin,
    Turno,
    avanzar,
    hay_estado,
    iniciar,
    trato_o_usted,
    turno_de_riesgo_sin_estado,
)
from core.checkin_guion import TEXTOS, Paso, Trato
from core.conversar_protocolo import ServicioProtocolo
from core.fin_llamada import Escalador, EscaladorRegistro
from core.interprete import Interprete
from core.protocolos.catalogo import PROPOSITOS_CON_PROTOCOLO
from core.protocolos.motor import hay_estado as hay_estado_protocolo
from core.puertos_checkin import (
    PROPOSITO_CHECKIN,
    ContextoConversacion,
    DatosConversacion,
    RegistroCheckin,
)
from core.riesgo import TipoRiesgo

__all__ = [
    "EVENTO_AYUDA_NO_REGISTRADA",
    "EVENTO_RIESGO_NO_REGISTRADO",
    "ServicioConversacion",
    "hoy_madrid",
    "turno_de_cierre_error",
    "turno_de_emergencia",
]

logger = logging.getLogger(__name__)

# Evento fijo para la alarma: hubo una señal de riesgo y no se pudo guardar.
EVENTO_RIESGO_NO_REGISTRADO = "riesgo_no_registrado"
# Una señal `needs_help` (sin urgencia) que no se pudo guardar: aviso, no alarma.
EVENTO_AYUDA_NO_REGISTRADA = "ayuda_no_registrada"
_MADRID = ZoneInfo("Europe/Madrid")


def hoy_madrid(instante: datetime | None = None) -> date:
    """Fecha en Madrid (la del día de la llamada); `instante` solo para tests.

    Un `instante` sin zona horaria se toma como Madrid.
    """
    if instante is None:
        return datetime.now(_MADRID).date()
    if instante.tzinfo is None:
        return instante.date()
    return instante.astimezone(_MADRID).date()


def turno_de_cierre_error(trato: Trato = Trato.USTED) -> Turno:
    """Turno que cierra con el texto fijo de error, sin nombre."""
    return Turno(
        estado=EstadoCheckin(Paso.FIN), texto_a_decir=TEXTOS[trato].cierre_error
    )


def turno_de_emergencia(texto: str, trato: Trato = Trato.USTED) -> Turno:
    """Urgencia sin nombre si el texto la tiene; si no, cierre de error."""
    return turno_de_riesgo_sin_estado(texto, trato) or turno_de_cierre_error(trato)


class ServicioConversacion:
    """Decide qué decir en cada turno y lo registra."""

    def __init__(
        self,
        contexto: ContextoConversacion,
        registro: RegistroCheckin,
        interprete: Interprete,
        hoy: Callable[[], date] = hoy_madrid,
        escalador: Escalador | None = None,
    ) -> None:
        """Guarda los puertos, el intérprete, el reloj y el escalador (E1).

        Sin `escalador` se usa `EscaladorRegistro`, que solo deja constancia.
        """
        self._hoy = hoy
        self._protocolo = ServicioProtocolo(
            registro, interprete, escalador or EscaladorRegistro()
        )
        self._contexto = contexto
        self._registro = registro
        self._interprete = interprete

    def responder(
        self,
        call_id: str,
        contacto_id: str,
        atributos: Mapping[str, str],
        texto: str,
        ms_restantes: int | None = None,
    ) -> Turno:
        """Procesa lo que dijo la persona y devuelve el turno a hablar.

        `contacto_id` ata el `call_id` (no fiable) al contacto del canal.
        El `purpose` de la base decide si habla el check-in o un protocolo.
        `ms_restantes` es el tiempo de Lambda que queda (para escalar, E1).
        Nunca lanza por fallos de contexto, estado, registro o escalado.
        """
        datos = self._datos(call_id, contacto_id)
        if datos is not None and datos.proposito in PROPOSITOS_CON_PROTOCOLO:
            turno = self._protocolo.responder(
                datos, call_id, contacto_id, atributos, texto, ms_restantes
            )
            if turno is not None:
                return turno
        turno = self._decidir(datos, atributos, texto)
        self._guardar(call_id, contacto_id, turno)
        return turno

    def _datos(self, call_id: str, contacto_id: str) -> DatosConversacion | None:
        try:
            return self._contexto.datos(call_id, contacto_id)
        except Exception as error:  # sin contexto se atiende solo el riesgo
            logger.warning("contexto_no_disponible: %s", type(error).__name__)
            return None

    def _decidir(
        self,
        datos: DatosConversacion | None,
        atributos: Mapping[str, str],
        texto: str,
    ) -> Turno:
        if datos is None:
            return turno_de_emergencia(texto)
        trato = trato_o_usted(datos.trato)
        if datos.proposito != PROPOSITO_CHECKIN or hay_estado_protocolo(atributos):
            # Otro propósito, o estado de un protocolo en un check-in: se rechaza.
            return turno_de_emergencia(texto, trato)
        try:
            if not hay_estado(atributos):
                return self._primer_turno(datos, texto, trato)
            estado = EstadoCheckin.desde_atributos(atributos)
            return avanzar(
                estado, texto, self._interprete, datos.nombre, trato, self._hoy()
            )
        except Exception as error:  # nunca se pierde la urgencia ni el trato
            logger.warning("turno_fallido: %s", type(error).__name__)
            return turno_de_emergencia(texto, trato)

    def _primer_turno(
        self, datos: DatosConversacion, texto: str, trato: Trato
    ) -> Turno:
        riesgo = turno_de_riesgo_sin_estado(texto, trato)
        return riesgo or iniciar(datos.nombre, trato)

    def _guardar(self, call_id: str, contacto_id: str, turno: Turno) -> None:
        try:
            self._registro.guardar_turno(call_id, contacto_id, turno)
        except Exception as error:  # guardar no debe tumbar la llamada
            logger.error("registro_fallido: %s", type(error).__name__)
            self._alarma_de_riesgo(turno)

    def _alarma_de_riesgo(self, turno: Turno) -> None:
        """Evento fijo para una alarma si la señal de riesgo pudo perderse.

        Solo el tipo: nunca la frase ni el nombre.
        """
        senal = turno.senal_riesgo
        if senal is None:
            return
        if senal.kind is TipoRiesgo.NEEDS_HELP:
            logger.warning(EVENTO_AYUDA_NO_REGISTRADA)
            return
        logger.error(
            EVENTO_RIESGO_NO_REGISTRADO, extra={"tipo_riesgo": senal.kind.value}
        )
