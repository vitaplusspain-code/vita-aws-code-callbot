"""Prompt de orquestación de la conversación libre (Nova Sonic): carga y datos.

El prompt vive en `connect/nova/prompt-conversacion-v1.yaml` y es estático: se
sube una vez a Connect. Los datos de la persona llegan por sesión
(`UpdateSessionData`) y se construyen con `datos_de_sesion`. Nada de AWS.

PyYAML solo está en `requirements-dev.txt`: el prompt se valida en CI y se sube
por plantilla; este módulo no corre en una Lambda.
"""

import re
import unicodedata
from pathlib import Path
from typing import Any

import yaml

from core.checkin import trato_o_usted
from core.checkin_guion import Trato

__all__ = [
    "RUTA_PROMPT",
    "VERSION_PROMPT_CONVERSACION",
    "cargar_prompt",
    "datos_de_sesion",
    "validar_prompt",
    "variables_de",
    "variables_documentadas",
]

VERSION_PROMPT_CONVERSACION = "conversacion-v1"

RUTA_PROMPT = (
    Path(__file__).resolve().parent.parent
    / "connect"
    / "nova"
    / "prompt-conversacion-v1.yaml"
)

PREFILL_RESPUESTA = "<message>"
VARIABLES_CONNECT = frozenset({"$.transcript", "$.locale"})
_PREFIJO_CUSTOM = "$.Custom."
_MAX_NOMBRE = 40
_MAX_TEXTO = 200

_VARIABLE = re.compile(r"\{\{\s*([^{}]*?)\s*\}\}")
_LLAVES = re.compile(r"\{\{|\}\}")
_DOCUMENTADA = re.compile(r"^#\s+-\s+(\$\.\w+(?:\.\w+)?)\s*:", re.MULTILINE)
# Caracteres que podrían abrir etiquetas, variables o títulos dentro del prompt.
_PELIGROSOS = re.compile(r"[{}<>`#\[\]|]+")


def _leer_fichero() -> str:
    return RUTA_PROMPT.read_text(encoding="utf-8").replace("\r\n", "\n")


def variables_de(texto: str) -> set[str]:
    """Variables `{{...}}` que aparecen en el texto (sin las llaves)."""
    return set(_VARIABLE.findall(texto))


def variables_documentadas() -> set[str]:
    """Variables que la cabecera del fichero documenta (`# - $.Custom.x:`)."""
    return set(_DOCUMENTADA.findall(_leer_fichero()))


def cargar_prompt() -> dict[str, Any]:
    """Carga el YAML del prompt y lo valida."""
    prompt = yaml.safe_load(_leer_fichero())
    validar_prompt(prompt)
    return prompt


def _textos(prompt: dict[str, Any]) -> list[str]:
    return [prompt["system"], *(m["content"] for m in prompt["messages"])]


def validar_prompt(prompt: object) -> None:
    """Comprueba la estructura y las variables. Lanza `ValueError` si falla."""
    if not isinstance(prompt, dict):
        raise ValueError("El prompt debe ser un mapa YAML con system y messages.")
    system = prompt.get("system")
    if not isinstance(system, str) or not system.strip():
        raise ValueError("Falta 'system' (texto no vacío).")
    mensajes = prompt.get("messages")
    if not isinstance(mensajes, list) or not mensajes:
        raise ValueError("Falta 'messages' (lista no vacía).")
    for mensaje in mensajes:
        if (
            not isinstance(mensaje, dict)
            or mensaje.get("role") not in {"user", "assistant"}
            or not isinstance(mensaje.get("content"), str)
        ):
            raise ValueError("Cada mensaje necesita role user/assistant y content.")
    ultimo = mensajes[-1]
    if ultimo["role"] != "assistant" or ultimo["content"].strip() != PREFILL_RESPUESTA:
        raise ValueError("El último mensaje debe ser el prefill assistant '<message>'.")
    _validar_variables(prompt)


def _validar_variables(prompt: dict[str, Any]) -> None:
    documentadas = variables_documentadas()
    for texto in _textos(prompt):
        usadas = variables_de(texto)
        if len(_LLAVES.findall(texto)) != 2 * len(_VARIABLE.findall(texto)):
            raise ValueError("Hay llaves dobles mal formadas en el prompt.")
        for variable in usadas:
            if variable in VARIABLES_CONNECT:
                continue
            if variable.startswith(_PREFIJO_CUSTOM) and variable in documentadas:
                continue
            raise ValueError(f"Variable no permitida o sin documentar: {variable}")


def _limpiar(valor: str | None, maximo: int) -> str:
    """Normaliza, quita lo que pueda colarse como instrucción y acota."""
    if not valor:
        return ""
    normal = unicodedata.normalize("NFKC", valor)
    sin_control = "".join(
        " " if unicodedata.category(c).startswith("C") else c for c in normal
    )
    limpio = _PELIGROSOS.sub(" ", sin_control)
    return " ".join(limpio.split())[:maximo].strip()


def datos_de_sesion(
    *,
    nombre: str,
    trato: Trato | str,
    gustos: str | None = None,
    rutinas: str | None = None,
) -> dict[str, str]:
    """Datos para `UpdateSessionData`: siempre `nombre`, `trato`, `gustos`, `rutinas`.

    Si no hay gustos o rutinas, la clave va con cadena vacía. Un trato que no sea
    `Trato.TU` (o "tu") se trata como usted.
    """
    nombre_limpio = _limpiar(nombre, _MAX_NOMBRE)
    if not nombre_limpio:
        raise ValueError("El nombre es obligatorio.")
    return {
        "nombre": nombre_limpio,
        "trato": "tú" if trato_o_usted(trato) is Trato.TU else "usted",
        "gustos": _limpiar(gustos, _MAX_TEXTO),
        "rutinas": _limpiar(rutinas, _MAX_TEXTO),
    }
