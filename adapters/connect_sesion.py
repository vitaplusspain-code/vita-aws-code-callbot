"""Sesión del asistente de Connect: `DescribeContact` y `UpdateSessionData`.

Implementa `SesionAsistente`. El `sessionId` sale del `WisdomInfo.SessionArn`
del contacto (`arn:aws:wisdom:<región>:<cuenta>:session/<asistente>/<sesión>`).
Los fallos se traducen a `ErrorConnect` con un texto fijo; en los logs solo van
el tipo y el código de AWS (lista cerrada), nunca el contacto ni los datos.
"""

import logging
import re
from collections.abc import Mapping
from typing import Any, Self

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from adapters.connect import CODIGOS_AWS_CONOCIDOS, REGION_CONNECT
from core.errores import ErrorConfiguracion, ErrorConnect

__all__ = ["CONFIG_SESION_NOVA", "NAMESPACE", "VALOR_VACIO", "SesionConnect"]

logger = logging.getLogger(__name__)

_VAR_INSTANCE = "CONNECT_INSTANCE_ID"
# Connect corta la Lambda a los 8 s: timeouts cortos y sin reintentos.
CONFIG_SESION_NOVA = Config(
    region_name=REGION_CONNECT,
    connect_timeout=1,
    read_timeout=2,
    retries={"total_max_attempts": 1, "mode": "standard"},
)
_UUID_MINUSCULAS = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
_ARN_SESION = re.compile(
    r"arn:aws[a-z-]*:wisdom:[a-z0-9-]+:\d{12}:session/"
    rf"(?P<asistente>{_UUID_MINUSCULAS})/(?P<sesion>{_UUID_MINUSCULAS})"
)
# `UpdateSessionData` rechaza el texto vacío: se manda este marcador y el prompt
# lo trata como «sin datos».
VALOR_VACIO = "-"
NAMESPACE = "Custom"


def _fallo(error: ClientError | BotoCoreError, operacion: str) -> ErrorConnect:
    """Registra el fallo (solo tipo y código conocido) y devuelve el error."""
    codigo = None
    if isinstance(error, ClientError):
        candidato = error.response.get("Error", {}).get("Code")
        codigo = candidato if candidato in CODIGOS_AWS_CONOCIDOS else None
    logger.warning(
        "sesion_connect_fallo",
        extra={"operacion": operacion, "tipo": type(error).__name__, "codigo": codigo},
    )
    return ErrorConnect(f"Fallo de Connect en {operacion}.")


class SesionConnect:
    """Escribe datos en la sesión del asistente de un contacto."""

    def __init__(self, connect: Any, qconnect: Any, instance_id: str) -> None:
        """Recibe los clientes de boto3 y el id de la instancia de Connect."""
        if not instance_id:
            raise ErrorConfiguracion(f"Falta la variable {_VAR_INSTANCE}.")
        self._connect = connect
        self._qconnect = qconnect
        self._instance_id = instance_id

    @classmethod
    def desde_entorno(cls, entorno: Mapping[str, str]) -> Self:
        """Crea el adaptador con clientes reales (Connect y su asistente)."""
        instancia = entorno.get(_VAR_INSTANCE, "").strip()
        if not instancia:
            raise ErrorConfiguracion(f"Falta la variable {_VAR_INSTANCE}.")
        return cls(
            boto3.client("connect", config=CONFIG_SESION_NOVA),
            boto3.client("qconnect", config=CONFIG_SESION_NOVA),
            instancia,
        )

    def actualizar_datos(self, contacto_id: str, datos: Mapping[str, str]) -> None:
        """Escribe `datos` en la sesión del contacto."""
        asistente, sesion = self._sesion(contacto_id)
        try:
            self._qconnect.update_session_data(
                assistantId=asistente,
                sessionId=sesion,
                namespace=NAMESPACE,
                data=[
                    {"key": clave, "value": {"stringValue": valor or VALOR_VACIO}}
                    for clave, valor in datos.items()
                ],
            )
        except (ClientError, BotoCoreError) as error:
            raise _fallo(error, "UpdateSessionData") from error

    def _sesion(self, contacto_id: str) -> tuple[str, str]:
        """Identificadores del asistente y de la sesión del contacto."""
        try:
            respuesta = self._connect.describe_contact(
                InstanceId=self._instance_id, ContactId=contacto_id
            )
        except (ClientError, BotoCoreError) as error:
            raise _fallo(error, "DescribeContact") from error
        contacto = respuesta.get("Contact")
        info = contacto.get("WisdomInfo") if isinstance(contacto, dict) else None
        arn = info.get("SessionArn") if isinstance(info, dict) else None
        encontrado = _ARN_SESION.fullmatch(arn) if isinstance(arn, str) else None
        if encontrado is None:
            logger.warning("sesion_connect_sin_sesion")
            raise ErrorConnect("El contacto no tiene sesión de asistente.")
        return encontrado["asistente"], encontrado["sesion"]
