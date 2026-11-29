"""Datos de la persona para la sesión del asistente de Nova (`UpdateSessionData`).

Sin dependencias (ni AWS ni PyYAML): lo importa la Lambda de datos de sesión.
Todo texto que llega de la base se limpia antes de entrar en el prompt.

La clave `contacto` es el `connect_contact_id` de la llamada. El prompt no la
muestra: la herramienta MCP «escalar» la recibe como argumento `llamada`, bien
inyectada desde `$.Custom.contacto` (`OverrideInputValues`, por confirmar) o
bien copiada por el modelo si el prompt la incluye.
"""

import re
import unicodedata

from core.checkin import trato_o_usted
from core.checkin_guion import Trato
from core.tipos import PATRON_UUID

__all__ = ["datos_de_sesion"]

_MAX_NOMBRE = 40
_MAX_TEXTO = 200
_UUID = re.compile(PATRON_UUID)
# Caracteres que podrían abrir etiquetas, variables o títulos dentro del prompt.
_PELIGROSOS = re.compile(r"[{}<>`#\[\]|]+")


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
    contacto: str | None = None,
) -> dict[str, str]:
    """Datos para `UpdateSessionData`: `nombre`, `trato`, `gustos`, `rutinas`.

    Si no hay gustos o rutinas, la clave va con cadena vacía. Un trato que no sea
    `Trato.TU` (o "tu") se trata como usted. Con `contacto` (UUID) añade esa
    clave, en minúsculas; un UUID mal formado lanza `ValueError`.
    """
    nombre_limpio = _limpiar(nombre, _MAX_NOMBRE)
    if not nombre_limpio:
        raise ValueError("El nombre es obligatorio.")
    datos = {
        "nombre": nombre_limpio,
        "trato": "tú" if trato_o_usted(trato) is Trato.TU else "usted",
        "gustos": _limpiar(gustos, _MAX_TEXTO),
        "rutinas": _limpiar(rutinas, _MAX_TEXTO),
    }
    if contacto is not None:
        if not _UUID.fullmatch(contacto):
            raise ValueError("El contacto debe ser un UUID.")
        datos["contacto"] = contacto.lower()
    return datos
