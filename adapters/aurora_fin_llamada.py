"""Adaptador de Aurora del fin de llamada: cierra la llamada de un contacto.

Dos sentencias por la Data API: primero se lee la llamada abierta de ese
`connect_contact_id` y luego se cierra con un UPDATE que repite `ended_at IS
NULL`. Así, una llamada que la conversación ya cerró (`answered`) nunca se
pisa, y si algo falla entre las dos un reintento repite las dos sin daño. Solo
se escribe `ended_at` y `outcome` (permisos de `callbot`, ver
`propuesta-vistas-y-permisos.sql`). Todo SQL va parametrizado; en los logs no
va nunca un contacto ni un teléfono.

`pendiente_escalado` también devuelve las llamadas de protocolo ya reclamadas
cuyo aviso no ha salido: así un reintento de E2 (tras `EscaladoEnCurso`) vuelve
a encontrarlas y el escalador decide si espera, retoma o termina.
"""

import re
from typing import Any

from pydantic import BaseModel, ConfigDict, StrictBool, StrictStr

from adapters.aurora import (
    ESQUEMA_CALLBOT,
    ClienteDataApi,
    condicion_aviso_salido,
    param_texto,
    param_texto_o_nulo,
    param_uuid,
    validar,
)
from core.errores import DatosInvalidos, ErrorBaseDatos, PropositoDesconocido
from core.fin_llamada import (
    PROPOSITOS_CONOCIDOS,
    PROPOSITOS_PROTOCOLO,
    CierreLlamada,
    Resultado,
)
from core.lanzador import VERSION_NOVA_PRUEBA
from core.tipos import PATRON_UUID, Uuid

__all__ = ["AuroraFinLlamada"]

_UUID = re.compile(PATRON_UUID)
_UNA_FILA = 1
_MENSAJE_CONTACTO = "El identificador de contacto no es válido."
_MENSAJE_RESPUESTA = "Respuesta inesperada de la base de datos."
_MENSAJE_PROPOSITO = "Propósito de llamada desconocido."

_ABIERTA = "connect_contact_id = :contacto_id AND ended_at IS NULL"

# `answered_at IS NULL` solo es señal en el check-in: la conversación lo marca
# en el primer turno guardado; en los avisos a familiares no lo escribe nadie.
_COLUMNAS = (
    "SELECT id AS call_id, purpose AS proposito, "
    "(answered_at IS NULL) AS sin_conversacion, protocol_exit "
    f"FROM {ESQUEMA_CALLBOT}.callbot_call "
)
SQL_BUSCAR = f"{_COLUMNAS}WHERE {_ABIERTA}"
# Llamadas ya cerradas con el escalado pendiente: sin reclamar o, en protocolos,
# reclamadas pero sin aviso salido (E1 falló, murió o sigue en marcha). El check-in
# nunca se reclama. Los propósitos son constantes, no datos.
_NO_ES_PRUEBA = f"script_version IS DISTINCT FROM '{VERSION_NOVA_PRUEBA}'"
_PROTOCOLOS_SQL = ", ".join(f"'{p}'" for p in sorted(PROPOSITOS_PROTOCOLO))
SQL_PENDIENTE = (
    f"{_COLUMNAS}WHERE connect_contact_id = :contacto_id "
    "AND ended_at IS NOT NULL "
    # Fila de solo registro (inactividad de noche): nunca se escala.
    "AND error_code IS DISTINCT FROM 'inactividad_nocturna' "
    # La compañía de prueba (`/pruebas`) no escala a la familia si no contesta.
    f"AND ((purpose = 'checkin' AND {_NO_ES_PRUEBA} AND escalated_at IS NULL) "
    f"OR (purpose IN ({_PROTOCOLOS_SQL}) AND (escalated_at IS NULL "
    f"OR NOT EXISTS ({condicion_aviso_salido('callbot_call.id')}))))"
)
SQL_CERRAR = (
    f"UPDATE {ESQUEMA_CALLBOT}.callbot_call "
    "SET ended_at = COALESCE(CAST(:fin AS timestamptz), now()), "
    "outcome = :resultado "
    f"WHERE id = :call_id AND {_ABIERTA}"
)


class _FilaLlamada(BaseModel):
    """Fila de `SQL_BUSCAR` y `SQL_PENDIENTE`."""

    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    call_id: Uuid
    proposito: StrictStr
    sin_conversacion: StrictBool
    protocol_exit: StrictStr | None


def _una_fila(filas: list[dict[str, Any]]) -> _FilaLlamada | None:
    if not filas:
        return None
    if len(filas) > 1:
        raise DatosInvalidos(_MENSAJE_RESPUESTA)
    return validar(_FilaLlamada, filas[0])


def _cierre(llamada: _FilaLlamada) -> CierreLlamada:
    return CierreLlamada(
        llamada.call_id,
        llamada.proposito,
        llamada.sin_conversacion,
        llamada.protocol_exit,
    )


def _exigir_uuid(contacto_id: str) -> None:
    if not _UUID.fullmatch(contacto_id):
        raise DatosInvalidos(_MENSAJE_CONTACTO)


class AuroraFinLlamada(ClienteDataApi):
    """Cierra llamadas en Aurora (implementa `RepositorioFinLlamada`)."""

    def cerrar(
        self, contacto_id: str, resultado: Resultado, fin: str | None
    ) -> CierreLlamada | None:
        """Cierra la llamada abierta del contacto; `None` si no hay ninguna.

        Un propósito que no se conoce lanza `PropositoDesconocido` antes de
        escribir: esa llamada no es de este flujo y no se toca.
        """
        _exigir_uuid(contacto_id)
        filas = self._leer(SQL_BUSCAR, [param_texto("contacto_id", contacto_id)])
        llamada = _una_fila(filas)
        if llamada is None:
            return None
        if llamada.proposito not in PROPOSITOS_CONOCIDOS:
            raise PropositoDesconocido(_MENSAJE_PROPOSITO)
        parametros = [
            param_texto("resultado", resultado.value),
            param_texto_o_nulo("fin", fin),
            param_uuid("call_id", llamada.call_id),
            param_texto("contacto_id", contacto_id),
        ]
        escritas = self._escribir(SQL_CERRAR, parametros)
        if escritas == 0:
            return None
        if escritas != _UNA_FILA:
            raise ErrorBaseDatos(_MENSAJE_RESPUESTA)
        return _cierre(llamada)

    def pendiente_escalado(self, contacto_id: str) -> CierreLlamada | None:
        """Llamada cerrada de ese contacto con el escalado sin reclamar."""
        _exigir_uuid(contacto_id)
        filas = self._leer(SQL_PENDIENTE, [param_texto("contacto_id", contacto_id)])
        llamada = _una_fila(filas)
        return None if llamada is None else _cierre(llamada)
