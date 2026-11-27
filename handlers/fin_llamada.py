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

Si E1 (el turno final de la conversación) tiene el escalado en marcha y el
aviso aún no ha salido, el servicio lanza `EscaladoEnCurso`: el handler la deja
salir sin tragarla para que Lambda reintente la invocación asíncrona (2 veces,
a ~1 y ~2 min); si la reclamación caduca entre medias, el reintento la retoma.
Solo se registra el código, sin datos.
"""

import functools
import os
from typing import Any

from aws_lambda_powertools import Logger
from aws_lambda_powertools.logging import utils as logging_utils

from adapters.aurora_fin_llamada import AuroraFinLlamada
from core.errores import (
    ErrorCallbot,
    ErrorConfiguracion,
    EscaladoEnCurso,
    EventoInvalido,
)
from core.fin_llamada import ServicioFinLlamada
from handlers.config import VAR_CONNECT_INSTANCE_ARN, fin_llamada_activa
from handlers.escalado import construir_escalador

__all__ = ["handler", "limpiar_cache"]

logger = Logger(service="callbot")
logging_utils.copy_config_to_registered_loggers(
    source_logger=logger, include={"core", "adapters"}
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
        escalador=construir_escalador(os.environ),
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
    except EscaladoEnCurso as error:
        logger.warning("fin_llamada_en_curso", extra={"codigo": error.codigo})
        raise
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
