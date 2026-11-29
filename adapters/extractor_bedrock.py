"""Extractor con Amazon Bedrock (API Converse) y salida estructurada.

Fuerza al modelo a llamar a una herramienta cuyo `inputSchema` es el JSON schema
de la salida: lo que devuelve es el objeto de esa llamada. La salida no es de
confianza; la valida `core.extraccion.validar_salida`. En los logs no va la
transcripción ni la respuesta, solo el código de error de AWS.
"""

import logging
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Protocol, Self

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from core.errores import ErrorConfiguracion, ErrorExtractor
from core.extraccion import Indicador, esquema_salida
from core.transcripcion import Transcripcion

__all__ = [
    "MODELO_POR_DEFECTO",
    "REGION_BEDROCK",
    "VAR_MODELO",
    "VAR_REGION_BEDROCK",
    "VERSION_PROMPT",
    "ExtractorBedrock",
    "cargar_prompt",
]

logger = logging.getLogger(__name__)

VAR_MODELO = "BEDROCK_MODEL_ID"
VAR_REGION_BEDROCK = "BEDROCK_REGION"
REGION_BEDROCK = "eu-west-1"
# Perfil de inferencia `eu.` de Claude Haiku 4.5 (el concedido). SIN verificar en
# la cuenta: si el ID no coincide, se cambia con `BEDROCK_MODEL_ID`.
MODELO_POR_DEFECTO = "eu.anthropic.claude-haiku-4-5-20251001-v1:0"
VERSION_PROMPT = "extraccion-v1"
NOMBRE_HERRAMIENTA = "registrar_extraccion"
MAXIMO_TOKENS = 2000
SEGUNDOS_CONEXION = 3
SEGUNDOS_LECTURA = 60
CONFIG_BEDROCK = Config(
    connect_timeout=SEGUNDOS_CONEXION,
    read_timeout=SEGUNDOS_LECTURA,
    retries={"total_max_attempts": 2, "mode": "standard"},
)

_CARPETA_PROMPTS = Path(__file__).resolve().parent.parent / "prompts"
_PATRON_VERSION = re.compile(r"[a-z0-9][a-z0-9.-]*")
_MENSAJE_FALLO = "Fallo al llamar al modelo de extracción."
_MENSAJE_SALIDA = "El modelo no devolvió la herramienta esperada."


class _ClienteBedrock(Protocol):
    """Parte del cliente `bedrock-runtime` que usa el adaptador."""

    def converse(self, **kwargs: Any) -> Mapping[str, Any]:
        """Llama a la API Converse."""
        ...


def cargar_prompt(version: str = VERSION_PROMPT) -> str:
    """Lee el prompt versionado (`prompts/<version>.md`)."""
    if not _PATRON_VERSION.fullmatch(version):
        raise ErrorConfiguracion("Versión de prompt no válida.")
    ruta = _CARPETA_PROMPTS / f"{version}.md"
    try:
        return ruta.read_text(encoding="utf-8")
    except OSError:
        raise ErrorConfiguracion(f"No se encuentra el prompt {version}.") from None


def _describir(indicador: Indicador) -> str:
    valores = (
        f" Valores: {' | '.join(indicador.allowed_values)}."
        if indicador.allowed_values
        else " Valor: texto breve."
    )
    return f"- {indicador.code}: {indicador.description}.{valores}"


def _mensaje_usuario(
    transcripcion: Transcripcion, catalogo: tuple[Indicador, ...]
) -> str:
    indicadores = "\n".join(_describir(i) for i in catalogo)
    return (
        f"Indicadores permitidos:\n{indicadores}\n\n"
        f"Transcripción:\n<transcripcion>\n{transcripcion.como_texto()}\n"
        "</transcripcion>"
    )


class ExtractorBedrock:
    """Implementa `ExtractorLLM` con `bedrock-runtime`."""

    def __init__(
        self,
        cliente: _ClienteBedrock,
        modelo: str,
        *,
        prompt: str | None = None,
    ) -> None:
        """Recibe el cliente ya creado y el ID del modelo (o perfil `eu.`)."""
        if not modelo:
            raise ErrorConfiguracion("Falta el modelo de Bedrock.")
        self._cliente = cliente
        self.modelo = modelo
        self._prompt = prompt if prompt is not None else cargar_prompt()

    @classmethod
    def desde_entorno(cls, entorno: Mapping[str, str]) -> Self:
        """Crea el adaptador con un cliente real (modelo en `BEDROCK_MODEL_ID`)."""
        modelo = entorno.get(VAR_MODELO, "").strip() or MODELO_POR_DEFECTO
        region = entorno.get(VAR_REGION_BEDROCK, "").strip() or REGION_BEDROCK
        cliente = boto3.client(
            "bedrock-runtime", region_name=region, config=CONFIG_BEDROCK
        )
        return cls(cliente, modelo)

    def extraer(
        self, transcripcion: Transcripcion, catalogo: tuple[Indicador, ...]
    ) -> Mapping[str, Any]:
        """Pide la extracción y devuelve la entrada de la herramienta."""
        try:
            respuesta = self._cliente.converse(
                modelId=self.modelo,
                system=[{"text": self._prompt}],
                messages=[
                    {
                        "role": "user",
                        "content": [
                            {"text": _mensaje_usuario(transcripcion, catalogo)}
                        ],
                    }
                ],
                toolConfig={
                    "tools": [
                        {
                            "toolSpec": {
                                "name": NOMBRE_HERRAMIENTA,
                                "description": "Registra los datos extraídos.",
                                "inputSchema": {"json": esquema_salida(catalogo)},
                            }
                        }
                    ],
                    "toolChoice": {"tool": {"name": NOMBRE_HERRAMIENTA}},
                },
                inferenceConfig={"maxTokens": MAXIMO_TOKENS, "temperature": 0},
            )
        except (ClientError, BotoCoreError) as error:
            codigo = (
                error.response.get("Error", {}).get("Code")
                if isinstance(error, ClientError)
                else None
            )
            logger.warning("bedrock_fallo", extra={"codigo": codigo})
            raise ErrorExtractor(_MENSAJE_FALLO) from None
        return _entrada_de_la_herramienta(respuesta)


def _entrada_de_la_herramienta(respuesta: Mapping[str, Any]) -> Mapping[str, Any]:
    contenido = respuesta.get("output", {}).get("message", {}).get("content", [])
    for bloque in contenido if isinstance(contenido, list) else []:
        uso = bloque.get("toolUse") if isinstance(bloque, Mapping) else None
        if isinstance(uso, Mapping) and uso.get("name") == NOMBRE_HERRAMIENTA:
            entrada = uso.get("input")
            if isinstance(entrada, Mapping):
                return entrada
    raise ErrorExtractor(_MENSAJE_SALIDA)
