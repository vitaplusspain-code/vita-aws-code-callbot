"""Escalado asíncrono del check-in de Nova (lo que corre en `nova-escalado`).

La herramienta de Nova solo encola; aquí se resuelve la llamada con lo que dice
la base (nunca con la pista del evento) y se escala. El aviso llega casi siempre
después de colgar, cuando `DISCONNECTED` ya cerró la llamada: por eso se lee
también la llamada terminada y se escala como «desde el fin de llamada».
Hay una carrera posible (la llamada se cierra entre la lectura y la
reclamación): se relee una sola vez, así que `escalar_checkin` se llama como
mucho dos veces. Los fallos se relanzan para que Lambda reintente.
"""

import logging
from typing import Protocol

from core.escalar import ResultadoEscalado
from core.tipos import es_uuid

__all__ = ["AvisadorCheckin", "LlamadasRecientes", "ServicioEscaladoNova"]

logger = logging.getLogger(__name__)


class LlamadasRecientes(Protocol):
    """Lectura del check-in reciente de un contacto."""

    def llamada_reciente(self, contacto_id: str) -> tuple[str, bool] | None:
        """`(call_id, terminada)` del check-in reciente de ese contacto."""


class AvisadorCheckin(Protocol):
    """Parte de `ServicioEscalado` que usa el escalado asíncrono."""

    def escalar_checkin(
        self, call_id: str, motivo: object, *, desde_fin_llamada: bool = False
    ) -> ResultadoEscalado:
        """Escala el check-in al familiar."""


class ServicioEscaladoNova:
    """Resuelve la llamada del contacto y escala con una relectura acotada."""

    def __init__(self, llamadas: LlamadasRecientes, avisador: AvisadorCheckin) -> None:
        """Recibe los puertos."""
        self._llamadas = llamadas
        self._avisador = avisador

    def procesar(self, contacto_id: object, motivo: object) -> ResultadoEscalado:
        """Escala el check-in reciente del contacto; relanza los fallos."""
        if not es_uuid(contacto_id):
            logger.warning("escalado_nova_contacto_invalido")
            return ResultadoEscalado.NO_APLICA
        contacto = str(contacto_id).lower()
        llamada = self._llamadas.llamada_reciente(contacto)
        if llamada is None:
            logger.warning("escalado_nova_sin_llamada")
            return ResultadoEscalado.NO_APLICA
        call_id, terminada = llamada
        resultado = self._avisador.escalar_checkin(
            call_id, motivo, desde_fin_llamada=terminada
        )
        if resultado is ResultadoEscalado.YA_ESCALADA and not terminada:
            return self._tras_carrera(contacto, call_id, motivo, resultado)
        return resultado

    def _tras_carrera(
        self,
        contacto: str,
        call_id: str,
        motivo: object,
        anterior: ResultadoEscalado,
    ) -> ResultadoEscalado:
        """Relee una sola vez: si la llamada acaba de cerrarse, repite como fin."""
        llamada = self._llamadas.llamada_reciente(contacto)
        if llamada is None or llamada != (call_id, True):
            return anterior
        logger.info("escalado_nova_carrera_con_fin_de_llamada")
        return self._avisador.escalar_checkin(call_id, motivo, desde_fin_llamada=True)
