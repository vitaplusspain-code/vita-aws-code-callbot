"""Adaptador que despierta la Lambda de la conversación (Frankfurt) sin esperar.

El lanzador corre en Irlanda y la conversación en Frankfurt: se invoca con
`InvocationType="Event"` y el payload `{"calentar": true}` para que arranque en
frío mientras suena el tono, no cuando la persona dice «hola». Es opcional y
nunca debe romper ni retrasar el lanzamiento: cualquier fallo se registra (solo
el código) y se sigue.
"""

import json
import logging
import re
from collections.abc import Mapping
from typing import Any, Protocol

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

__all__ = [
    "CONFIG_DESPERTADOR",
    "VARIABLE_ARN",
    "DespertadorLambda",
    "region_del_arn",
]

logger = logging.getLogger(__name__)

VARIABLE_ARN = "CONVERSACION_FUNCION_ARN"
PAYLOAD_CALENTAR = json.dumps({"calentar": True}).encode()
# `total_max_attempts` cuenta el intento inicial: 1 es sin reintentos.
CONFIG_DESPERTADOR = Config(
    connect_timeout=2,
    read_timeout=3,
    retries={"total_max_attempts": 1, "mode": "standard"},
)
_ARN_LAMBDA = re.compile(
    r"arn:aws[a-z-]*:lambda:(?P<region>[a-z0-9-]+):\d{12}:function:.+"
)


class _ClienteLambda(Protocol):
    """Parte del cliente de boto3 que usa el adaptador."""

    def invoke(self, **kwargs: Any) -> Mapping[str, Any]:
        """Invoca la función."""
        ...


def region_del_arn(arn: str) -> str | None:
    """Región del ARN de una función Lambda; `None` si no lo es."""
    coincidencia = _ARN_LAMBDA.fullmatch(arn.strip())
    return coincidencia.group("region") if coincidencia else None


class DespertadorLambda:
    """Implementa `Despertador` con una invocación asíncrona de Lambda."""

    def __init__(self, cliente: _ClienteLambda, funcion_arn: str) -> None:
        """Recibe el cliente de boto3 ya creado y el ARN de la función."""
        self._cliente = cliente
        self._funcion_arn = funcion_arn

    @classmethod
    def desde_entorno(cls, entorno: Mapping[str, str]) -> "DespertadorLambda | None":
        """Crea el adaptador con `CONVERSACION_FUNCION_ARN`; `None` si no aplica.

        Sin variable (o vacía) no se despierta nada. Un ARN que no es de Lambda
        se avisa y se ignora: nunca debe impedir el lanzamiento.
        """
        arn = entorno.get(VARIABLE_ARN, "").strip()
        if not arn:
            return None
        region = region_del_arn(arn)
        if region is None:
            logger.warning("calentar_conversacion_arn_invalido")
            return None
        try:
            cliente = boto3.client(
                "lambda", region_name=region, config=CONFIG_DESPERTADOR
            )
        except (BotoCoreError, ValueError) as error:
            logger.warning(
                "calentar_conversacion_sin_cliente",
                extra={"tipo": type(error).__name__},
            )
            return None
        return cls(cliente, arn)

    def despertar(self) -> None:
        """Invoca la función en asíncrono; registra el resultado y no lanza."""
        try:
            self._cliente.invoke(
                FunctionName=self._funcion_arn,
                InvocationType="Event",
                Payload=PAYLOAD_CALENTAR,
            )
        except Exception as error:  # nunca rompe ni retrasa el lanzamiento
            logger.warning(
                "calentar_conversacion_fallo", extra={"codigo": _codigo(error)}
            )
        else:
            logger.info("calentar_conversacion_ok")


def _codigo(error: Exception) -> str:
    """Código de error de AWS o, si no hay, el tipo de la excepción."""
    if isinstance(error, ClientError):
        codigo = error.response.get("Error", {}).get("Code")
        if isinstance(codigo, str) and codigo:
            return codigo
    return type(error).__name__
