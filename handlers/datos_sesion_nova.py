"""Lambda `vita-dev-callbot-nova-datos-sesion`: datos de la persona para Nova.

La invoca el flujo de Connect (bloque «AWS Lambda function») justo después del
bloque «Connect assistant». Con el `ContactId` del evento busca el check-in en
curso, marca `answered_at` y escribe los datos de la persona en la sesión del
asistente (`UpdateSessionData`). Devuelve al flujo `{"resultado": ...}` con
`ok`, `sin_llamada` o `error` (Connect solo admite cadenas) y nunca lanza: si
falla, el flujo sigue con el prompt vacío. Variables de entorno: `DB_*` y
`CONNECT_INSTANCE_ID`. En los logs no va ningún dato personal.
"""

import functools
import os
import re

from aws_lambda_powertools import Logger
from aws_lambda_powertools.logging import utils as logging_utils

from adapters.aurora_nova import AuroraNova
from adapters.connect_sesion import SesionConnect
from core.sesion_nova import ResultadoSesion, ServicioDatosSesion

__all__ = ["contacto_de_evento", "handler", "instancia_de_arn", "limpiar_cache"]

logger = Logger(service="callbot")
logging_utils.copy_config_to_registered_loggers(
    source_logger=logger, include={"core", "adapters"}
)

_VAR_INSTANCIA = "CONNECT_INSTANCE_ID"
_INSTANCIA = re.compile(r":instance/([^/]+)")


def instancia_de_arn(arn: object) -> str | None:
    """Id de la instancia de un ARN `...:instance/<id>`, o `None`."""
    encontrado = _INSTANCIA.search(arn) if isinstance(arn, str) else None
    return encontrado[1].lower() if encontrado else None


def contacto_de_evento(event: object) -> tuple[str | None, str | None]:
    """`(instancia, contacto)` del evento estándar de Connect.

    Forma: `Details.ContactData.ContactId` e `InstanceARN`. Cualquier otra
    forma da `(None, None)`.
    """
    detalle = event.get("Details") if isinstance(event, dict) else None
    datos = detalle.get("ContactData") if isinstance(detalle, dict) else None
    if not isinstance(datos, dict):
        return None, None
    contacto = datos.get("ContactId")
    contacto = contacto if isinstance(contacto, str) else None
    return instancia_de_arn(datos.get("InstanceARN")), contacto


@functools.cache
def _servicio() -> ServicioDatosSesion:
    """Crea el servicio en la primera invocación (no al importar)."""
    return ServicioDatosSesion(
        AuroraNova.desde_entorno(os.environ), SesionConnect.desde_entorno(os.environ)
    )


def limpiar_cache() -> None:
    """Olvida el servicio creado (para tests)."""
    _servicio.cache_clear()


def _resolver(event: object) -> ResultadoSesion:
    """Resultado para el evento; las instancias ajenas no se atienden."""
    instancia, contacto = contacto_de_evento(event)
    propia = os.environ.get(_VAR_INSTANCIA, "").strip().lower()
    if instancia is not None and propia and instancia != propia:
        logger.warning("nova_sesion_instancia_ajena")
        return ResultadoSesion.SIN_LLAMADA
    return _servicio().preparar(contacto)


@logger.inject_lambda_context(log_event=False)
def handler(event: object, context: object) -> dict[str, str]:
    """Escribe los datos de la persona en la sesión del asistente."""
    try:
        resultado = _resolver(event)
    except Exception as error:  # nunca lanza hacia Connect (falta de config...)
        logger.error("nova_sesion_error", extra={"tipo": type(error).__name__})
        resultado = ResultadoSesion.ERROR
    return {"resultado": resultado.value}
