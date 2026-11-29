"""Qué dispara la extracción: un objeto nuevo en S3 o una regla de Contact Lens.

No hay un evento genérico de «análisis listo». Se admiten tres formas, todas
validadas con patrones estrictos antes de usar nada:

- notificación de S3 (`Records[].s3`), con la clave codificada como URL;
- evento de EventBridge `Object Created` de S3 (`detail.object.key`);
- evento de reglas de Contact Lens (`detail-type` «Contact Lens Post Call Rules
  Matched», con `detail.contactArn`): solo trae el contacto y la hora, así que
  el objeto se busca por prefijo.
"""

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any
from urllib.parse import unquote_plus

from core.clave_transcripcion import (
    PREFIJO_ANALISIS,
    contacto_de_arn,
    contacto_de_clave,
)
from core.errores import EventoInvalido

__all__ = [
    "DIAS_DE_MARGEN",
    "TIPO_EVENTO_CONTACT_LENS",
    "SolicitudExtraccion",
    "solicitudes_de_evento",
]

logger = logging.getLogger(__name__)

TIPO_EVENTO_CONTACT_LENS = "Contact Lens Post Call Rules Matched"
_TIPO_EVENTO_S3 = "Object Created"
# La fecha de un evento de Contact Lens no puede alejarse más de esto de hoy: el
# día decide qué carpeta de S3 se lista.
DIAS_DE_MARGEN = 30
_MENSAJE = "El evento de la extracción no tiene el formato esperado."


@dataclass(frozen=True)
class SolicitudExtraccion:
    """Un contacto cuyo análisis hay que procesar.

    Con `clave` el objeto es conocido; sin ella hay que buscarlo con `dia`.
    """

    contacto_id: str
    clave: str | None = None
    dia: date | None = None


def solicitudes_de_evento(
    evento: object, *, censurada: bool = False, hoy: date | None = None
) -> tuple[SolicitudExtraccion, ...]:
    """Convierte el evento en solicitudes (puede ser ninguna: se ignora).

    Lanza `EventoInvalido` si no es ninguna de las formas admitidas o si falta
    algún dato imprescindible.
    """
    if not isinstance(evento, Mapping):
        raise EventoInvalido(_MENSAJE)
    if isinstance(evento.get("Records"), list):
        claves = [_clave_de_registro_s3(r) for r in evento["Records"]]
        return _de_claves(claves, censurada)
    tipo = evento.get("detail-type")
    detalle = evento.get("detail")
    if not isinstance(detalle, Mapping):
        raise EventoInvalido(_MENSAJE)
    if tipo == TIPO_EVENTO_CONTACT_LENS:
        return (_de_contact_lens(evento, detalle, hoy or datetime.now(UTC).date()),)
    if tipo == _TIPO_EVENTO_S3:
        objeto = detalle.get("object")
        clave = objeto.get("key") if isinstance(objeto, Mapping) else None
        if not isinstance(clave, str):
            raise EventoInvalido(_MENSAJE)
        return _de_claves([clave], censurada)
    raise EventoInvalido(_MENSAJE)


def _clave_de_registro_s3(registro: object) -> str:
    objeto = (
        registro.get("s3", {}).get("object") if isinstance(registro, Mapping) else None
    )
    clave = objeto.get("key") if isinstance(objeto, Mapping) else None
    if not isinstance(clave, str):
        raise EventoInvalido(_MENSAJE)
    return unquote_plus(clave)


def _de_claves(claves: list[str], censurada: bool) -> tuple[SolicitudExtraccion, ...]:
    solicitudes: list[SolicitudExtraccion] = []
    for clave in claves:
        contacto = contacto_de_clave(clave, censurada=censurada)
        if contacto is not None:
            solicitudes.append(SolicitudExtraccion(contacto, clave=clave))
        else:
            # Otra versión del análisis (p. ej. la censurada con la normal
            # elegida), otro fichero o una clave ajena: no se procesa, pero no
            # tira el resto del lote.
            logger.warning(
                "extraccion_objeto_ignorado",
                extra={"prefijo_esperado": clave.startswith(PREFIJO_ANALISIS)},
            )
    return tuple(solicitudes)


def _de_contact_lens(
    evento: Mapping[str, Any], detalle: Mapping[str, Any], hoy: date
) -> SolicitudExtraccion:
    arn = detalle.get("contactArn")
    contacto = contacto_de_arn(arn) if isinstance(arn, str) else None
    if contacto is None:
        raise EventoInvalido(_MENSAJE)
    momento = evento.get("time")
    try:
        dia = (
            datetime.fromisoformat(momento).date() if isinstance(momento, str) else None
        )
    except ValueError:
        dia = None
    if dia is None or abs(dia - hoy) > timedelta(days=DIAS_DE_MARGEN):
        raise EventoInvalido(_MENSAJE)
    return SolicitudExtraccion(contacto, dia=dia)
