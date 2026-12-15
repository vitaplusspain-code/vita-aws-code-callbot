"""Lambda de `POST /pruebas`: lanza un carril del callbot para una persona.

Es para el equipo funcional de VitaPlus (botón «Llamar» de su web o PowerShell):
solo llama a personas de la base cuyo móvil esté en la lista blanca, nunca a un
número escrito a mano. Va detrás de dos interruptores, `LLAMADAS_ACTIVAS` y
`PRUEBAS_ACTIVAS` (apagado en producción). Nada de datos personales en los logs
ni en las respuestas de error.
"""

import functools
import os
from collections.abc import Mapping
from typing import Any

from aws_lambda_powertools import Logger
from aws_lambda_powertools.logging import utils as logging_utils

from adapters.aurora_pruebas import AuroraPruebas
from adapters.connect import ConnectAdapter
from core.errores import (
    AvisoInvalido,
    CarrilNoDisponible,
    CompaniaYaHechaHoy,
    ErrorBaseDatos,
    ErrorCallbot,
    ErrorCanal,
    ErrorConfiguracion,
    ErrorConnect,
    LlamadaEnCurso,
    LlamadasDesactivadas,
    PersonaNoEncontrada,
    PruebasDesactivadas,
    TelefonoNoPermitido,
)
from core.pruebas import ServicioPruebas, parsear_solicitud_json
from handlers.config import (
    flujo_checkin_nova,
    lista_blanca_desde_entorno,
    llamadas_activas,
    protocolos_activos,
    pruebas_activas,
)
from handlers.http import extraer_cuerpo, origen_del_error, respuesta_json
from handlers.servicio_aviso import avisar_alerta
from handlers.servicio_aviso import limpiar_cache as limpiar_cache_servicio

__all__ = ["handler", "limpiar_cache"]

logger = Logger(service="callbot")
# El core y los adapters usan `logging` estándar: salen por el mismo formato.
logging_utils.copy_config_to_registered_loggers(
    source_logger=logger, include={"core", "adapters"}
)

CODIGO_BASE_DATOS = ErrorBaseDatos.codigo
CODIGO_INTERNO = "error_interno"

# código -> (estado HTTP, texto fijo). Nunca se devuelve `str(e)`.
_RESPUESTAS_ERROR: Mapping[str, tuple[int, str]] = {
    AvisoInvalido.codigo: (400, "La solicitud no es válida."),
    PersonaNoEncontrada.codigo: (400, "La persona indicada no existe."),
    TelefonoNoPermitido.codigo: (403, "No se permite llamar a ese teléfono."),
    CarrilNoDisponible.codigo: (409, "Ese carril no se puede probar ahora."),
    LlamadaEnCurso.codigo: (409, "La persona ya tiene una llamada en curso."),
    CompaniaYaHechaHoy.codigo: (409, "Ya hay una llamada de compañía hoy."),
    LlamadasDesactivadas.codigo: (503, "El servicio de llamadas no está activo."),
    PruebasDesactivadas.codigo: (503, "Las pruebas no están activas."),
    CODIGO_BASE_DATOS: (500, "No se pudo completar la operación."),
    ErrorConnect.codigo: (500, "No se pudo iniciar la llamada."),
    ErrorConfiguracion.codigo: (500, "El servicio no está bien configurado."),
    CODIGO_INTERNO: (500, "Error interno."),
}
# Estados deliberados (interruptores): no son un fallo, se registran como aviso.
_CODIGOS_DELIBERADOS = frozenset(
    {LlamadasDesactivadas.codigo, PruebasDesactivadas.codigo}
)


@functools.cache
def _servicio() -> ServicioPruebas:
    """Crea el servicio en la primera petición (no al importar).

    `functools.cache` no guarda las excepciones: si falla, se reintenta. La
    compañía llama siempre con el flujo de Nova.
    """
    lista_blanca = lista_blanca_desde_entorno(os.environ)
    entorno_nova = {
        **os.environ,
        "CONNECT_CONTACT_FLOW_ID": flujo_checkin_nova(os.environ),
    }
    return ServicioPruebas(
        repositorio=AuroraPruebas.desde_entorno(os.environ),
        canal_nova=ConnectAdapter.desde_entorno(entorno_nova, lista_blanca),
        avisar_alerta=avisar_alerta,
        lista_blanca=lista_blanca,
        protocolos_activos=protocolos_activos(os.environ),
    )


def limpiar_cache() -> None:
    """Olvida el servicio creado (para tests)."""
    _servicio.cache_clear()
    limpiar_cache_servicio()


def _respuesta_error(codigo: str) -> dict[str, Any]:
    """Respuesta de error con el texto fijo del código (ya normalizado)."""
    estado, mensaje = _RESPUESTAS_ERROR[codigo]
    return respuesta_json(estado, {"error": {"codigo": codigo, "mensaje": mensaje}})


def _codigo_publico(error: ErrorCallbot) -> str:
    """Código que ve el cliente; lo que no está en la tabla es `error_interno`."""
    if isinstance(error, ErrorBaseDatos):
        return CODIGO_BASE_DATOS
    if isinstance(error, ErrorCanal):
        return ErrorConnect.codigo
    return error.codigo if error.codigo in _RESPUESTAS_ERROR else CODIGO_INTERNO


def _lanzar(evento: object) -> dict[str, Any]:
    """Flujo principal; las excepciones las traduce `handler`."""
    if not llamadas_activas(os.environ):
        raise LlamadasDesactivadas("Llamadas desactivadas por configuración.")
    if not pruebas_activas(os.environ):
        raise PruebasDesactivadas("Pruebas desactivadas por configuración.")
    solicitud = parsear_solicitud_json(extraer_cuerpo(evento))
    resultado = _servicio().lanzar(solicitud)
    return respuesta_json(
        202,
        {
            "estado": "lanzada",
            "carril": resultado.carril.value,
            "referencia": resultado.referencia,
            "resultado": resultado.resultado,
        },
    )


def _registrar_rechazo(error: ErrorCallbot, codigo: str, estado: int) -> None:
    """Registra un error del dominio: `error` si es 5xx, `warning` si no."""
    campos = {"codigo": codigo, "tipo": type(error).__name__}
    if estado >= 500 and codigo not in _CODIGOS_DELIBERADOS:
        logger.error("prueba_fallida", extra=campos)
    else:
        logger.warning("prueba_rechazada", extra=campos)


@logger.inject_lambda_context(log_event=False)
def handler(event: object, context: object) -> dict[str, Any]:
    """Atiende un evento proxy de API Gateway REST para `POST /pruebas`."""
    try:
        return _lanzar(event)
    except ErrorCallbot as error:
        codigo = _codigo_publico(error)
        _registrar_rechazo(error, codigo, _RESPUESTAS_ERROR[codigo][0])
    except Exception as error:  # última barrera: nunca se filtra nada al cliente
        codigo = CODIGO_INTERNO
        logger.error(
            "error_inesperado",
            extra={
                "codigo": codigo,
                "tipo": type(error).__name__,
                "origen": origen_del_error(error),
            },
        )
    return _respuesta_error(codigo)
