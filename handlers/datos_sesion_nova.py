"""Lambda `vita-dev-callbot-nova-datos-sesion`: datos de la persona para Nova.

La invoca el flujo de Connect (bloque «AWS Lambda function») justo después del
bloque «Connect assistant». Con el `ContactId` del evento busca el check-in en
curso, marca `answered_at` y escribe los datos de la persona en la sesión del
asistente (`UpdateSessionData`). Antes despierta Aurora en segundo plano
(`nova-escalado`, asíncrona y sin esperar) para que una emergencia a mitad de la
llamada no se encuentre la base dormida. Devuelve al flujo `{"resultado": ...}` con
`ok`, `sin_llamada` o `error` (Connect solo admite cadenas) y nunca lanza: si
falla, el flujo sigue con el prompt vacío. Variables de entorno: `DB_*`,
`ESCALADO_FUNCION_ARN` (opcional aquí: sin ella no se despierta) y
`CONNECT_INSTANCE_ID` (obligatoria: el evento debe traer el `InstanceARN` de esa
instancia). Con menos de 1,5 s por delante no empieza otra llamada. En los logs no
va ningún dato personal.
"""

import functools
import os

from aws_lambda_powertools import Logger
from aws_lambda_powertools.logging import utils as logging_utils

from adapters.aurora_nova import AuroraNova
from adapters.cola_escalado import CONFIG_DESPERTAR, ColaEscaladoLambda
from adapters.connect_sesion import SesionConnect
from core.errores import ErrorConfiguracion
from core.sesion_nova import ColaEscalado, ResultadoSesion, ServicioDatosSesion
from handlers.evento_connect import contacto_de_evento, instancia_permitida

__all__ = ["handler", "limpiar_cache", "precalentar"]

logger = Logger(service="callbot")
logging_utils.copy_config_to_registered_loggers(
    source_logger=logger, include={"core", "adapters"}
)


def _cola() -> ColaEscalado | None:
    """Cola para despertar Aurora; sin configuración se sigue sin despertar."""
    try:
        return ColaEscaladoLambda.desde_entorno(os.environ, CONFIG_DESPERTAR)
    except ErrorConfiguracion:
        logger.warning("nova_sesion_sin_despertador")
        return None


@functools.cache
def _servicio() -> ServicioDatosSesion:
    """Crea el servicio en la primera invocación (no al importar)."""
    return ServicioDatosSesion(
        AuroraNova.desde_entorno(os.environ),
        SesionConnect.desde_entorno(os.environ),
        _cola(),
    )


def precalentar() -> None:
    """Crea el servicio y los clientes al arrancar, fuera de la ruta crítica.

    Sin configuración (tests, otra región) no hace nada: ya fallará, y se
    registrará, en la primera invocación.
    """
    try:
        _servicio()
    except Exception:  # la configuración se comprueba de verdad al invocar
        logger.info("nova_sesion_sin_precalentar")


def limpiar_cache() -> None:
    """Olvida el servicio creado (para tests)."""
    _servicio.cache_clear()


def _resolver(event: object, context: object) -> ResultadoSesion:
    """Resultado para el evento; sin instancia propia en el evento no se atiende."""
    instancia, contacto = contacto_de_evento(event)
    if not instancia_permitida(instancia, os.environ):
        logger.warning("nova_sesion_instancia_no_permitida")
        return ResultadoSesion.SIN_LLAMADA
    restante = getattr(context, "get_remaining_time_in_millis", None)
    return _servicio().preparar(contacto, restante)


@logger.inject_lambda_context(log_event=False)
def handler(event: object, context: object) -> dict[str, str]:
    """Escribe los datos de la persona en la sesión del asistente."""
    try:
        resultado = _resolver(event, context)
    except Exception as error:  # nunca lanza hacia Connect (falta de config...)
        logger.error("nova_sesion_error", extra={"tipo": type(error).__name__})
        resultado = ResultadoSesion.ERROR
    return {"resultado": resultado.value}


precalentar()
