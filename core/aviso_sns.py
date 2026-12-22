"""Aviso entrante por SNS: saca solo el id de la alerta del mensaje.

El cuerpo trae la fila de la alerta y datos de los cuidadores. Aquí no se usa
nada de eso ni se refleja en ningún error (decisión 42). El nombre exacto del
campo del id está pendiente de confirmar con VitaPlus, así que se aceptan
las formas plausibles y se valida el formato (UUID).
"""

import json
from collections.abc import Mapping
from typing import Any

from core.aviso import parsear_aviso_alerta
from core.errores import AvisoInvalido

__all__ = ["TAMANO_MAXIMO_MENSAJE", "extraer_alert_id"]

# SNS admite hasta 256 KiB; un mensaje más grande no es de la alerta.
TAMANO_MAXIMO_MENSAJE = 256 * 1024

_CLAVES_ESPECIFICAS = ("alert_id", "alertId")
_CLAVE_GENERICA = "id"
_SOBRES = ("detail", "data")
_ALERTA = "alert"
_MENSAJE_FIJO = "El aviso no es válido: no se encuentra el id de la alerta."


class _ClaveDuplicadaError(ValueError):
    """Un objeto JSON repite una clave."""


def _sin_duplicadas(pares: list[tuple[str, object]]) -> dict[str, object]:
    objeto = dict(pares)
    if len(objeto) != len(pares):
        raise _ClaveDuplicadaError
    return objeto


def _como_uuid(valor: object) -> str | None:
    """El UUID en minúsculas, o `None` si `valor` no lo es."""
    if not isinstance(valor, str):
        return None
    try:
        return parsear_aviso_alerta({"alert_id": valor}).alert_id
    except AvisoInvalido:
        return None


def _objeto(base: Mapping[str, object], clave: str) -> dict[str, object] | None:
    valor = base.get(clave)
    return valor if isinstance(valor, dict) else None


def _niveles(
    raiz: dict[str, object],
) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    """Objetos donde buscar: (`alert`, resto), del más externo al más interno.

    Solo se baja por `detail`/`data` y por `alert`; nunca por listas.
    """
    bases = [raiz]
    bases += [o for o in (_objeto(raiz, s) for s in _SOBRES) if o is not None]
    alertas = [o for o in (_objeto(b, _ALERTA) for b in bases) if o is not None]
    return alertas, bases


def _buscar_en_cuerpo(raiz: dict[str, object]) -> str | None:
    """Nombres específicos en cualquier nivel; luego `id` en `alert`; luego `id`.

    El `id` de un sobre puede ser el del evento, por eso va el último.
    """
    alertas, bases = _niveles(raiz)
    candidatos = [
        (nivel, clave) for nivel in alertas + bases for clave in _CLAVES_ESPECIFICAS
    ]
    candidatos += [(nivel, _CLAVE_GENERICA) for nivel in alertas + bases]
    for nivel, clave in candidatos:
        encontrado = _como_uuid(nivel.get(clave))
        if encontrado is not None:
            return encontrado
    return None


def _buscar_en_atributos(atributos: object) -> str | None:
    if not isinstance(atributos, Mapping):
        return None
    for clave in _CLAVES_ESPECIFICAS:
        atributo = atributos.get(clave)
        if isinstance(atributo, Mapping):
            encontrado = _como_uuid(atributo.get("Value"))
            if encontrado is not None:
                return encontrado
    return None


def _cargar(mensaje: object) -> Any:
    if not isinstance(mensaje, str) or len(mensaje) > TAMANO_MAXIMO_MENSAJE:
        return None
    try:
        return json.loads(mensaje, object_pairs_hook=_sin_duplicadas)
    except (ValueError, RecursionError):
        return None


def extraer_alert_id(mensaje: object, atributos: object) -> str:
    """Devuelve el id de la alerta (UUID en minúsculas) o lanza `AvisoInvalido`.

    Busca primero en los atributos del mensaje (`alert_id`, `alertId`) y luego
    en el cuerpo JSON. El error lleva un texto fijo y no arrastra contexto.
    """
    encontrado = _buscar_en_atributos(atributos)
    if encontrado is None:
        datos = _cargar(mensaje)
        if isinstance(datos, dict):
            encontrado = _buscar_en_cuerpo(datos)
    if encontrado is None:
        raise AvisoInvalido(_MENSAJE_FIJO) from None
    return encontrado
