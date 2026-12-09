"""Servicio del modo protocolo: de un `alert_id` a una llamada a la persona.

Si la alerta tiene protocolo activo (caída, inactividad, geocerca) se llama a
la persona con el flujo de conversación; si no (SOS, otras reglas), se avisa al
familiar como siempre con `ServicioAviso`. Cualquier descarte o fallo del canal
acaba en el aviso directo al familiar: nunca puede perderse una caída.

Orden: registrar la recepción, leer la alerta, buscar su protocolo, filtrar por
antigüedad, aplicar el horario nocturno (decisión 50), exigir el consentimiento
`calls`, el móvil del perfil y la lista blanca, reservar la fila de la llamada
y, solo entonces, llamar. La reserva es atómica por alerta: una doble entrega de
SNS produce una sola llamada a la persona y no avisa dos veces al familiar.
"""

import logging
from collections.abc import Callable, Collection
from dataclasses import dataclass
from datetime import UTC, datetime, time

from core.alerta import Alerta, ReglasAviso, es_reciente
from core.avisar import (
    CODIGO_FALLO_INTERNO,
    Desenlace,
    Resultado,
    ServicioAviso,
    _uuid_nuevo,
    _validar_alert_id,
)
from core.errores import ErrorBaseDatos, ErrorCanal
from core.horario_alertas import (
    HORA_FIN_NOCHE,
    HORA_INICIO_NOCHE,
    llamar_a_la_persona,
)
from core.lanzador import PERMISO_LLAMADAS, CanalCheckin
from core.lista_blanca import ListaBlanca
from core.protocolos.catalogo import protocolo_para_alerta
from core.protocolos.modelo import Protocolo
from core.puertos import RepositorioAlertas, ReservaProtocolo

__all__ = [
    "CODIGO_INACTIVIDAD_NOCTURNA",
    "MOTIVO_ERROR_INESPERADO",
    "MOTIVO_FALLO_CANAL",
    "MOTIVO_FALLO_RESERVA",
    "MOTIVO_FUERA_LISTA_BLANCA",
    "MOTIVO_SIN_CONSENTIMIENTO",
    "MOTIVO_SIN_MOVIL",
    "PERMISO_LLAMADAS",
    "ServicioAlerta",
]

logger = logging.getLogger(__name__)

# `callbot_call.error_code` de la inactividad que solo se registra de noche.
CODIGO_INACTIVIDAD_NOCTURNA = "inactividad_nocturna"

# Por qué no se llamó a la persona y se avisó directamente al familiar.
MOTIVO_SIN_CONSENTIMIENTO = "sin_consentimiento_llamadas"
MOTIVO_SIN_MOVIL = "sin_movil"
MOTIVO_FUERA_LISTA_BLANCA = "fuera_lista_blanca"
MOTIVO_FALLO_RESERVA = "fallo_reserva"
MOTIVO_FALLO_CANAL = "fallo_canal"
MOTIVO_ERROR_INESPERADO = "error_inesperado"


