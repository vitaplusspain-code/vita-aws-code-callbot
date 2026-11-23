"""Caso de uso común de las entradas por `alert_id` (HTTP y SNS)."""

import functools
import os

from aws_lambda_powertools import Logger

from adapters.aurora import AuroraAdapter
from adapters.connect import ConnectAdapter
from core.avisar import Desenlace, ServicioAviso
from core.errores import DatosInvalidos
from handlers.config import lista_blanca_desde_entorno, reglas_desde_entorno

__all__ = ["avisar_alerta", "limpiar_cache", "servicio_aviso"]

logger = Logger(service="callbot")


@functools.cache
def servicio_aviso() -> ServicioAviso:
    """Crea el servicio de la ruta `alert_id` en la primera petición.

    `functools.cache` no guarda las excepciones: si falla, se reintenta.
    """
    return ServicioAviso(
        repositorio=AuroraAdapter.desde_entorno(os.environ),
        canal=ConnectAdapter.desde_entorno(os.environ),
        lista_blanca=lista_blanca_desde_entorno(os.environ),
        reglas=reglas_desde_entorno(os.environ),
    )


def limpiar_cache() -> None:
    """Olvida el servicio creado (para tests)."""
    servicio_aviso.cache_clear()


def avisar_alerta(alert_id: str) -> Desenlace | None:
    """Avisa de la alerta y lo registra; `None` si sus datos están mal formados.

    Los datos mal formados no se reintentan (no sirve de nada). Los demás
    errores se propagan: decide cada entrada qué hacer con ellos.
    """
    try:
        desenlace = servicio_aviso().avisar(alert_id)
    except DatosInvalidos:
        logger.error(
            "aviso_fallido",
            extra={"codigo": DatosInvalidos.codigo, "alert_id": alert_id},
        )
        return None
    logger.info(
        "aviso_procesado",
        extra={"resultado": desenlace.resultado.value, "alert_id": alert_id},
    )
    return desenlace
