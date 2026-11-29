"""Dónde deja Connect el análisis de la llamada y cómo sacar de ahí el contacto.

Ruta en el bucket de la instancia (documentación oficial de Contact Lens):
`Analysis/Voice/AAAA/MM/DD/{contactId}_analysis_{AAAA-MM-DDThh:mm:ssZ}.json`, y
la versión censurada en `Analysis/Voice/Redacted/...` con `_analysis_redacted_`.
Todo lo que viene de un evento se valida con patrones estrictos antes de usarlo.
"""

import re
from datetime import date

__all__ = [
    "PREFIJO_ANALISIS",
    "contacto_de_arn",
    "contacto_de_clave",
    "prefijo_de_busqueda",
]

PREFIJO_ANALISIS = "Analysis/Voice/"
_UUID = r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
_FECHA = r"\d{4}/\d{2}/\d{2}"
_MARCA = r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z"
_NORMAL = re.compile(
    rf"Analysis/Voice/{_FECHA}/(?P<id>{_UUID})_analysis_{_MARCA}\.json"
)
_CENSURADA = re.compile(
    rf"Analysis/Voice/Redacted/{_FECHA}/(?P<id>{_UUID})_analysis_redacted_{_MARCA}"
    r"\.json"
)
_ARN_CONTACTO = re.compile(
    r"arn:aws:connect:[a-z0-9-]+:\d{12}:instance/[0-9a-fA-F-]{36}/contact/"
    rf"(?P<id>{_UUID})"
)


def contacto_de_clave(clave: str, *, censurada: bool = False) -> str | None:
    """Contacto del objeto de análisis, o `None` si la clave no es la esperada.

    Con `censurada=False` solo vale la versión normal (la censurada se ignora);
    con `True`, solo la censurada.
    """
    patron = _CENSURADA if censurada else _NORMAL
    encontrada = patron.fullmatch(clave)
    return encontrada.group("id").lower() if encontrada else None


def contacto_de_arn(arn: str) -> str | None:
    """Contacto de un `contactArn`, o `None` si no tiene la forma esperada."""
    encontrada = _ARN_CONTACTO.fullmatch(arn)
    return encontrada.group("id").lower() if encontrada else None


def prefijo_de_busqueda(contacto_id: str, dia: date, *, censurada: bool = False) -> str:
    """Prefijo S3 con el que listar el análisis de un contacto un día dado."""
    carpeta = f"{PREFIJO_ANALISIS}{'Redacted/' if censurada else ''}"
    nombre = "analysis_redacted_" if censurada else "analysis_"
    return f"{carpeta}{dia:%Y/%m/%d}/{contacto_id}_{nombre}"
