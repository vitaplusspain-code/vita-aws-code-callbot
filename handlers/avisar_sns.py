"""Lambda de entrada por SNS (decisión 42): del mensaje de la alerta a la llamada.

El rule-engine publica cada alerta en el topic `vita-dev-alerts`; SNS invoca
esta Lambda. Del mensaje se usa solo el id de la alerta, que el caso de uso
vuelve a leer de la base de datos. El cuerpo trae la fila de la alerta y datos
de los cuidadores: no se registra ni se mete en ninguna excepción (ni el
mensaje, ni el evento, ni trozos), y `log_event` está apagado.

Qué pasa con cada cosa:
- Mensaje sin id válido, o alerta con datos mal formados: se registra sin datos
  y se descarta (reintentar no lo arregla).
- `LLAMADAS_ACTIVAS` distinto de `true`: se descarta, igual que la entrada HTTP
  responde 503; SNS no reintenta un interruptor apagado.
- Varios `Records`: se procesan todos; el fallo transitorio de uno no corta a
  los demás y, al final, se lanza `ErrorEntradaSns` para que SNS/Lambda
  reintenten. Es seguro: la llamada se reserva de forma atómica por alerta.
- Error transitorio (Aurora, configuración, imprevisto): se lanza
  `ErrorEntradaSns` con un texto fijo, sin el mensaje del error original.
- Ojo: el reintento solo recupera los fallos ANTERIORES a la reserva. Si el
  fallo llega después (al iniciar la llamada, o por timeout entre reservar y
  llamar), el reintento encuentra la reserva y no llama (`YA_AVISADA`): es el
  riesgo de reservas huérfanas aceptado en `core/avisar.py`.
"""

import os
import traceback
from collections.abc import Mapping
from typing import Any

from aws_lambda_powertools import Logger

from core.aviso_sns import extraer_alert_id
from core.errores import AvisoInvalido, ErrorCallbot, LlamadasDesactivadas
from handlers.config import llamadas_activas
from handlers.servicio_aviso import avisar_alerta, limpiar_cache

__all__ = ["ErrorEntradaSns", "handler", "limpiar_cache"]

logger = Logger(service="callbot")

CODIGO_INTERNO = "error_interno"


class ErrorEntradaSns(Exception):  # noqa: N818 (nombre de dominio en español)
    """Fallo transitorio: hay que reintentar. Texto fijo, sin datos del aviso."""

    def __init__(self, codigo: str) -> None:
        super().__init__(f"Fallo al procesar el aviso de SNS ({codigo}).")
        self.codigo: str = codigo


def _origen(error: BaseException) -> str:
    """Fichero:línea donde se lanzó la excepción (sin ruta ni mensaje)."""
    marcos = traceback.extract_tb(error.__traceback__)
    if not marcos:
        return "desconocido"
    return f"{os.path.basename(marcos[-1].filename)}:{marcos[-1].lineno}"


def _sns(record: object) -> Mapping[str, Any] | None:
    if not isinstance(record, Mapping):
        return None
    sns = record.get("Sns")
    return sns if isinstance(sns, Mapping) else None


def _procesar(sns: Mapping[str, Any]) -> str | None:
    """Procesa un mensaje; devuelve el código del fallo transitorio, si lo hay."""
    try:
        alert_id = extraer_alert_id(sns.get("Message"), sns.get("MessageAttributes"))
        avisar_alerta(alert_id)
    except AvisoInvalido as error:
        logger.warning("aviso_sns_descartado", extra={"codigo": error.codigo})
    except ErrorCallbot as error:
        logger.error(
            "aviso_sns_fallido",
            extra={"codigo": error.codigo, "tipo": type(error).__name__},
        )
        return error.codigo
    except Exception as error:  # última barrera: sin el mensaje del error
        logger.error(
            "error_inesperado",
            extra={
                "codigo": CODIGO_INTERNO,
                "tipo": type(error).__name__,
                "origen": _origen(error),
            },
        )
        return CODIGO_INTERNO
    return None


@logger.inject_lambda_context(log_event=False)
def handler(event: object, context: object) -> None:
    """Atiende un evento de SNS (`Records[].Sns`) con avisos de alerta."""
    if not llamadas_activas(os.environ):
        logger.warning(
            "aviso_sns_descartado", extra={"codigo": LlamadasDesactivadas.codigo}
        )
        return
    records = event.get("Records") if isinstance(event, Mapping) else None
    if not isinstance(records, list):
        logger.warning("aviso_sns_descartado", extra={"codigo": "sin_records"})
        return
    fallos: list[str] = []
    for record in records:
        sns = _sns(record)
        if sns is None:
            logger.warning("aviso_sns_descartado", extra={"codigo": "sin_sns"})
            continue
        fallo = _procesar(sns)
        if fallo is not None:
            fallos.append(fallo)
    if fallos:
        raise ErrorEntradaSns(fallos[0]) from None
