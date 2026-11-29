"""Lambda de la extracción: la dispara la transcripción lista de una llamada.

Admite un objeto nuevo en S3 (`Analysis/Voice/...`) o un evento de regla de
Contact Lens (ver `core/evento_extraccion.py`). Para cada contacto busca la
llamada, lee la transcripción, pasa la red de seguridad de riesgo, llama al
modelo, valida y escribe con `question_version = 'nova-v1'`. Si hay riesgo, de
momento solo se registra en `callbot_risk_signal` y en el log con el marcador
`RIESGO_EN_TRANSCRIPCION`: el escalado lo conecta otra rama.

Un evento mal formado o una transcripción ilegible se descartan (reintentar no
lo arregla); cualquier otro fallo se relanza para que Lambda reintente (la
escritura es idempotente). En los logs solo van contadores y estados.
"""

import functools
import os
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from aws_lambda_powertools import Logger
from aws_lambda_powertools.logging import utils as logging_utils

from adapters.aurora_extraccion import AuroraExtraccion
from adapters.extractor_bedrock import ExtractorBedrock
from adapters.transcripciones_s3 import VAR_CENSURADA, TranscripcionesS3
from core.errores import ErrorCallbot, EventoInvalido, TranscripcionInvalida
from core.evento_extraccion import SolicitudExtraccion, solicitudes_de_evento
from core.extraer import ServicioExtraccion

__all__ = ["handler", "limpiar_cache"]

logger = Logger(service="callbot")
logging_utils.copy_config_to_registered_loggers(
    source_logger=logger, include={"core", "adapters"}
)


@dataclass(frozen=True)
class _Dependencias:
    servicio: ServicioExtraccion
    lector: TranscripcionesS3


@functools.cache
def _dependencias() -> _Dependencias:
    """Crea los adaptadores en la primera invocación (no al importar)."""
    lector = TranscripcionesS3.desde_entorno(os.environ)
    servicio = ServicioExtraccion(
        repositorio=AuroraExtraccion.desde_entorno(os.environ),
        lector=lector,
        extractor=ExtractorBedrock.desde_entorno(os.environ),
    )
    return _Dependencias(servicio, lector)


def limpiar_cache() -> None:
    """Olvida las dependencias creadas (para tests)."""
    _dependencias.cache_clear()


def _censurada(entorno: Mapping[str, str]) -> bool:
    return entorno.get(VAR_CENSURADA, "").strip().lower() == "true"


def _clave(solicitud: SolicitudExtraccion, lector: TranscripcionesS3) -> str:
    """Clave del análisis: la del evento o, si no la trae, la buscada en S3."""
    if solicitud.clave is not None:
        return solicitud.clave
    if solicitud.dia is None:  # no ocurre con `solicitudes_de_evento`
        raise EventoInvalido("Solicitud sin clave ni día.")
    return lector.localizar(solicitud.contacto_id, solicitud.dia)


def _procesar(solicitud: SolicitudExtraccion, dependencias: _Dependencias) -> str:
    clave = _clave(solicitud, dependencias.lector)
    try:
        resumen = dependencias.servicio.procesar(solicitud.contacto_id, clave)
    except TranscripcionInvalida as error:
        logger.error(
            "extraccion_transcripcion_invalida", extra={"codigo": error.codigo}
        )
        return TranscripcionInvalida.codigo
    logger.info(
        "extraccion_procesada",
        extra={
            "estado": resumen.estado.value,
            "observaciones": resumen.observaciones,
            "descartadas": resumen.descartadas,
            "riesgos": list(resumen.riesgos),
        },
    )
    return resumen.estado.value


@logger.inject_lambda_context(log_event=False)
def handler(event: object, context: object) -> dict[str, Any]:
    """Extrae los datos de cada transcripción que anuncia el evento."""
    try:
        solicitudes = solicitudes_de_evento(event, censurada=_censurada(os.environ))
    except EventoInvalido as error:
        logger.warning("extraccion_evento_invalido", extra={"codigo": error.codigo})
        return {"estado": "evento_invalido", "resultados": []}
    try:
        dependencias = _dependencias()
        resultados = [_procesar(s, dependencias) for s in solicitudes]
    except ErrorCallbot as error:
        logger.error("extraccion_fallida", extra={"codigo": error.codigo})
        raise
    except Exception as error:
        logger.error(
            "extraccion_error_inesperado", extra={"tipo": type(error).__name__}
        )
        raise
    return {"estado": "procesado", "resultados": resultados}
