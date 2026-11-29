"""Lambda `vita-dev-callbot-nova-herramientas`: escalado desde Nova.

Dos formas de invocación, un mismo servicio:

- **Flujo de Connect**, tras la herramienta Return to Control «emergencia»
  (`Parameters.accion = emergencia`): escala con el motivo `riesgo` (E1, urgente)
  la llamada del `ContactId`. Devuelve `{"resultado": ...}` (solo cadenas).
- **Herramienta MCP «escalar»** (Gateway MCP): argumentos `motivo` y `llamada`
  (el `connect_contact_id`, clave `contacto` de los datos de sesión). Devuelve
  un texto corto para el modelo.

El resultado es `avisado`, `no_aplica` o `error`; nunca lanza ni lleva datos
personales. `call_id` sale de la base (check-in en curso de ese contacto), nunca
del evento. Solo escala con `LLAMADAS_ACTIVAS=true`. Variables de entorno:
`DB_*`, `CONNECT_*`, `LISTA_BLANCA` y `LLAMADAS_ACTIVAS`.
"""

import functools
import os
from dataclasses import dataclass

from aws_lambda_powertools import Logger
from aws_lambda_powertools.logging import utils as logging_utils

from adapters.aurora_nova import AuroraNova
from core.sesion_nova import (
    MOTIVO_EMERGENCIA,
    ResultadoHerramienta,
    ServicioHerramientas,
)
from handlers.config import llamadas_activas
from handlers.datos_sesion_nova import contacto_de_evento
from handlers.escalado import construir_servicio_escalado

__all__ = ["Solicitud", "handler", "limpiar_cache", "solicitud_de_evento"]

logger = Logger(service="callbot")
logging_utils.copy_config_to_registered_loggers(
    source_logger=logger, include={"core", "adapters"}
)

_VAR_INSTANCIA = "CONNECT_INSTANCE_ID"
ACCION_EMERGENCIA = "emergencia"
_CLAVES_ARGUMENTOS = ("arguments", "input", "params")


@dataclass(frozen=True)
class Solicitud:
    """Petición ya interpretada, sea cual sea la forma del evento."""

    desde_flujo: bool
    contacto: object
    motivo: object
    instancia: str | None = None


def _argumentos_mcp(event: dict[str, object]) -> dict[str, object] | None:
    """Los argumentos de la herramienta: en la raíz o en un sobre conocido."""
    candidatos = [event, *(event.get(clave) for clave in _CLAVES_ARGUMENTOS)]
    for candidato in candidatos:
        if isinstance(candidato, dict) and "llamada" in candidato:
            return candidato
    return None


def solicitud_de_evento(event: object) -> Solicitud | None:
    """Interpreta el evento; `None` si no se reconoce ninguna de las formas.

    Es el único sitio que conoce la forma del evento. La del flujo de Connect
    es la estándar (`Details.Parameters`, `Details.ContactData`). La del Gateway
    MCP NO está confirmada: se aceptan los argumentos en la raíz o bajo
    `arguments`/`input`/`params`. Ajustar aquí cuando se pruebe.
    """
    if not isinstance(event, dict):
        return None
    detalle = event.get("Details")
    if isinstance(detalle, dict):
        parametros = detalle.get("Parameters")
        accion = parametros.get("accion") if isinstance(parametros, dict) else None
        if accion != ACCION_EMERGENCIA:
            return None
        instancia, contacto = contacto_de_evento(event)
        return Solicitud(True, contacto, MOTIVO_EMERGENCIA, instancia)
    argumentos = _argumentos_mcp(event)
    if argumentos is None:
        return None
    return Solicitud(False, argumentos.get("llamada"), argumentos.get("motivo"))


@functools.cache
def _servicio() -> ServicioHerramientas:
    """Crea el servicio en la primera invocación (no al importar)."""
    return ServicioHerramientas(
        AuroraNova.desde_entorno(os.environ), construir_servicio_escalado(os.environ)
    )


def limpiar_cache() -> None:
    """Olvida el servicio creado (para tests)."""
    _servicio.cache_clear()


def _resolver(solicitud: Solicitud | None) -> ResultadoHerramienta:
    """Resultado para la solicitud, sin lanzar."""
    if solicitud is None:
        logger.warning("nova_herramienta_evento_no_reconocido")
        return ResultadoHerramienta.NO_APLICA
    propia = os.environ.get(_VAR_INSTANCIA, "").strip().lower()
    if solicitud.instancia is not None and propia and solicitud.instancia != propia:
        logger.warning("nova_herramienta_instancia_ajena")
        return ResultadoHerramienta.NO_APLICA
    if not llamadas_activas(os.environ):
        logger.warning("nova_herramienta_desactivada")
        return ResultadoHerramienta.NO_APLICA
    return _servicio().escalar(solicitud.contacto, solicitud.motivo)


@logger.inject_lambda_context(log_event=False)
def handler(event: object, context: object) -> dict[str, str] | str:
    """Escala el check-in en curso; `dict` para el flujo y texto para el modelo."""
    solicitud = None
    try:
        solicitud = solicitud_de_evento(event)
        resultado = _resolver(solicitud)
    except Exception as error:  # nunca lanza (falta de config, etc.)
        logger.error("nova_herramienta_error", extra={"tipo": type(error).__name__})
        resultado = ResultadoHerramienta.ERROR
    es_flujo = (
        solicitud.desde_flujo
        if solicitud
        else isinstance(event, dict) and ("Details" in event)
    )
    return {"resultado": resultado.value} if es_flujo else resultado.value
