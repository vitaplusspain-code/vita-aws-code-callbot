"""Lectura de la transcripción (análisis de Contact Lens) desde S3."""

import logging
from collections.abc import Mapping
from datetime import date, timedelta
from typing import Any, Protocol, Self

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from core.clave_transcripcion import prefijo_de_busqueda
from core.errores import (
    ErrorAlmacenamiento,
    ErrorConfiguracion,
    TranscripcionInvalida,
)
from core.transcripcion import Transcripcion, parsear_contact_lens

__all__ = [
    "MAXIMO_BYTES",
    "VAR_BUCKET",
    "VAR_CENSURADA",
    "TranscripcionesS3",
]

logger = logging.getLogger(__name__)

VAR_BUCKET = "TRANSCRIPCIONES_BUCKET"
VAR_CENSURADA = "TRANSCRIPCION_CENSURADA"
# Un análisis puede quedar en la carpeta del día anterior si la llamada cruzó la
# medianoche: se prueba el día pedido y el anterior.
DIAS_DE_BUSQUEDA = 2
# Tope del objeto: un análisis de 10 minutos pesa decenas de KB. Se comprueba
# `ContentLength` y además se leen como mucho MAXIMO_BYTES + 1 por si miente.
MAXIMO_BYTES = 2 * 1024 * 1024
CONFIG_S3 = Config(
    connect_timeout=3,
    read_timeout=15,
    retries={"total_max_attempts": 3, "mode": "standard"},
)
_MENSAJE_FALLO = "Fallo al leer la transcripción."
_MENSAJE_GRANDE = "La transcripción es demasiado grande."
_MENSAJE_AUSENTE = "La transcripción aún no está en el almacenamiento."


class _ClienteS3(Protocol):
    """Parte del cliente de S3 que usa el adaptador."""

    def get_object(self, **kwargs: Any) -> Mapping[str, Any]:
        """Descarga un objeto."""
        ...

    def list_objects_v2(self, **kwargs: Any) -> Mapping[str, Any]:
        """Lista objetos por prefijo."""
        ...


def _codigo(error: ClientError | BotoCoreError) -> str | None:
    if not isinstance(error, ClientError):
        return None
    return error.response.get("Error", {}).get("Code")


class TranscripcionesS3:
    """Implementa `LectorTranscripcion` sobre el bucket de la instancia."""

    def __init__(
        self, cliente: _ClienteS3, bucket: str, *, censurada: bool = False
    ) -> None:
        """Recibe el cliente ya creado y el bucket donde Connect deja el análisis."""
        if not bucket:
            raise ErrorConfiguracion("Falta el bucket de transcripciones.")
        self._cliente = cliente
        self.bucket = bucket
        self.censurada = censurada

    @classmethod
    def desde_entorno(cls, entorno: Mapping[str, str]) -> Self:
        """Crea el adaptador con un cliente real; nombra la variable si falta."""
        bucket = entorno.get(VAR_BUCKET, "").strip()
        if not bucket:
            raise ErrorConfiguracion(f"Falta la variable {VAR_BUCKET}.")
        censurada = entorno.get(VAR_CENSURADA, "").strip().lower() == "true"
        cliente = boto3.client("s3", config=CONFIG_S3)
        return cls(cliente, bucket, censurada=censurada)

    def leer(self, clave: str) -> Transcripcion:
        """Descarga `clave` y la convierte en `Transcripcion`."""
        try:
            respuesta = self._cliente.get_object(Bucket=self.bucket, Key=clave)
            if respuesta.get("ContentLength", 0) > MAXIMO_BYTES:
                raise TranscripcionInvalida(_MENSAJE_GRANDE)
            crudo = respuesta["Body"].read(MAXIMO_BYTES + 1)
        except (ClientError, BotoCoreError) as error:
            logger.warning("s3_fallo_lectura", extra={"codigo": _codigo(error)})
            raise ErrorAlmacenamiento(_MENSAJE_FALLO) from None
        if len(crudo) > MAXIMO_BYTES:
            raise TranscripcionInvalida(_MENSAJE_GRANDE)
        return parsear_contact_lens(crudo)

    def localizar(self, contacto_id: str, dia: date) -> str:
        """Clave del análisis más reciente del contacto (ese día o el anterior,
        ruta IVR antes que la normal).

        Lanza `ErrorAlmacenamiento` (reintentable) si aún no hay objeto.
        """
        # Por día: primero la ruta IVR (llamadas solo de bot) y, si está vacía, la
        # normal. La censurada no tiene ruta IVR verificada: solo la suya.
        variantes = (False,) if self.censurada else (True, False)
        for atras in range(DIAS_DE_BUSQUEDA):
            for ivr in variantes:
                prefijo = prefijo_de_busqueda(
                    contacto_id,
                    dia - timedelta(days=atras),
                    censurada=self.censurada,
                    ivr=ivr,
                )
                claves = self._listar(prefijo)
                if claves:
                    return max(claves)
        logger.warning("s3_transcripcion_ausente")
        raise ErrorAlmacenamiento(_MENSAJE_AUSENTE)

    def _listar(self, prefijo: str) -> list[str]:
        try:
            respuesta = self._cliente.list_objects_v2(
                Bucket=self.bucket, Prefix=prefijo
            )
        except (ClientError, BotoCoreError) as error:
            logger.warning("s3_fallo_listado", extra={"codigo": _codigo(error)})
            raise ErrorAlmacenamiento(_MENSAJE_FALLO) from None
        return [o["Key"] for o in respuesta.get("Contents", [])]
