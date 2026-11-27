"""Lambda del fin de llamada: la invoca una regla de EventBridge de Connect.

Recibe el evento `DISCONNECTED` de cada contacto de voz y cierra en Aurora la
llamada saliente que no cerró la conversación (`no_answer`, `busy`, `failed`
o `answered` sin habla). Un evento mal formado se descarta (reintentarlo no lo
arregla); un fallo de la base se relanza para que EventBridge reintente: el
cierre es idempotente. En los logs solo van contadores y el estado: nunca el
evento, el contacto, la llamada ni teléfonos.

El escalado al familiar (`core/escalar.py`) solo llama con `LLAMADAS_ACTIVAS`
igual a `true`; en cualquier otro caso solo deja constancia
(`escalado_desactivado`). Si el escalado falla se registra (`escalado_fallido`)
y se relanza: el reintento de EventBridge vuelve a escalar, porque el servicio
suelta la reclamación cuando no salió ningún aviso.
"""

import functools
import os
from typing import Any

from aws_lambda_powertools import Logger
from aws_lambda_powertools.logging import utils as logging_utils

from adapters.aurora_escalado import AuroraEscalado
from adapters.aurora_fin_llamada import AuroraFinLlamada
from adapters.connect import ConnectAdapter
from core.errores import ErrorCallbot, ErrorConfiguracion, EventoInvalido
from core.escalar import EscaladorDesactivado, ServicioEscalado
from core.fin_llamada import Escalador, ServicioFinLlamada
from handlers.config import (
    VAR_CONNECT_INSTANCE_ARN,
    fin_llamada_activa,
    lista_blanca_desde_entorno,
    llamadas_activas,
)

__all__ = ["handler", "limpiar_cache"]

logger = Logger(service="callbot")
logging_utils.copy_config_to_registered_loggers(
    source_logger=logger, include={"core", "adapters"}
)


def _escalador() -> Escalador:
    """Escalador real con `LLAMADAS_ACTIVAS=true`; si no, solo registro.

    Con el interruptor encendido falta alguna variable de Connect, de Aurora o
    la lista blanca: `ErrorConfiguracion` (falla cerrado, no cae al registro).
    """
    if not llamadas_activas(os.environ):
        return EscaladorDesactivado()
    return ServicioEscalado(
        repositorio=AuroraEscalado.desde_entorno(os.environ),
        canal=ConnectAdapter.desde_entorno(os.environ),
        lista_blanca=lista_blanca_desde_entorno(os.environ),
    )


@functools.cache
def _servicio() -> ServicioFinLlamada:
    """Crea el servicio en la primera invocación (no al importar).

    Exige el ARN de la instancia de Connect: solo se cierran llamadas de
    esa instancia, aunque otra regla enviara eventos a esta Lambda.
    """
    instancia = os.environ.get(VAR_CONNECT_INSTANCE_ARN, "").strip()
    if not instancia:
        raise ErrorConfiguracion(f"Falta la variable {VAR_CONNECT_INSTANCE_ARN}.")
    return ServicioFinLlamada(
        repositorio=AuroraFinLlamada.desde_entorno(os.environ),
        escalador=_escalador(),
        instancia_arn=instancia,
    )


def limpiar_cache() -> None:
    """Olvida el servicio creado (para tests)."""
    _servicio.cache_clear()


@logger.inject_lambda_context(log_event=False)
def handler(event: object, context: object) -> dict[str, Any]:
    """Cierra la llamada del contacto que Connect acaba de desconectar."""
    if not fin_llamada_activa(os.environ):
        logger.warning("fin_llamada_desactivado")
        return {"estado": "desactivado"}
    try:
        estado = _servicio().procesar(event)
    except EventoInvalido as error:
        logger.warning("fin_llamada_evento_invalido", extra={"codigo": error.codigo})
        return {"estado": "evento_invalido"}
    except ErrorCallbot as error:
        logger.error("fin_llamada_fallida", extra={"codigo": error.codigo})
        raise
    except Exception as error:
        logger.error(
            "fin_llamada_error_inesperado", extra={"tipo": type(error).__name__}
        )
        raise
    logger.info("fin_llamada_procesada", extra={"estado": estado.value})
    return {"estado": estado.value}
