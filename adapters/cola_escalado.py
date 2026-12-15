"""Cola del escalado de Nova: invoca en asíncrono la Lambda `nova-escalado`.

Implementa `ColaEscalado` con `InvocationType="Event"` (Lambda guarda el evento,
reintenta y, si hace falta, lo manda a la cola de fallos). `encolar` lanza
`ErrorCanal` si no se pudo encolar para que el servicio conteste `error`;
`despertar` nunca lanza. En los logs solo va el código de AWS o el tipo del
fallo, nunca el contacto ni el ARN. La variable `ESCALADO_FUNCION_ARN` se lee
aquí, no en `handlers/config.py`.
"""

import json
import logging
from collections.abc import Mapping
from typing import Any, Protocol, Self

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from adapters.despertador import region_del_arn
from core.errores import ErrorCanal, ErrorConfiguracion

__all__ = [
    "CONFIG_DESPERTAR",
    "CONFIG_ENCOLAR",
    "VARIABLE_ARN",
    "ColaEscaladoLambda",
]

logger = logging.getLogger(__name__)

VARIABLE_ARN = "ESCALADO_FUNCION_ARN"
ESTADO_ACEPTADO = 202
# Connect corta `nova-herramientas` a los 8 s. Presupuesto total de 4 s: 2
# intentos de 1,5 s más hasta 1 s de espera entre ellos.
CONFIG_ENCOLAR = Config(
    connect_timeout=0.5,
    read_timeout=1,
    retries={"total_max_attempts": 2, "mode": "standard"},
)
# `datos-sesion` solo tiene 3 s: un intento de 1 s como mucho, sin reintentos.
CONFIG_DESPERTAR = Config(
    connect_timeout=0.5,
    read_timeout=0.5,
    retries={"total_max_attempts": 1, "mode": "standard"},
)


class _ClienteLambda(Protocol):
    """Parte del cliente de boto3 que usa el adaptador."""

    def invoke(self, **kwargs: Any) -> Mapping[str, Any]:
        """Invoca la función."""
        ...


def _codigo(error: Exception) -> str:
    """Código de error de AWS o, si no hay, el tipo de la excepción."""
    if isinstance(error, ClientError):
        codigo = error.response.get("Error", {}).get("Code")
        if isinstance(codigo, str) and codigo:
            return codigo
    return type(error).__name__


def _carga(**campos: object) -> bytes:
    """Carga JSON compacta de la invocación."""
    return json.dumps(campos, separators=(",", ":")).encode()


class ColaEscaladoLambda:
    """Implementa `ColaEscalado` con invocaciones asíncronas de Lambda."""

    def __init__(self, cliente: _ClienteLambda, funcion_arn: str) -> None:
        """Recibe el cliente de boto3 ya creado y el ARN de la función."""
        self._cliente = cliente
        self._funcion_arn = funcion_arn

    @classmethod
    def desde_entorno(
        cls, entorno: Mapping[str, str], config: Config = CONFIG_ENCOLAR
    ) -> Self:
        """Crea el adaptador con `ESCALADO_FUNCION_ARN`.

        Lanza `ErrorConfiguracion` (sin citar el valor) si falta o no es de Lambda.
        """
        arn = entorno.get(VARIABLE_ARN, "").strip()
        if not arn:
            raise ErrorConfiguracion(f"Falta la variable {VARIABLE_ARN}.")
        region = region_del_arn(arn)
        if region is None:
            raise ErrorConfiguracion(f"{VARIABLE_ARN} no es un ARN de Lambda.")
        return cls(boto3.client("lambda", region_name=region, config=config), arn)

    def encolar(
        self, contacto_id: str, motivo: str, call_id: str | None, origen: str
    ) -> None:
        """Encola el escalado; lanza `ErrorCanal` si Lambda no lo acepta."""
        carga = _carga(
            accion="escalar",
            contacto=contacto_id,
            motivo=motivo,
            call_id=call_id,
            origen=origen,
        )
        try:
            respuesta = self._invocar(carga)
        except Exception as error:
            logger.error("nova_encolar_fallo", extra={"codigo": _codigo(error)})
            raise ErrorCanal("No se pudo encolar el escalado.") from None
        if respuesta.get("StatusCode") != ESTADO_ACEPTADO:
            logger.error("nova_encolar_estado_inesperado")
            raise ErrorCanal("Lambda no aceptó el escalado.")

    def despertar(self, contacto_id: str) -> None:
        """Pide despertar Aurora; registra el resultado y no lanza."""
        try:
            self._invocar(_carga(accion="despertar", contacto=contacto_id))
        except Exception as error:  # nunca retrasa ni rompe la llamada
            logger.warning("nova_despertar_fallo", extra={"codigo": _codigo(error)})
        else:
            logger.info("nova_despertar_ok")

    def _invocar(self, carga: bytes) -> Mapping[str, Any]:
        """Invocación asíncrona de la función."""
        return self._cliente.invoke(
            FunctionName=self._funcion_arn, InvocationType="Event", Payload=carga
        )
