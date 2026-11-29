"""Caso de uso común de las entradas por `alert_id` (HTTP y SNS)."""

import functools
import os

from aws_lambda_powertools import Logger

from adapters.aurora import AuroraAdapter
from adapters.connect import ConnectAdapter
from core.atender_alerta import ServicioAlerta
from core.avisar import Desenlace, ServicioAviso
from core.errores import DatosInvalidos, ErrorConfiguracion
from core.puertos import RepositorioAlertas
from handlers.config import (
    VAR_FLUJO_CONVERSACION,
    fin_noche,
    inicio_noche,
    lista_blanca_desde_entorno,
    noche_p3_activa,
    protocolos_activos,
    reglas_desde_entorno,
)

__all__ = ["avisar_alerta", "limpiar_cache", "servicio_alerta", "servicio_aviso"]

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


@functools.cache
def servicio_alerta() -> ServicioAlerta:
    """Crea el servicio del modo protocolo en la primera petición.

    Comparte con `servicio_aviso` el repositorio y la lista blanca. La llamada a
    la persona usa una segunda instancia de `ConnectAdapter` con el flujo de
    conversación (`CONNECT_FLUJO_CONVERSACION_ID`).
    """
    aviso = servicio_aviso()
    repositorio = aviso.repositorio
    if not isinstance(repositorio, RepositorioAlertas):
        raise ErrorConfiguracion("El repositorio no admite el modo protocolo.")
    entorno = {
        **os.environ,
        "CONNECT_CONTACT_FLOW_ID": os.environ[VAR_FLUJO_CONVERSACION].strip(),
    }
    return ServicioAlerta(
        repositorio=repositorio,
        canal=ConnectAdapter.desde_entorno(entorno, aviso.lista_blanca),
        lista_blanca=aviso.lista_blanca,
        aviso=aviso,
        reglas=aviso.reglas,
        protocolos_activos=protocolos_activos(os.environ),
        inicio_noche=inicio_noche(os.environ),
        fin_noche=fin_noche(os.environ),
        noche_p3_activa=noche_p3_activa(os.environ),
    )


def limpiar_cache() -> None:
    """Olvida los servicios creados (para tests)."""
    servicio_aviso.cache_clear()
    servicio_alerta.cache_clear()


def avisar_alerta(alert_id: str) -> Desenlace | None:
    """Avisa de la alerta y lo registra; `None` si sus datos están mal formados.

    Los datos mal formados no se reintentan (no sirve de nada). Los demás
    errores se propagan: decide cada entrada qué hacer con ellos.
    """
    try:
        if protocolos_activos(os.environ):
            desenlace = servicio_alerta().atender(alert_id)
        else:
            desenlace = servicio_aviso().avisar(alert_id)
    except DatosInvalidos:
        logger.error(
            "aviso_fallido",
            extra={"codigo": DatosInvalidos.codigo, "alert_id": alert_id},
        )
        return None
    extra = {"resultado": desenlace.resultado.value, "alert_id": alert_id}
    if desenlace.motivo_directo is not None:
        extra["motivo_directo"] = desenlace.motivo_directo
    logger.info("aviso_procesado", extra=extra)
    return desenlace
