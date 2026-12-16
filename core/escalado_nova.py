"""Escalado asíncrono del check-in de Nova (lo que corre en `nova-escalado`).

La herramienta de Nova solo encola; aquí se resuelve la llamada con lo que dice
la base (nunca con la pista del evento) y se escala. El aviso llega casi siempre
después de colgar, cuando `DISCONNECTED` ya cerró la llamada: por eso se lee
también la llamada terminada y se escala como «desde el fin de llamada».
Hay una carrera posible (la llamada se cierra entre la lectura y la
reclamación): se relee una sola vez, así que `escalar_checkin` se llama como
mucho dos veces. La repetición va siempre «desde el fin de llamada»: si la
llamada acaba de cerrarse reclama de nuevo, y si sigue en curso pasa por la
retoma de una reclamación huérfana (más de 60 s) o por `EscaladoEnCurso`.
Los fallos se relanzan para que Lambda reintente. Un resultado terminal sin
aviso se registra en ERROR como `escalado_nova_sin_aviso` (código estable para
un filtro de métricas y una alarma).
"""

import logging
from typing import Protocol

from core.errores import EscaladoEnCurso
from core.escalar import ResultadoEscalado
from core.tipos import es_uuid

__all__ = ["AvisadorCheckin", "LlamadasRecientes", "ServicioEscaladoNova"]

logger = logging.getLogger(__name__)

# Resultados en los que el familiar ya ha sido avisado (ahora o antes).
_CON_AVISO = frozenset(
    {
        ResultadoEscalado.LLAMADA,
        ResultadoEscalado.LLAMADA_SIN_REGISTRO,
        ResultadoEscalado.YA_ESCALADA,
        ResultadoEscalado.YA_AVISADA,
    }
)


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
            # La fila puede no estar escrita aún: Lambda reintenta.
            logger.warning("escalado_nova_sin_llamada")
            raise EscaladoEnCurso("La llamada aún no está registrada.")
        call_id, terminada = llamada
        resultado = self._avisador.escalar_checkin(
            call_id, motivo, desde_fin_llamada=terminada
        )
        if resultado is ResultadoEscalado.YA_ESCALADA and not terminada:
            resultado = self._tras_carrera(contacto, call_id, motivo, resultado)
        if resultado not in _CON_AVISO:
            logger.error(
                "escalado_nova_sin_aviso", extra={"resultado": resultado.value}
            )
        return resultado

    def _tras_carrera(
        self,
        contacto: str,
        call_id: str,
        motivo: object,
        anterior: ResultadoEscalado,
    ) -> ResultadoEscalado:
        """Relee una sola vez y repite como fin de llamada si es la misma llamada.

        Cubre la carrera con `DISCONNECTED` (la llamada acaba de cerrarse) y la
        reclamación huérfana con la llamada aún en curso.
        """
        llamada = self._llamadas.llamada_reciente(contacto)
        if llamada is None or llamada[0] != call_id:
            return anterior
        logger.info("escalado_nova_repite_como_fin_de_llamada")
        return self._avisador.escalar_checkin(call_id, motivo, desde_fin_llamada=True)
