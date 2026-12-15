"""Adaptador de Aurora de las Lambdas de Nova (implementa `RepositorioNova`).

Solo reconoce check-ins (`purpose = 'checkin'`) sin terminar y del contacto que
invoca (`connect_contact_id`). Todo SQL va parametrizado y en el esquema
`callbot`; la única escritura es `answered_at`, que `callbot` ya puede
actualizar. En los logs no va nunca un nombre ni un identificador.

`callbot_profile.interests` son los gustos. Las rutinas no existen en el
esquema: van siempre vacías.
"""

from collections.abc import Mapping
from typing import Any, Self

import boto3
from botocore.config import Config
from pydantic import BaseModel, ConfigDict, StrictBool, StrictStr

from adapters.aurora import (
    CONFIG_AURORA,
    ESQUEMA_CALLBOT,
    REGION_AURORA,
    VAR_BASE,
    VAR_CLUSTER,
    VAR_SECRETO,
    VARIABLES_AURORA,
    ClienteDataApi,
    param_texto,
    param_uuid,
    validar,
)
from core.checkin_guion import Trato
from core.errores import DatosInvalidos, ErrorConfiguracion
from core.escalar import VENTANA_CHECKIN_S
from core.puertos_checkin import PROPOSITO_CHECKIN
from core.sesion_nova import LlamadaNova
from core.tipos import NombrePersona, Uuid, es_uuid

__all__ = ["CONFIG_AURORA_NOVA", "AuroraNova"]

# Connect corta la Lambda a los 8 s: timeouts cortos y sin reintentos.
CONFIG_AURORA_NOVA = Config(
    region_name=REGION_AURORA,
    connect_timeout=1,
    read_timeout=3,
    retries={"total_max_attempts": 1, "mode": "standard"},
)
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
# Check-in reciente de ese contacto, también si ya terminó: el escalado asíncrono
# llega casi siempre después de colgar. La ventana es la de E1/E2.
SQL_LLAMADA_RECIENTE = (
    "SELECT id AS call_id, ended_at IS NOT NULL AS terminada "
    f"FROM {ESQUEMA_CALLBOT}.callbot_call "
    f"WHERE purpose = '{PROPOSITO_CHECKIN}' AND connect_contact_id = :contacto_id "
    f"AND requested_at > now() - make_interval(secs => {VENTANA_CHECKIN_S})"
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


class _FilaReciente(BaseModel):
    """Fila de `SQL_LLAMADA_RECIENTE`."""

    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    call_id: Uuid
    terminada: StrictBool


def _contacto(contacto_id: str) -> list[dict[str, Any]]:
    """Parámetro del contacto, o `DatosInvalidos` si no es un UUID."""
    if not es_uuid(contacto_id):
        raise DatosInvalidos(_MENSAJE_CONTACTO)
    return [param_texto("contacto_id", contacto_id.lower())]


def _una_fila(filas: list[dict[str, Any]]) -> dict[str, Any] | None:
    """La única fila, `None` si no hay y error si hay más de una."""
    if len(filas) > _UNA_FILA:
        raise DatosInvalidos(_MENSAJE_RESPUESTA)
    return filas[0] if filas else None


class AuroraNova(ClienteDataApi):
    """Lecturas y marca de `answered_at` de las Lambdas de Nova."""

    @classmethod
    def crear(
        cls,
        cluster_arn: str,
        secret_arn: str,
        database: str,
        config: Config = CONFIG_AURORA_NOVA,
    ) -> Self:
        """Crea el adaptador con un cliente de `rds-data` (por defecto, corto)."""
        cliente = boto3.client("rds-data", config=config)
        return cls(cliente, cluster_arn, secret_arn, database)

    @classmethod
    def desde_entorno_largo(cls, entorno: Mapping[str, str]) -> Self:
        """Como `desde_entorno`, con los timeouts largos de la Lambda asíncrona.

        `nova-escalado` no tiene a Connect esperando: usa la config del hito 1.
        """
        for variable in VARIABLES_AURORA:
            if not entorno.get(variable):
                raise ErrorConfiguracion(f"Falta la variable {variable}.")
        return cls.crear(
            entorno[VAR_CLUSTER],
            entorno[VAR_SECRETO],
            entorno[VAR_BASE],
            CONFIG_AURORA,
        )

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

    def llamada_reciente(self, contacto_id: str) -> tuple[str, bool] | None:
        """`(call_id, terminada)` del check-in reciente de ese contacto."""
        fila = _una_fila(self._leer(SQL_LLAMADA_RECIENTE, _contacto(contacto_id)))
        if fila is None:
            return None
        datos = validar(_FilaReciente, fila)
        return datos.call_id, datos.terminada

    def marcar_contestada(self, call_id: str, contacto_id: str) -> None:
        """Rellena `answered_at` si estaba vacío; exige tocar una fila."""
        parametros = [param_uuid("call_id", call_id), *_contacto(contacto_id)]
        if self._escribir(SQL_CONTESTADA, parametros) != _UNA_FILA:
            raise DatosInvalidos(_MENSAJE_ESCRITURA)
