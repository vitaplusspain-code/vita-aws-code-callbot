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

Reclamación viva o huérfana (solo E2, el evento de fin de llamada). Si la
reclamación es rechazada, E2 mira si el aviso ya salió (fila hija `alert_notice`
con contacto y sin `failed`): entonces termina bien. Si no salió y la
reclamación tiene menos de `CADUCIDAD_RECLAMACION_S`, E1 puede seguir en marcha:
se lanza `EscaladoEnCurso` y Lambda reintenta la invocación asíncrona (máx. 2
veces). Si es más vieja, E1 murió o falló: E2 la retoma con un `UPDATE`
atómico y escala. E1 nunca retoma. Una reserva `alert_notice` sin contacto ni
resultado y más vieja que ese plazo cuenta como fallida (la Lambda murió antes
de llamar), pero el tope de `INTENTOS_MAXIMOS` se mantiene.

Un check-in del guion (P7) no tiene alerta y no se escala: solo se registra
(`no_aplica`). Un check-in de Nova sí puede escalar con `escalar_checkin`: la
decisión la toma el código a partir de un motivo de una lista cerrada
(`MotivoCheckin`), el aviso hijo no lleva alerta ni regla (migración 0016) y se
reutilizan la reclamación, la caducidad, la lista blanca, el consentimiento y
los intentos.
Este módulo no importa AWS y no registra datos personales.
"""

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType
from typing import Protocol, runtime_checkable
from uuid import NAMESPACE_URL, uuid4, uuid5

from core.destinatario import Destinatario
from core.errores import (
    ErrorBaseDatos,
    ErrorCallbot,
    ErrorCanal,
    EscaladoEnCurso,
)
from core.fin_llamada import (
    PROPOSITOS_PROTOCOLO,
    Escalada,
    NivelEscalado,
    Resultado,
)
from core.lista_blanca import ListaBlanca
from core.mensaje import MensajeAviso, construir_mensaje_escalado
from core.motivos import FRASES_ESCALADO, VERSION_GUION
from core.protocolos.catalogo import PROTOCOLOS
from core.puertos import CanalAviso

__all__ = [
    "CADUCIDAD_RECLAMACION_S",
    "CODIGO_FALLO_INTERNO",
    "INTENTOS_MAXIMOS",
    "VENTANA_CHECKIN_S",
    "MOTIVOS_CHECKIN",
    "PERMISO_AVISOS",
    "EscaladorDesactivado",
    "IntentosAviso",
    "MotivoCheckin",
    "Reclamacion",
    "RepositorioEscalado",
    "ReservaEscalado",
    "ResultadoEscalado",
    "ServicioEscalado",
    "codigo_texto_de",
]

logger = logging.getLogger(__name__)

# Propósito de la fila `callbot_call` de un check-in.
PROPOSITO_CHECKIN = "checkin"
# Permiso de la persona mayor para avisar a su familia por llamada (decisión 36).
PERMISO_AVISOS = "alert_calls"
# Código de `callbot_call.error_code` ante un fallo no previsto al llamar.
CODIGO_FALLO_INTERNO = "error_interno"
# Intentos de aviso por alerta y contacto: el primero y dos tras fallos.
INTENTOS_MAXIMOS = 3
# Segundos tras los que una reclamación sin aviso salido se da por huérfana.
# Supera el timeout de 25 s de la Lambda de E1, que es quien reclama primero.
CADUCIDAD_RECLAMACION_S = 60
# Ventana de un check-in escalable: E1 solo con la llamada en curso y reciente;
# E2 solo si terminó hace menos de esto (la transcripción llega tarde). La
# aplica el SQL de la reclamación, no el llamador.
VENTANA_CHECKIN_S = 6 * 3600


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
    MOTIVO_NO_VALIDO = "motivo_no_valido"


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
        ResultadoEscalado.MOTIVO_NO_VALIDO,
    }
)


class MotivoCheckin(StrEnum):
    """Motivos cerrados por los que un check-in de Nova escala al familiar.

    El modelo solo informa del motivo; escalar lo decide el código. El valor es
    el sufijo de la clave de `FRASES_ESCALADO` (`p7_<motivo>`).
    """

    RIESGO = "riesgo"
    AYUDA = "ayuda"
    CAIDA = "caida"
    MALESTAR = "malestar"


# Nivel de urgencia de cada motivo (decide el cierre del mensaje).
MOTIVOS_CHECKIN: Mapping[MotivoCheckin, NivelEscalado] = MappingProxyType(
    {
        MotivoCheckin.RIESGO: NivelEscalado.FAMILY_URGENT,
        MotivoCheckin.AYUDA: NivelEscalado.FAMILY,
        MotivoCheckin.CAIDA: NivelEscalado.FAMILY_URGENT,
        MotivoCheckin.MALESTAR: NivelEscalado.FAMILY,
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

    `total` son todos, `fallidos` los que acabaron `failed`, `ultimo` el
    mayor número de intento (0 si no hay ninguno) y `con_contacto` los que
    llegaron a tener un contacto de Connect.
    """

    total: int
    fallidos: int
    ultimo: int
    con_contacto: int = 0


