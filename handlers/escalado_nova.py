"""Lambda `vita-dev-callbot-nova-escalado`: escalado asíncrono de Nova.

La invocan `nova-herramientas` y `nova-datos-sesion` con `InvocationType=Event`,
sin nadie esperando (Lambda reintenta y, si agota, manda el evento a la cola de
fallos). Dos cargas:

- `{"accion": "escalar", "contacto", "motivo", "origen"}`: resuelve la llamada
  con la base (un `call_id` en la carga, si llega, se ignora) y escala al
  familiar. Los fallos se relanzan (`ErrorBaseDatos`, `EscaladoEnCurso`,
  `ErrorCanal`, falta de configuración...) para que Lambda reintente: callar un
  fallo aquí es perder el aviso.
- `{"accion": "despertar", "contacto"}`: marca `answered_at` y vuelve a escribir
  la sesión con Aurora ya despierta (el nombre llega a los turnos siguientes).
  Nunca lanza: reintentarlo más tarde ya no sirve.

Con `LLAMADAS_ACTIVAS` distinto de `true` no hace nada (ni escala ni despierta).
Variables: `DB_*`, `CONNECT_*`,
`LISTA_BLANCA` y `LLAMADAS_ACTIVAS`. Sin datos personales en los logs.
"""

import functools
import os

from aws_lambda_powertools import Logger
from aws_lambda_powertools.logging import utils as logging_utils

from adapters.aurora_nova import AuroraNova
from adapters.connect_sesion import SesionConnect
from core.escalado_nova import ServicioEscaladoNova
from core.escalar import MotivoCheckin, ResultadoEscalado
from core.sesion_nova import OrigenEscalado, ServicioDatosSesion
from core.tipos import es_uuid
from handlers.config import llamadas_activas
from handlers.escalado import construir_servicio_escalado

__all__ = ["handler", "limpiar_cache"]

logger = Logger(service="callbot")
logging_utils.copy_config_to_registered_loggers(
    source_logger=logger, include={"core", "adapters"}
)

ACCION_ESCALAR = "escalar"
ACCION_DESPERTAR = "despertar"
CARGA_INVALIDA = "carga_invalida"
_MOTIVOS = frozenset(motivo.value for motivo in MotivoCheckin)
_ORIGENES = frozenset(origen.value for origen in OrigenEscalado)


@functools.cache
def _servicio_escalado() -> ServicioEscaladoNova:
    """Crea el servicio de escalado en la primera invocación (no al importar)."""
    return ServicioEscaladoNova(
        AuroraNova.desde_entorno_largo(os.environ),
        construir_servicio_escalado(os.environ),
    )


@functools.cache
def _servicio_sesion() -> ServicioDatosSesion:
    """Crea el servicio de sesión en la primera invocación (no al importar)."""
    return ServicioDatosSesion(
        AuroraNova.desde_entorno_largo(os.environ),
        SesionConnect.desde_entorno(os.environ),
    )


def limpiar_cache() -> None:
    """Olvida los servicios creados (para tests)."""
    _servicio_escalado.cache_clear()
    _servicio_sesion.cache_clear()


def _escalar(carga: dict[str, object]) -> dict[str, str]:
    """Escala si la carga es válida; los fallos suben para que Lambda reintente."""
    if not es_uuid(carga.get("contacto")):
        return {"resultado": CARGA_INVALIDA}
    motivo, origen = carga.get("motivo"), carga.get("origen")
    if not (isinstance(motivo, str) and motivo in _MOTIVOS):
        return {"resultado": CARGA_INVALIDA}
    if not (isinstance(origen, str) and origen in _ORIGENES):
        return {"resultado": CARGA_INVALIDA}
    if not llamadas_activas(os.environ):
        logger.warning("escalado_nova_desactivado")
        return {"resultado": ResultadoEscalado.NO_APLICA.value}
    try:
        resultado = _servicio_escalado().procesar(carga["contacto"], motivo)
    except Exception as error:  # se registra solo el tipo y se relanza
        logger.error("escalado_nova_fallido", extra={"tipo": type(error).__name__})
        raise
    logger.info(
        "escalado_nova_procesado",
        extra={"origen": origen, "resultado": resultado.value},
    )
    return {"resultado": resultado.value}


def _despertar(carga: dict[str, object]) -> dict[str, str]:
    """Vuelve a escribir la sesión con Aurora despierta; nunca lanza."""
    if not es_uuid(carga.get("contacto")):
        return {"resultado": CARGA_INVALIDA}
    if not llamadas_activas(os.environ):
        logger.warning("escalado_nova_desactivado")
        return {"resultado": ResultadoEscalado.NO_APLICA.value}
    try:
        resultado = _servicio_sesion().preparar(carga["contacto"]).value
    except Exception as error:  # falta de configuración, etc.
        logger.error(
            "escalado_nova_despertar_error", extra={"tipo": type(error).__name__}
        )
        resultado = "error"
    return {"resultado": resultado}


@logger.inject_lambda_context(log_event=False)
def handler(event: object, context: object) -> dict[str, str]:
    """Despacha la carga según `accion`; una carga rara no hace nada."""
    if isinstance(event, dict):
        accion = event.get("accion")
        if accion == ACCION_ESCALAR:
            return _escalar(event)
        if accion == ACCION_DESPERTAR:
            return _despertar(event)
    logger.warning("escalado_nova_carga_no_reconocida")
    return {"resultado": CARGA_INVALIDA}
