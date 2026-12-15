"""Lambda `vita-dev-callbot-nova-herramientas`: escalado desde Nova.

Dos formas de invocación, un mismo servicio:

- **Flujo de Connect**, tras la herramienta Return to Control «emergencia»
  (`Parameters.accion = emergencia`): encola el escalado con el motivo `riesgo`
  (E1, urgente) para el `ContactId`. Devuelve `{"resultado": ...}` (solo cadenas).
- **Herramienta MCP «escalar»** (Gateway MCP): argumentos `motivo` y `llamada`
  (el `connect_contact_id`, clave `contacto` de los datos de sesión). Devuelve
  un texto corto para el modelo.

No toca Aurora: valida el contacto y el motivo, invoca en asíncrono
`nova-escalado` (unos 100 ms) y contesta `en_curso` sin esperar al aviso. Así una
Aurora dormida no deja a la familia sin llamada. El resultado es `en_curso`,
`no_aplica` o `error` (`avisado` ya no se devuelve); nunca lanza ni lleva datos
personales. La pista `call_id` (atributo del contacto) viaja solo como pista: la
Lambda asíncrona decide con la base. Solo encola con `LLAMADAS_ACTIVAS=true`.
Variables de entorno: `CONNECT_INSTANCE_ID`, `LLAMADAS_ACTIVAS` y
`ESCALADO_FUNCION_ARN`.
"""

import functools
import os
from dataclasses import dataclass

from aws_lambda_powertools import Logger
from aws_lambda_powertools.logging import utils as logging_utils

from adapters.cola_escalado import ColaEscaladoLambda
from core.sesion_nova import (
    MOTIVO_EMERGENCIA,
    OrigenEscalado,
    ResultadoHerramienta,
    ServicioHerramientas,
)
from handlers.config import llamadas_activas
from handlers.evento_connect import contacto_de_evento, instancia_permitida

__all__ = [
    "Solicitud",
    "handler",
    "limpiar_cache",
    "precalentar",
    "solicitud_de_evento",
]

logger = Logger(service="callbot")
logging_utils.copy_config_to_registered_loggers(
    source_logger=logger, include={"core", "adapters"}
)

ACCION_EMERGENCIA = "emergencia"
_CLAVES_ARGUMENTOS = ("arguments", "input", "params")


@dataclass(frozen=True)
class Solicitud:
    """Petición ya interpretada, sea cual sea la forma del evento."""

    desde_flujo: bool
    contacto: object
    motivo: object
    instancia: str | None = None
    reconocida: bool = True
    call_id: object = None


def _argumentos_mcp(event: dict[str, object]) -> dict[str, object] | None:
    """Los argumentos de la herramienta: en la raíz o en un sobre conocido."""
    candidatos = [event, *(event.get(clave) for clave in _CLAVES_ARGUMENTOS)]
    for candidato in candidatos:
        if isinstance(candidato, dict) and "llamada" in candidato:
            return candidato
    return None


def _pista_call_id(event: dict[str, object]) -> object:
    """`call_id` de los atributos del contacto, si viene (solo una pista)."""
    detalle = event.get("Details")
    datos = detalle.get("ContactData") if isinstance(detalle, dict) else None
    atributos = datos.get("Attributes") if isinstance(datos, dict) else None
    return atributos.get("call_id") if isinstance(atributos, dict) else None


def solicitud_de_evento(event: object) -> Solicitud:
    """Interpreta el evento; `reconocida` es falso si no encaja en ninguna forma.

    Es el único sitio que conoce la forma del evento. La del flujo de Connect
    es la estándar (`Details.Parameters`, `Details.ContactData`). La del Gateway
    MCP NO está confirmada: se aceptan los argumentos en la raíz o bajo
    `arguments`/`input`/`params`. Ajustar aquí cuando se pruebe.
    """
    if not isinstance(event, dict):
        return Solicitud(False, None, None, reconocida=False)
    detalle = event.get("Details")
    if "Details" in event:
        parametros = detalle.get("Parameters") if isinstance(detalle, dict) else None
        accion = parametros.get("accion") if isinstance(parametros, dict) else None
        if accion != ACCION_EMERGENCIA:
            return Solicitud(True, None, None, reconocida=False)
        instancia, contacto = contacto_de_evento(event)
        return Solicitud(
            True, contacto, MOTIVO_EMERGENCIA, instancia, call_id=_pista_call_id(event)
        )
    argumentos = _argumentos_mcp(event)
    if argumentos is None:
        return Solicitud(False, None, None, reconocida=False)
    return Solicitud(False, argumentos.get("llamada"), argumentos.get("motivo"))


@functools.cache
def _servicio() -> ServicioHerramientas:
    """Crea el servicio en la primera invocación (no al importar)."""
    return ServicioHerramientas(ColaEscaladoLambda.desde_entorno(os.environ))


def precalentar() -> None:
    """Crea el servicio y el cliente al arrancar, fuera de la ruta crítica."""
    try:
        _servicio()
    except Exception:  # la configuración se comprueba de verdad al invocar
        logger.info("nova_herramienta_sin_precalentar")


def limpiar_cache() -> None:
    """Olvida el servicio creado (para tests)."""
    _servicio.cache_clear()


def _resolver(solicitud: Solicitud) -> ResultadoHerramienta:
    """Resultado para la solicitud, sin lanzar.

    Desde el flujo exige el `InstanceARN` propio; la ruta MCP no lo trae.
    """
    if not solicitud.reconocida:
        logger.warning("nova_herramienta_evento_no_reconocido")
        return ResultadoHerramienta.NO_APLICA
    if solicitud.desde_flujo and not instancia_permitida(
        solicitud.instancia, os.environ
    ):
        logger.warning("nova_herramienta_instancia_no_permitida")
        return ResultadoHerramienta.NO_APLICA
    if not llamadas_activas(os.environ):
        logger.warning("nova_herramienta_desactivada")
        return ResultadoHerramienta.NO_APLICA
    origen = OrigenEscalado.FLUJO if solicitud.desde_flujo else OrigenEscalado.MCP
    return _servicio().escalar(
        solicitud.contacto, solicitud.motivo, origen, solicitud.call_id
    )


@logger.inject_lambda_context(log_event=False)
def handler(event: object, context: object) -> dict[str, str] | str:
    """Encola el escalado; `dict` para el flujo y texto para el modelo."""
    desde_flujo = False
    try:
        solicitud = solicitud_de_evento(event)
        desde_flujo = solicitud.desde_flujo
        resultado = _resolver(solicitud)
    except Exception as error:  # nunca lanza (falta de config, etc.)
        logger.error("nova_herramienta_error", extra={"tipo": type(error).__name__})
        resultado = ResultadoHerramienta.ERROR
    return {"resultado": resultado.value} if desde_flujo else resultado.value


precalentar()