@dataclass(frozen=True)
class ReservaEscalado:
    """Fila `alert_notice` que se reserva antes de llamar al familiar.

    Sin `alert_id`, regla ni severidad es el aviso hijo de un check-in de Nova.
    """

    call_id: str
    parent_call_id: str
    alert_id: str | None
    person_id: str
    rule_id: str | None
    severity: str | None
    destinatario: Destinatario
    version_guion: str
    intento: int


@runtime_checkable
class RepositorioEscalado(Protocol):
    """Lecturas y escrituras del escalado en Aurora; lo implementa un adaptador.

    Todos los métodos lanzan `ErrorBaseDatos` si Aurora falla.
    """

    def reclamar(
        self,
        call_id: str,
        nivel: str,
        *,
        checkin: bool = False,
        desde_fin_llamada: bool = False,
    ) -> Reclamacion | None:
        """Reclama el escalado de forma atómica; `None` si ya estaba reclamado.

        Con `checkin` la llamada es un check-in (propósito `checkin`) y solo se
        reclama dentro de su ventana: en curso (E1) o terminada hace poco (E2,
        `desde_fin_llamada`).
        """
        ...

    def liberar(self, call_id: str, *, checkin: bool = False) -> None:
        """Deshace la reclamación (compensación: no salió ningún aviso)."""
        ...

    def aviso_salido(self, call_id: str) -> bool:
        """Indica si ya hay un aviso hijo con contacto de Connect y sin `failed`."""
        ...

    def segundos_reclamada(
        self, call_id: str, *, checkin: bool = False
    ) -> float | None:
        """Segundos desde la reclamación (0 si está suelta); `None` si no procede.

        `None` es una llamada que nunca se escala (otro propósito, o la fila de
        solo registro de la inactividad nocturna).
        """
        ...

    def retomar(
        self, call_id: str, nivel: str, caducidad_s: int, *, checkin: bool = False
    ) -> Reclamacion | None:
        """Retoma de forma atómica una reclamación de más de `caducidad_s`.

        `None` si no caducó, no es elegible o ya la retomó otro.
        """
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

    def intentos_aviso_checkin(
        self, parent_call_id: str, contacto_id: str
    ) -> IntentosAviso:
        """Avisos ya reservados para ese check-in y ese contacto (sin alerta)."""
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


def _motivo(valor: object) -> MotivoCheckin | None:
    """El motivo si es exactamente uno de la lista cerrada; si no, `None`."""
    if isinstance(valor, MotivoCheckin):
        return valor
    if not isinstance(valor, str):
        return None
    try:
        return MotivoCheckin(valor)
    except ValueError:
        return None


