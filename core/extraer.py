"""Extracción posterior a la llamada: de la transcripción a los datos.

Orden pensado para no perder lo importante: primero la clave de la transcripción
y la red de seguridad de riesgo (sin modelo), y solo después el modelo. Si el
modelo falla, el riesgo ya está guardado y el reintento repite lo demás sin
duplicar (las escrituras son idempotentes).
"""

import logging
from dataclasses import dataclass
from enum import StrEnum

from core.extraccion import validar_salida
from core.puertos_extraccion import (
    ExtractorLLM,
    LectorTranscripcion,
    RepositorioExtraccion,
)
from core.riesgo import TipoRiesgo
from core.riesgo_transcripcion import senales_de_transcripcion

__all__ = ["EstadoExtraccion", "ResumenExtraccion", "ServicioExtraccion"]

logger = logging.getLogger(__name__)

# Marcador fácil de buscar en los logs mientras el escalado no esté conectado.
MARCADOR_RIESGO = "RIESGO_EN_TRANSCRIPCION"


class EstadoExtraccion(StrEnum):
    """Cómo terminó la extracción."""

    EXTRAIDA = "extraida"
    SIN_HABLA = "sin_habla"
    LLAMADA_DESCONOCIDA = "llamada_desconocida"
    ANALISIS_NO_COMPLETADO = "analisis_no_completado"


@dataclass(frozen=True)
class ResumenExtraccion:
    """Lo que se devuelve al handler: solo contadores y tipos, sin textos."""

    estado: EstadoExtraccion
    observaciones: int = 0
    descartadas: int = 0
    riesgos: tuple[str, ...] = ()


class ServicioExtraccion:
    """Orquesta lectura, red de seguridad, modelo, validación y escritura."""

    def __init__(
        self,
        repositorio: RepositorioExtraccion,
        lector: LectorTranscripcion,
        extractor: ExtractorLLM,
    ) -> None:
        """Recibe los puertos ya construidos."""
        self._repositorio = repositorio
        self._lector = lector
        self._extractor = extractor

    def procesar(self, contacto_id: str, clave: str) -> ResumenExtraccion:
        """Extrae los datos de la transcripción guardada en `clave`."""
        llamada = self._repositorio.llamada_por_contacto(contacto_id)
        if llamada is None:
            logger.warning("extraccion_llamada_desconocida")
            return ResumenExtraccion(EstadoExtraccion.LLAMADA_DESCONOCIDA)
        transcripcion = self._lector.leer(clave)
        if not transcripcion.completada:
            logger.warning(
                "extraccion_analisis_no_completado",
                extra={"estado": transcripcion.estado_analisis},
            )
            return ResumenExtraccion(EstadoExtraccion.ANALISIS_NO_COMPLETADO)
        self._repositorio.guardar_transcripcion(llamada, clave)
        senales = senales_de_transcripcion(transcripcion)
        riesgos = tuple(s.kind.value for s in senales)
        if senales:
            self._repositorio.guardar_riesgo(llamada, senales)
            # De momento solo se registra: el escalado lo conecta otra rama.
            logger.warning(MARCADOR_RIESGO, extra={"tipos": list(riesgos)})
        if not transcripcion.frases_mayor():
            return ResumenExtraccion(EstadoExtraccion.SIN_HABLA, riesgos=riesgos)
        catalogo = self._repositorio.catalogo()
        salida = self._extractor.extraer(transcripcion, catalogo)
        resultado = validar_salida(salida, catalogo, transcripcion)
        sin_frases = any(s.kind is TipoRiesgo.SELF_HARM for s in senales)
        self._repositorio.guardar_extraccion(llamada, resultado, sin_frases=sin_frases)
        return ResumenExtraccion(
            EstadoExtraccion.EXTRAIDA,
            len(resultado.observaciones),
            resultado.descartadas,
            riesgos,
        )