def _ahora() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True)
class ServicioAlerta:
    """Orquesta el modo protocolo contra los puertos; no sabe nada de AWS."""

    repositorio: RepositorioAlertas
    canal: CanalCheckin
    lista_blanca: ListaBlanca
    aviso: ServicioAviso
    reglas: ReglasAviso
    protocolos_activos: Collection[str]
    ahora: Callable[[], datetime] = _ahora
    nuevo_id: Callable[[], str] = _uuid_nuevo
    inicio_noche: time = HORA_INICIO_NOCHE
    fin_noche: time = HORA_FIN_NOCHE
    # MVP (decisión 60): P3 llama a cualquier hora; en producción, `True`.
    noche_p3_activa: bool = False

    def _llama_a_esta_hora(self, codigo_protocolo: str) -> bool:
        return llamar_a_la_persona(
            codigo_protocolo,
            self.ahora(),
            self.inicio_noche,
            self.fin_noche,
            noche_activa=self.noche_p3_activa,
        )

    def atender(self, alert_id: str) -> Desenlace:
        """Llama a la persona si la alerta tiene protocolo; si no, al familiar.

        Lanza `AvisoInvalido` si `alert_id` no es un UUID. Los `ErrorBaseDatos`
        anteriores a la reserva se propagan (SNS reintenta, y sin Aurora tampoco
        funcionaría el aviso directo).
        """
        alert_id = _validar_alert_id(alert_id)
        self.repositorio.registrar_recepcion(alert_id)
        alerta = self.repositorio.alerta_abierta(alert_id)
        if alerta is None:
            return Desenlace(Resultado.NO_ABIERTA)
        protocolo = protocolo_para_alerta(
            alerta.rule_id, alerta.tipo_alerta, self.protocolos_activos
        )
        if protocolo is None:
            return self.aviso.avisar_alerta_leida(alerta)
        if not es_reciente(alerta, self.reglas):
            return Desenlace(Resultado.ANTIGUA)
        if not self._llama_a_esta_hora(protocolo.codigo):
            return self._registrar_de_noche(alerta, protocolo)
        return self._llamar_a_la_persona(alerta, protocolo)

    def _directo(self, alerta: Alerta, motivo: str) -> Desenlace:
        """Aviso directo al familiar; la gravedad no filtra en el modo protocolo."""
        logger.info("protocolo_aviso_directo", extra={"motivo": motivo})
        desenlace = self.aviso.avisar_alerta_leida(alerta, omitir_gravedad=True)
        return Desenlace(
            desenlace.resultado,
            desenlace.contact_id,
            desenlace.codigo_error,
            motivo_directo=motivo,
        )

    def _registrar_de_noche(self, alerta: Alerta, protocolo: Protocolo) -> Desenlace:
        """Inactividad de noche: se anota (log y fila) y no se llama a nadie.

        La fila lleva `outcome = failed` y `error_code = inactividad_nocturna`
        (lo que permite la 0015 sin migración nueva). Sin móvil no hay fila que
        crear: solo queda el log.
        """
        logger.info("inactividad_nocturna_registrada")
        telefono = self.repositorio.movil_de_persona(alerta.person_id)
        if telefono is None:
            return Desenlace(Resultado.INACTIVIDAD_NOCTURNA)
        reserva = self._reserva(alerta, protocolo, telefono)
        try:
            if self.repositorio.reservar_llamada_protocolo(reserva):
                self.repositorio.registrar_fallo(
                    reserva.call_id, CODIGO_INACTIVIDAD_NOCTURNA
                )
        except ErrorBaseDatos:
            logger.warning("inactividad_nocturna_sin_registrar")
        return Desenlace(Resultado.INACTIVIDAD_NOCTURNA)

    def _reserva(
        self, alerta: Alerta, protocolo: Protocolo, telefono: str
    ) -> ReservaProtocolo:
        return ReservaProtocolo(
            call_id=self.nuevo_id(),
            alerta=alerta,
            proposito=protocolo.proposito,
            telefono=telefono,
            version_guion=protocolo.version,
        )

    def _llamar_a_la_persona(self, alerta: Alerta, protocolo: Protocolo) -> Desenlace:
        """Filtros, reserva y llamada; cualquier descarte acaba en el familiar."""
        if not self.repositorio.tiene_consentimiento(
            alerta.person_id, PERMISO_LLAMADAS
        ):
            return self._directo(alerta, MOTIVO_SIN_CONSENTIMIENTO)
        telefono = self.repositorio.movil_de_persona(alerta.person_id)
        if telefono is None:
            return self._directo(alerta, MOTIVO_SIN_MOVIL)
        if not self.lista_blanca.permite(telefono):
            return self._directo(alerta, MOTIVO_FUERA_LISTA_BLANCA)
        reserva = self._reserva(alerta, protocolo, telefono)
        try:
            reservada = self.repositorio.reservar_llamada_protocolo(reserva)
        except ErrorBaseDatos:
            return self._directo(alerta, MOTIVO_FALLO_RESERVA)
        if not reservada:
            return Desenlace(Resultado.PROTOCOLO_YA_RESERVADA)
        return self._iniciar(alerta, reserva)

    def _iniciar(self, alerta: Alerta, reserva: ReservaProtocolo) -> Desenlace:
        """Llama con el flujo de conversación; si el canal falla, avisa al familiar."""
        try:
            contact_id = self.canal.iniciar_llamada_checkin(
                reserva.telefono, reserva.call_id
            )
        except ErrorCanal as error:
            self._marcar_fallo(reserva.call_id, error.codigo)
            return self._directo(alerta, MOTIVO_FALLO_CANAL)
        except Exception as error:  # una caída no puede quedarse sin aviso
            logger.error(
                "protocolo_error_inesperado", extra={"tipo": type(error).__name__}
            )
            self._marcar_fallo(reserva.call_id, CODIGO_FALLO_INTERNO)
            return self._directo(alerta, MOTIVO_ERROR_INESPERADO)
        try:
            self.repositorio.registrar_contacto(reserva.call_id, contact_id)
        except ErrorBaseDatos:
            return Desenlace(
                Resultado.PROTOCOLO_LLAMADA_SIN_REGISTRO, contact_id=contact_id
            )
        return Desenlace(Resultado.PROTOCOLO_LLAMADA, contact_id=contact_id)

    def _marcar_fallo(self, call_id: str, codigo: str) -> None:
        """Marca la reserva como fallida; si Aurora no lo guarda, se sigue."""
        try:
            self.repositorio.registrar_fallo(call_id, codigo)
        except ErrorBaseDatos:
            logger.warning("protocolo_fallo_sin_registrar")
