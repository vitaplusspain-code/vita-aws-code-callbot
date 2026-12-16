"""Lo común de las Lambdas de Nova que recibe el flujo de Connect.

Interpreta el evento estándar del bloque «AWS Lambda function» y decide si la
instancia que invoca es la nuestra. Sin datos personales en los logs.
"""

import re
from collections.abc import Mapping

from core.errores import ErrorConfiguracion

__all__ = [
    "VAR_INSTANCIA",
    "contacto_de_evento",
    "instancia_de_arn",
    "instancia_permitida",
]

VAR_INSTANCIA = "CONNECT_INSTANCE_ID"
_INSTANCIA = re.compile(r":instance/([^/]+)")


def instancia_de_arn(arn: object) -> str | None:
    """Id de la instancia de un ARN `...:instance/<id>`, o `None`."""
    encontrado = _INSTANCIA.search(arn) if isinstance(arn, str) else None
    return encontrado[1].lower() if encontrado else None


def contacto_de_evento(event: object) -> tuple[str | None, str | None]:
    """`(instancia, contacto)` del evento estándar de Connect.

    Forma: `Details.ContactData.ContactId` e `InstanceARN`. Cualquier otra
    forma da `(None, None)`.
    """
    detalle = event.get("Details") if isinstance(event, dict) else None
    datos = detalle.get("ContactData") if isinstance(detalle, dict) else None
    if not isinstance(datos, dict):
        return None, None
    contacto = datos.get("ContactId")
    contacto = contacto if isinstance(contacto, str) else None
    return instancia_de_arn(datos.get("InstanceARN")), contacto


def instancia_permitida(instancia: str | None, entorno: Mapping[str, str]) -> bool:
    """Indica si la instancia del evento es la propia (falla cerrado).

    Sin instancia en el evento no se permite. Si falta `CONNECT_INSTANCE_ID`
    lanza `ErrorConfiguracion`: sin saber cuál es la nuestra no se atiende a nadie.
    """
    propia = entorno.get(VAR_INSTANCIA, "").strip().lower()
    if not propia:
        raise ErrorConfiguracion(f"Falta la variable {VAR_INSTANCIA}.")
    return instancia is not None and instancia == propia
