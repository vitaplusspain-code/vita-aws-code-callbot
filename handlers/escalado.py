"""Construcción del escalador, compartida por la conversación y el fin de llamada.

Con `LLAMADAS_ACTIVAS` distinto de `true` solo se deja constancia
(`EscaladorDesactivado`). Con `true` se escala de verdad (`ServicioEscalado`):
si falta alguna variable de Aurora, de Connect o la lista blanca, lanza
`ErrorConfiguracion` (falla cerrado, no cae al registro).
"""

import os
from collections.abc import Mapping

from adapters.aurora_escalado import AuroraEscalado
from adapters.connect import ConnectAdapter
from core.escalar import EscaladorDesactivado, ServicioEscalado
from core.fin_llamada import Escalada, Escalador
from handlers.config import lista_blanca_desde_entorno, llamadas_activas

__all__ = ["EscaladorRoto", "construir_escalador", "construir_servicio_escalado"]


def construir_escalador(entorno: Mapping[str, str] | None = None) -> Escalador:
    """Escalador real con `LLAMADAS_ACTIVAS=true`; si no, solo registro."""
    entorno = os.environ if entorno is None else entorno
    if not llamadas_activas(entorno):
        return EscaladorDesactivado()
    return construir_servicio_escalado(entorno)


def construir_servicio_escalado(entorno: Mapping[str, str]) -> ServicioEscalado:
    """Servicio real de escalado; lanza `ErrorConfiguracion` si falta algo."""
    return ServicioEscalado(
        repositorio=AuroraEscalado.desde_entorno(entorno),
        canal=ConnectAdapter.desde_entorno(entorno),
        lista_blanca=lista_blanca_desde_entorno(entorno),
    )


class EscaladorRoto:
    """Escalador de una configuración inválida: cada intento falla cerrado.

    La conversación lo usa para no romper la respuesta a Lex; el servicio
    registra `escalado_fallido` y lo recoge el evento de fin de llamada.
    """

    def __init__(self, error: Exception) -> None:
        """Guarda el error de configuración que se relanzará."""
        self._error = error

    def escalar(self, escalada: Escalada) -> None:
        """Relanza el error de configuración."""
        raise self._error
