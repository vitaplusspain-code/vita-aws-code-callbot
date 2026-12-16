"""Lambda del check-in diario: la invoca EventBridge Scheduler y llama a quien toca.

El evento (`{"origen": "horario-checkin"}`) no se usa: la hora la fija el reloj.
Sin reintentos (ni Scheduler ni Lambda): cada persona se reserva en Aurora
antes de llamarla, así que una invocación repetida no duplica llamadas. En los
logs solo van contadores, nunca nombres ni teléfonos.

El interruptor `LLAMADAS_ACTIVAS` se lee una vez por invocación y no se relee
entre llamadas del lote: es una variable de entorno y en Lambda solo cambia con
un despliegue, así que releerla no aportaría nada.
"""

import functools
import os
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from aws_lambda_powertools import Logger
from aws_lambda_powertools.logging import utils as logging_utils

from adapters.aurora_lanzador import AuroraLanzador
from adapters.connect import ConnectAdapter
from adapters.despertador import DespertadorLambda
from core.errores import ErrorCallbot
from core.lanzador import (
    VERSION_GUION_LLAMADA,
    VERSION_NOVA_LLAMADA,
    ServicioCheckin,
)
from handlers.config import (
    MODO_NOVA,
    flujo_checkin_nova,
    franja_hora_fin,
    franja_hora_inicio,
    lista_blanca_desde_entorno,
    llamadas_activas,
    modo_checkin,
)

__all__ = ["MARGEN_MS", "handler", "limpiar_cache"]

logger = Logger(service="callbot")
# El core y los adapters usan `logging` estándar: sus registros (como
# `calentar_conversacion_ok`) salen por el mismo formato y nivel que el handler.
logging_utils.copy_config_to_registered_loggers(
    source_logger=logger, include={"core", "adapters"}
)

# Con menos de esto de tiempo restante no se empieza otra llamada: cada una son
# tres accesos (reservar, Connect, guardar contacto) de hasta 10 s cada uno.
MARGEN_MS = 35_000


@functools.cache
def _servicio() -> ServicioCheckin:
    """Crea el servicio en la primera invocación (no al importar)."""
    lista_blanca = lista_blanca_desde_entorno(os.environ)
    entorno: Mapping[str, str] = os.environ
    version = VERSION_GUION_LLAMADA
    if modo_checkin(os.environ) == MODO_NOVA:
        # Modo nova: otro flujo de Connect y otra versión en la reserva.
        flujo = flujo_checkin_nova(os.environ)
        entorno = {**os.environ, "CONNECT_CONTACT_FLOW_ID": flujo}
        version = VERSION_NOVA_LLAMADA
    return ServicioCheckin(
        repositorio=AuroraLanzador.desde_entorno(os.environ),
        canal=ConnectAdapter.desde_entorno(entorno, lista_blanca),
        lista_blanca=lista_blanca,
        despertador=DespertadorLambda.desde_entorno(os.environ),
        version_guion=version,
        hora_maxima=franja_hora_fin(os.environ),
        hora_minima=franja_hora_inicio(os.environ),
    )


def limpiar_cache() -> None:
    """Olvida el servicio creado (para tests)."""
    _servicio.cache_clear()


def _ahora() -> datetime:
    return datetime.now(UTC)


def _queda_tiempo(context: object) -> bool:
    """Hay margen para otra llamada; sin contexto de Lambda, siempre."""
    restante = getattr(context, "get_remaining_time_in_millis", None)
    return restante is None or restante() > MARGEN_MS


@logger.inject_lambda_context(log_event=False)
def handler(event: object, context: object) -> dict[str, Any]:
    """Lanza las llamadas del check-in que tocan ahora."""
    if not llamadas_activas(os.environ):
        logger.warning("checkin_desactivado")
        return {"estado": "desactivado"}
    try:
        resumen = _servicio().lanzar(_ahora(), lambda: _queda_tiempo(context))
    except ErrorCallbot as error:
        logger.error("checkin_fallido", extra={"codigo": error.codigo})
        raise
    except Exception as error:
        logger.error("checkin_error_inesperado", extra={"tipo": type(error).__name__})
        raise
    logger.info("checkin_procesado", extra=resumen.como_dict())
    return {"estado": "ok", **resumen.como_dict()}
