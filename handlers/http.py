"""Piezas comunes de las Lambdas detrás de API Gateway REST (proxy)."""

import base64
import binascii
import json
import os
import traceback
from collections.abc import Mapping
from typing import Any

from core.aviso import TAMANO_MAXIMO_CUERPO
from core.errores import AvisoInvalido

__all__ = ["extraer_cuerpo", "origen_del_error", "respuesta_json"]

# Un cuerpo en base64 de más de esta longitud decodifica a más de
# TAMANO_MAXIMO_CUERPO bytes: no se decodifica, lo rechaza el parser tal cual.
_MAXIMO_BASE64 = (TAMANO_MAXIMO_CUERPO // 3 + 1) * 4


def respuesta_json(estado: int, datos: Mapping[str, Any]) -> dict[str, Any]:
    """Respuesta proxy de API Gateway con cuerpo JSON."""
    return {
        "statusCode": estado,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(datos),
    }


def extraer_cuerpo(evento: object) -> str | bytes | None:
    """Extrae el cuerpo; decodifica base64 si el evento lo indica.

    Con `isBase64Encoded` se decodifica de forma estricta; si no es base64
    válido se rechaza con `AvisoInvalido`. Un cuerpo demasiado largo no se
    decodifica: pasa tal cual y el parser lo rechaza por tamaño.
    """
    if not isinstance(evento, Mapping):
        return None
    cuerpo = evento.get("body")
    if evento.get("isBase64Encoded") is not True or not isinstance(cuerpo, str):
        return cuerpo
    if len(cuerpo) > _MAXIMO_BASE64:
        return cuerpo
    try:
        return base64.b64decode(cuerpo, validate=True)
    except (binascii.Error, ValueError):
        problema = "El aviso no es válido: el cuerpo no es base64."
    raise AvisoInvalido(problema)


def origen_del_error(error: BaseException) -> str:
    """Fichero:línea donde se lanzó la excepción (sin ruta ni mensaje)."""
    marcos = traceback.extract_tb(error.__traceback__)
    if not marcos:
        return "desconocido"
    return f"{os.path.basename(marcos[-1].filename)}:{marcos[-1].lineno}"