def _token_llamada(padre: str, contacto_id: str, generacion: int) -> str:
    """`ClientToken` de la llamada: igual en un reintento de la misma emergencia.

    Depende de la emergencia (alerta o llamada padre), del contacto y de cuántos
    intentos anteriores llegaron a llamar de verdad (`generacion`), no del número
    de intento. Tras un timeout el resultado es desconocido: la fila queda
    fallida sin contacto, la generación no cambia y Connect no repite la llamada
    si ya se había creado. Un intento anterior que sí llamó (y acabó sin éxito)
    sube la generación, y la nueva llamada es legítima.
    """
    return str(
        uuid5(NAMESPACE_URL, f"vitaplus-callbot:{padre}:{contacto_id}:{generacion}")
    )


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
    token: str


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
        self._registrar(escalada, checkin=False)

    def escalar_checkin(
        self,
        call_id: str,
        motivo: object,
        *,
        desde_fin_llamada: bool = False,
    ) -> ResultadoEscalado:
        """Escala un check-in de Nova al familiar por un motivo de lista cerrada.

        Lo usan la herramienta de Nova durante la llamada (E1) y la extracción
        tras colgar (E2, con `desde_fin_llamada=True`). `call_id` sale de la
        base, nunca del modelo. Un motivo fuera de `MotivoCheckin` no escala
        (`motivo_no_valido`). Relanza los fallos como `escalar`.
        """
        valido = _motivo(motivo)
        if valido is None:
            logger.warning("escalado_motivo_no_valido")
            return ResultadoEscalado.MOTIVO_NO_VALIDO
        escalada = Escalada(
            call_id,
            PROPOSITO_CHECKIN,
            Resultado.ANSWERED,
            False,
            nivel=MOTIVOS_CHECKIN[valido],
            codigo_salida=valido.value,
            codigo_texto_familiar=f"p7_{valido.value}",
            desde_fin_llamada=desde_fin_llamada,
        )
        return self._registrar(escalada, checkin=True)

    def _registrar(self, escalada: Escalada, *, checkin: bool) -> ResultadoEscalado:
        """Procesa y registra el resultado; relanza los fallos tras registrarlos."""
        try:
            resultado = (
                self._procesar(escalada, checkin=True)
                if checkin
                else self.procesar(escalada)
            )
        except EscaladoEnCurso as error:
            logger.warning(
                "escalado_en_curso",
                extra={"proposito": escalada.proposito, "codigo": error.codigo},
            )
            raise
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
        return resultado

    def procesar(self, escalada: Escalada) -> ResultadoEscalado:
        """Reclama, prepara y llama (protocolos); seguro de repetir y en paralelo."""
        if escalada.proposito not in PROPOSITOS_PROTOCOLO:
            return ResultadoEscalado.NO_APLICA
        return self._procesar(escalada, checkin=False)

    def _procesar(self, escalada: Escalada, *, checkin: bool) -> ResultadoEscalado:
        """Camino común de protocolo y de check-in de Nova."""
        reclamacion = self.repositorio.reclamar(
            escalada.call_id,
            escalada.nivel.value,
            checkin=checkin,
            desde_fin_llamada=escalada.desde_fin_llamada,
        )
        if reclamacion is None and escalada.desde_fin_llamada:
            reclamacion = self._tras_rechazo(escalada, checkin=checkin)
        if reclamacion is None:
            return ResultadoEscalado.YA_ESCALADA
        try:
            preparado = self._preparar(escalada, reclamacion, checkin=checkin)
        except Exception:
            self._liberar(escalada.call_id, checkin=checkin)
            raise
        if isinstance(preparado, ResultadoEscalado):
            return preparado
        return self._llamar(escalada.call_id, preparado, checkin=checkin)

    def _tras_rechazo(self, escalada: Escalada, *, checkin: bool) -> Reclamacion | None:
        """E2 con la reclamación rechazada: `None` si no hay nada que hacer.

        Lanza `EscaladoEnCurso` si E1 puede seguir en marcha (reintento de
        Lambda); devuelve la reclamación si la retomó porque estaba huérfana.
        """
        call_id = escalada.call_id
        if self.repositorio.aviso_salido(call_id):
            return None
        edad = self.repositorio.segundos_reclamada(call_id, checkin=checkin)
        if edad is None:
            return None
        if edad < CADUCIDAD_RECLAMACION_S:
            raise EscaladoEnCurso("El escalado sigue en curso.")
        return self.repositorio.retomar(
            call_id, escalada.nivel.value, CADUCIDAD_RECLAMACION_S, checkin=checkin
        )

    def _preparar(
        self, escalada: Escalada, reclamacion: Reclamacion, *, checkin: bool
    ) -> ResultadoEscalado | _Aviso:
        """Decide si se llama y, si toca, reserva la fila; no llama todavía."""
        sin_alerta = (
            reclamacion.alert_id is None
            or reclamacion.rule_id is None
            or reclamacion.severity is None
        )
        if sin_alerta and not checkin:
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
        return self._reservar(
            escalada, reclamacion, persona, destinatario, checkin=checkin
        )

    def _reservar(
        self,
        escalada: Escalada,
        reclamacion: Reclamacion,
        persona: str,
        destinatario: Destinatario,
        *,
        checkin: bool,
    ) -> ResultadoEscalado | _Aviso:
        """Reserva el siguiente intento si todos los anteriores fallaron."""
        assert (reclamacion.alert_id is None) == checkin, "alerta incoherente"
        if checkin:
            previos = self.repositorio.intentos_aviso_checkin(
                escalada.call_id, destinatario.contacto_id
            )
        else:
            previos = self.repositorio.intentos_aviso(
                reclamacion.alert_id, destinatario.contacto_id
            )
        if previos.total != previos.fallidos:
            return ResultadoEscalado.YA_AVISADA
        intento = previos.ultimo + 1
        if intento > INTENTOS_MAXIMOS:
            return ResultadoEscalado.INTENTOS_AGOTADOS
        mensaje = self._mensaje(escalada, persona, destinatario)
        token = _token_llamada(
            reclamacion.alert_id or escalada.call_id,
            destinatario.contacto_id,
            previos.con_contacto,
        )
        reserva = ReservaEscalado(
            call_id=self.nuevo_id(),
            parent_call_id=escalada.call_id,
            alert_id=reclamacion.alert_id,
            person_id=reclamacion.person_id,
            rule_id=reclamacion.rule_id,
            severity=reclamacion.severity,
            destinatario=destinatario,
            version_guion=VERSION_GUION,
            intento=intento,
        )
        if not self.repositorio.reservar_aviso(reserva):
            return ResultadoEscalado.YA_AVISADA
        return _Aviso(reserva, mensaje, token)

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

    def _llamar(
        self, call_id: str, aviso: _Aviso, *, checkin: bool
    ) -> ResultadoEscalado:
        """Llama al familiar; si falla, marca la fila, suelta la reclamación."""
        reserva = aviso.reserva
        try:
            contact_id = self.canal.iniciar_llamada(
                reserva.destinatario.telefono, aviso.mensaje, token=aviso.token
            )
        except Exception as error:
            codigo = error.codigo if isinstance(error, ErrorCanal) else None
            self._marcar_fallo(reserva.call_id, codigo or CODIGO_FALLO_INTERNO)
            self._liberar(call_id, checkin=checkin)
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

    def _liberar(self, call_id: str, *, checkin: bool) -> None:
        """Suelta la reclamación; si no puede, lo registra y no tapa el error."""
        try:
            self.repositorio.liberar(call_id, checkin=checkin)
        except ErrorBaseDatos:
            logger.error("escalado_liberacion_fallida")
