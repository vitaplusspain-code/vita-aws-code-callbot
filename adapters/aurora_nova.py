"""Adaptador de Aurora de las Lambdas de Nova (implementa `RepositorioNova`).

Solo reconoce check-ins (`purpose = 'checkin'`) sin terminar y del contacto que
invoca (`connect_contact_id`). Todo SQL va parametrizado y en el esquema
`callbot`; la única escritura es `answered_at`, que `callbot` ya puede
actualizar. En los logs no va nunca un nombre ni un identificador.

`callbot_profile.interests` son los gustos. Las rutinas no existen en el
esquema: van siempre vacías.
"""

import re
from typing import Any

from pydantic import BaseModel, ConfigDict, StrictStr

from adapters.aurora import (
    ESQUEMA_CALLBOT,
    ClienteDataApi,
    param_texto,
    param_uuid,
    validar,
)
from core.checkin_guion import Trato
from core.errores import DatosInvalidos
from core.puertos_checkin import PROPOSITO_CHECKIN
from core.sesion_nova import LlamadaNova
from core.tipos import PATRON_UUID, NombrePersona, Uuid

__all__ = ["AuroraNova"]

_UUID = re.compile(PATRON_UUID)
_MENSAJE_RESPUESTA = "Respuesta inesperada de la base de datos."
_MENSAJE_CONTACTO = "El identificador de contacto no es válido."
_MENSAJE_ESCRITURA = "No se pudo marcar la llamada como contestada."
_UNA_FILA = 1

# Check-in sin terminar de ese contacto (`PROPOSITO_CHECKIN` es del código).
_EN_CURSO = (
    f"{{a}}purpose = '{PROPOSITO_CHECKIN}' AND {{a}}ended_at IS NULL "
    "AND {a}connect_contact_id = :contacto_id"
)
SQL_LLAMADA = (
    "SELECT c.id AS call_id, p.given_name AS nombre, cp.address_form AS trato, "
    "cp.interests AS gustos "
    f"FROM {ESQUEMA_CALLBOT}.callbot_call c "
    f"JOIN {ESQUEMA_CALLBOT}.callbot_person p ON p.id = c.person_id "
    f"JOIN {ESQUEMA_CALLBOT}.callbot_profile cp ON cp.person_id = p.id "
    f"WHERE {_EN_CURSO.format(a='c.')}"
)
SQL_CALL_ID = (
    f"SELECT id AS call_id FROM {ESQUEMA_CALLBOT}.callbot_call "
    f"WHERE {_EN_CURSO.format(a='')}"
)
SQL_CONTESTADA = (
    f"UPDATE {ESQUEMA_CALLBOT}.callbot_call "
    "SET answered_at = COALESCE(answered_at, now()) "
    f"WHERE id = :call_id AND {_EN_CURSO.format(a='')}"
)


class _FilaLlamada(BaseModel):
    """Fila de `SQL_LLAMADA`; el nombre no se refleja en los errores."""

    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    call_id: Uuid
    nombre: NombrePersona
    trato: Trato
    gustos: StrictStr | None


class _FilaCallId(BaseModel):
    """Fila de `SQL_CALL_ID`."""

    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    call_id: Uuid


def _contacto(contacto_id: str) -> list[dict[str, Any]]:
    """Parámetro del contacto, o `DatosInvalidos` si no es un UUID."""
    if not _UUID.fullmatch(contacto_id):
        raise DatosInvalidos(_MENSAJE_CONTACTO)
    return [param_texto("contacto_id", contacto_id.lower())]


def _una_fila(filas: list[dict[str, Any]]) -> dict[str, Any] | None:
    """La única fila, `None` si no hay y error si hay más de una."""
    if len(filas) > _UNA_FILA:
        raise DatosInvalidos(_MENSAJE_RESPUESTA)
    return filas[0] if filas else None


class AuroraNova(ClienteDataApi):
    """Lecturas y marca de `answered_at` de las Lambdas de Nova."""

    def llamada_en_curso(self, contacto_id: str) -> LlamadaNova | None:
        """Check-in en curso de ese contacto con los datos de la persona."""
        fila = _una_fila(self._leer(SQL_LLAMADA, _contacto(contacto_id)))
        if fila is None:
            return None
        datos = validar(_FilaLlamada, fila)
        return LlamadaNova(
            call_id=datos.call_id,
            nombre=datos.nombre,
            trato=datos.trato,
            gustos=datos.gustos,
            rutinas=None,
        )

    def call_id_en_curso(self, contacto_id: str) -> str | None:
        """`call_id` del check-in en curso de ese contacto."""
        fila = _una_fila(self._leer(SQL_CALL_ID, _contacto(contacto_id)))
        return None if fila is None else validar(_FilaCallId, fila).call_id

    def marcar_contestada(self, call_id: str, contacto_id: str) -> None:
        """Rellena `answered_at` si estaba vacío; exige tocar una fila."""
        parametros = [param_uuid("call_id", call_id), *_contacto(contacto_id)]
        if self._escribir(SQL_CONTESTADA, parametros) != _UNA_FILA:
            raise DatosInvalidos(_MENSAJE_ESCRITURA)
