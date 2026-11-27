"""Escalado al familiar: implementa el puerto `Escalador` de `fin_llamada`.

Cuando una llamada a la persona mayor (protocolo P2, P3 o P4) acaba en una
salida que escala, o no se contesta, se avisa por llamada al familiar de
prioridad 1 con el texto de la salida (`FRASES_ESCALADO`). Dos disparadores
pueden pedirlo a la vez (el turno final de la conversación y el evento de fin
de llamada), así que todo se decide con una reclamación atómica.

Orden: reclamar (`escalated_at`) → leer persona, consentimiento y contacto →
lista blanca → reservar la fila `alert_notice` (con `parent_call_id`) → llamar.

Estrategia de fallos (nunca un aviso doble ni uno perdido sin registro):

- Un fallo **antes de llamar** (la base, la reserva) suelta la reclamación y se
  relanza: nada ha salido, el reintento de EventBridge puede escalar.
- Un fallo **al llamar** marca la fila reservada como `failed`, suelta la
  reclamación y se relanza. El reintento reserva el intento siguiente (índice
  `(alert_id, alert_contact_id, attempt)`), hasta `INTENTOS_MAXIMOS`. Un
  timeout es un resultado dudoso: la llamada podría haberse hecho y el
  reintento sería un segundo aviso; con una caída se prefiere repetir a perder.
- Si Connect aceptó la llamada pero Aurora no guardó el contacto, no se suelta
  nada (la llamada está en marcha) y se registra.
- Si ni la liberación funciona, se registra `escalado_liberacion_fallida` y se
  relanza el error original: queda constancia de la fila fallida y del log.
- Los descartes (sin consentimiento, sin contacto, fuera de la lista blanca,
  ya avisada) dejan la reclamación puesta: reintentar no cambiaría nada.

Un check-in sin conversación no tiene alerta (la fila `alert_notice` exige
`alert_id` y regla) y en el MVP no se escala: solo se registra (`no_aplica`).
Este módulo no importa AWS y no registra datos personales.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol, runtime_checkable
from uuid import uuid4

from core.destinatario import Destinatario
from core.errores import ErrorBaseDatos, ErrorCallbot, ErrorCanal
from core.fin_llamada import (
    PROPOSITOS_PROTOCOLO,
    Escalada,
    NivelEscalado,
)
from core.lista_blanca import ListaBlanca
from core.mensaje import MensajeAviso, construir_mensaje_escalado
from core.motivos import FRASES_ESCALADO, VERSION_GUION
from core.protocolos.catalogo import PROTOCOLOS
from core.puertos import CanalAviso

__all__ = [
    "CODIGO_FALLO_INTERNO",
    "INTENTOS_MAXIMOS",
    "PERMISO_AVISOS",
    "EscaladorDesactivado",
    "IntentosAviso",
    "Reclamacion",
    "RepositorioEscalado",
    "ReservaEscalado",
    "ResultadoEscalado",
    "ServicioEscalado",
    "codigo_texto_de",
]

logger = logging.getLogger(__name__)

# Permiso de la persona mayor para avisar a su familia por llamada (decisión 36).
PERMISO_AVISOS = "alert_calls"
# Código de `callbot_call.error_code` ante un fallo no previsto al llamar.
CODIGO_FALLO_INTERNO = "error_interno"
# Intentos de aviso por alerta y contacto: el primero y dos tras fallos.
INTENTOS_MAXIMOS = 3


class ResultadoEscalado(StrEnum):
    """Qué pasó con el escalado; va a los logs."""

    LLAMADA = "llamada"
    LLAMADA_SIN_REGISTRO = "llamada_sin_registro"
    NO_APLICA = "no_aplica"
    YA_ESCALADA = "ya_escalada"
    SIN_ALERTA = "sin_alerta"
    SIN_PERSONA = "sin_persona"
    SIN_CONSENTIMIENTO = "sin_consentimiento"
    SIN_CONTACTO = "sin_contacto"
    FUERA_LISTA_BLANCA = "fuera_lista_blanca"
    YA_AVISADA = "ya_avisada"
    INTENTOS_AGOTADOS = "intentos_agotados"


# Resultados en los que nadie ha sido avisado por este camino, aunque no sea un
# error: se registran como advertencia para poder vigilarlos.
_SIN_AVISO = frozenset(
    {
        ResultadoEscalado.SIN_ALERTA,
        ResultadoEscalado.SIN_PERSONA,
        ResultadoEscalado.SIN_CONSENTIMIENTO,
        ResultadoEscalado.SIN_CONTACTO,
        ResultadoEscalado.FUERA_LISTA_BLANCA,
        ResultadoEscalado.INTENTOS_AGOTADOS,
        ResultadoEscalado.LLAMADA_SIN_REGISTRO,
    }
)


@dataclass(frozen=True)
class Reclamacion:
    """Datos de la llamada reclamada: la alerta y la persona a la que avisa."""

    alert_id: str | None
    person_id: str
    rule_id: str | None
    severity: str | None


@dataclass(frozen=True)
class IntentosAviso:
    """Avisos ya reservados para una alerta y un contacto.

    `total` son todos, `fallidos` los que acabaron `failed` y `ultimo` el
    mayor número de intento (0 si no hay ninguno).
    """

    total: int
    fallidos: int
    ultimo: int


@dataclass(frozen=True)
class ReservaEscalado:
    """Fila `alert_notice` que se reserva antes de llamar al familiar."""

    call_id: str
    parent_call_id: str
    alert_id: str
    person_id: str
    rule_id: str
    severity: str
    destinatario: Destinatario
    version_guion: str
    intento: int


@runtime_checkable
class RepositorioEscalado(Protocol):
    """Lecturas y escrituras del escalado en Aurora; lo implementa un adaptador.

    Todos los métodos lanzan `ErrorBaseDatos` si Aurora falla.
    """

    def reclamar(self, call_id: str, nivel: str) -> Reclamacion | None:
        """Reclama el escalado de forma atómica; `None` si ya estaba reclamado."""
        ...

    def liberar(self, call_id: str) -> None:
        """Deshace la reclamación (compensación: no salió ningún aviso)."""
        ...

    def nombre_persona(self, person_id: str) -> str | None:
        """Nombre de la persona mayor, o `None` si no existe."""
        ...

    def tiene_consentimiento(self, person_id: str, permiso: str) -> bool:
        """Indica si el último consentimiento de ese permiso está concedido."""
        ...

    def contacto_principal(self, person_id: str) -> Destinatario | None:
        """Contacto de aviso de prioridad 1, si recibe avisos."""
        ...

    def intentos_aviso(self, alert_id: str, contacto_id: str) -> IntentosAviso:
        """Avisos ya reservados para esa alerta y ese contacto."""
        ...

    def reservar_aviso(self, reserva: ReservaEscalado) -> bool:
        """Crea la fila del aviso; `False` si ese intento ya existía (atómico)."""
        ...

    def registrar_contacto(self, call_id: str, contact_id: str) -> None:
        """Guarda el identificador del contacto que devolvió el canal."""
        ...

    def registrar_fallo(self, call_id: str, codigo: str) -> None:
        """Marca la llamada como fallida con el código del error."""
        ...


def _uuid_nuevo() -> str:
    return str(uuid4())


def codigo_texto_de(escalada: Escalada) -> str | None:
    """Clave de `FRASES_ESCALADO`: la de la salida o, si falta, la derivada.

    Derivada: `<p2|p3|p4>_<codigo_salida>` según el propósito de la llamada.
    """
    if escalada.codigo_texto_familiar:
        return escalada.codigo_texto_familiar
    protocolo = PROTOCOLOS.get(escalada.proposito)
    if protocolo is None or not escalada.codigo_salida:
        return None
    return f"{protocolo.codigo.lower()}_{escalada.codigo_salida}"


@dataclass(frozen=True)
class _Aviso:
    """Lo que hace falta para llamar: la fila reservada y el mensaje."""

    reserva: ReservaEscalado
    mensaje: MensajeAviso


class EscaladorDesactivado:
    """Escalador del interruptor apagado: solo deja constancia, sin datos."""

    def escalar(self, escalada: Escalada) -> None:
        """Registra el propósito y el nivel, nunca el `call_id` ni nombres."""
        logger.info(
            "escalado_desactivado",
            extra={"proposito": escalada.proposito, "nivel": escalada.nivel.value},
        )


@dataclass(frozen=True)
class ServicioEscalado:
    """Escala al familiar contra los puertos; no sabe nada de AWS."""

    repositorio: RepositorioEscalado
    canal: CanalAviso
    lista_blanca: ListaBlanca
    nuevo_id: Callable[[], str] = _uuid_nuevo

    def escalar(self, escalada: Escalada) -> None:
        """Puerto `Escalador`: procesa y registra; relanza los fallos.

        El fallo se registra como `escalado_fallido` (solo código o tipo) y se
        relanza para que quien llama (EventBridge, la conversación) decida.
        """
        try:
            resultado = self.procesar(escalada)
        except ErrorCallbot as error:
            logger.error(
                "escalado_fallido",
                extra={"proposito": escalada.proposito, "codigo": error.codigo},
            )
            raise
        except Exception as error:
            logger.error(
                "escalado_fallido",
                extra={
                    "proposito": escalada.proposito,
                    "tipo": type(error).__name__,
                },
            )
            raise
        nivel = logging.WARNING if resultado in _SIN_AVISO else logging.INFO
        logger.log(
            nivel,
            "escalado_procesado",
            extra={"proposito": escalada.proposito, "resultado": resultado.value},
        )

    def procesar(self, escalada: Escalada) -> ResultadoEscalado:
        """Reclama, prepara y llama; seguro de repetir y de lanzar en paralelo."""
        if escalada.proposito not in PROPOSITOS_PROTOCOLO:
            return ResultadoEscalado.NO_APLICA
        reclamacion = self.repositorio.reclamar(escalada.call_id, escalada.nivel.value)
        if reclamacion is None:
            return ResultadoEscalado.YA_ESCALADA
        try:
            preparado = self._preparar(escalada, reclamacion)
        except Exception:
            self._liberar(escalada.call_id)
            raise
        if isinstance(preparado, ResultadoEscalado):
            return preparado
        return self._llamar(escalada.call_id, preparado)

    def _preparar(
        self, escalada: Escalada, reclamacion: Reclamacion
    ) -> ResultadoEscalado | _Aviso:
        """Decide si se llama y, si toca, reserva la fila; no llama todavía."""
        if reclamacion.alert_id is None:
            return ResultadoEscalado.SIN_ALERTA
        if reclamacion.rule_id is None or reclamacion.severity is None:
            return ResultadoEscalado.SIN_ALERTA
        persona = self.repositorio.nombre_persona(reclamacion.person_id)
        if persona is None:
            return ResultadoEscalado.SIN_PERSONA
        if not self.repositorio.tiene_consentimiento(
            reclamacion.person_id, PERMISO_AVISOS
        ):
            return ResultadoEscalado.SIN_CONSENTIMIENTO
        destinatario = self.repositorio.contacto_principal(reclamacion.person_id)
        if destinatario is None:
            return ResultadoEscalado.SIN_CONTACTO
        if not self.lista_blanca.permite(destinatario.telefono):
            return ResultadoEscalado.FUERA_LISTA_BLANCA
        return self._reservar(escalada, reclamacion, persona, destinatario)

    def _reservar(
        self,
        escalada: Escalada,
        reclamacion: Reclamacion,
        persona: str,
        destinatario: Destinatario,
    ) -> ResultadoEscalado | _Aviso:
        """Reserva el siguiente intento si todos los anteriores fallaron."""
        alert_id = str(reclamacion.alert_id)
        previos = self.repositorio.intentos_aviso(alert_id, destinatario.contacto_id)
        if previos.total != previos.fallidos:
            return ResultadoEscalado.YA_AVISADA
        intento = previos.ultimo + 1
        if intento > INTENTOS_MAXIMOS:
            return ResultadoEscalado.INTENTOS_AGOTADOS
        mensaje = self._mensaje(escalada, persona, destinatario)
        reserva = ReservaEscalado(
            call_id=self.nuevo_id(),
            parent_call_id=escalada.call_id,
            alert_id=alert_id,
            person_id=reclamacion.person_id,
            rule_id=str(reclamacion.rule_id),
            severity=str(reclamacion.severity),
            destinatario=destinatario,
            version_guion=VERSION_GUION,
            intento=intento,
        )
        if not self.repositorio.reservar_aviso(reserva):
            return ResultadoEscalado.YA_AVISADA
        return _Aviso(reserva, mensaje)

    @staticmethod
    def _mensaje(
        escalada: Escalada, persona: str, destinatario: Destinatario
    ) -> MensajeAviso:
        """Mensaje con el texto de la salida; sin texto, el genérico (y aviso)."""
        codigo = codigo_texto_de(escalada)
        if codigo not in FRASES_ESCALADO:
            logger.warning(
                "escalado_texto_generico", extra={"proposito": escalada.proposito}
            )
        return construir_mensaje_escalado(
            codigo,
            persona,
            destinatario.nombre,
            urgente=escalada.nivel is NivelEscalado.FAMILY_URGENT,
        )

    def _llamar(self, call_id: str, aviso: _Aviso) -> ResultadoEscalado:
        """Llama al familiar; si falla, marca la fila, suelta la reclamación."""
        reserva = aviso.reserva
        try:
            contact_id = self.canal.iniciar_llamada(
                reserva.destinatario.telefono, aviso.mensaje
            )
        except Exception as error:
            codigo = error.codigo if isinstance(error, ErrorCanal) else None
            self._marcar_fallo(reserva.call_id, codigo or CODIGO_FALLO_INTERNO)
            self._liberar(call_id)
            raise
        try:
            self.repositorio.registrar_contacto(reserva.call_id, contact_id)
        except ErrorBaseDatos:
            return ResultadoEscalado.LLAMADA_SIN_REGISTRO
        return ResultadoEscalado.LLAMADA

    def _marcar_fallo(self, call_id: str, codigo: str) -> None:
        """Marca la fila como fallida; si Aurora no lo guarda, se registra."""
        try:
            self.repositorio.registrar_fallo(call_id, codigo)
        except ErrorBaseDatos:
            logger.error("escalado_fallo_sin_marcar")

    def _liberar(self, call_id: str) -> None:
        """Suelta la reclamación; si no puede, lo registra y no tapa el error."""
        try:
            self.repositorio.liberar(call_id)
        except ErrorBaseDatos:
            logger.error("escalado_liberacion_fallida")
