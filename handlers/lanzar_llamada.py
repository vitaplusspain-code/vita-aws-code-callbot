"""Lambda de `POST /avisos`: valida el aviso y pide la llamada a Connect."""

import functools
import os
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from aws_lambda_powertools import Logger

from adapters.connect import ConnectAdapter
from adapters.persona_en_memoria import PersonaEnMemoria
from core.aviso import Aviso, AvisoAlerta, parsear_cuerpo_json
from core.errores import (
    AvisoInvalido,
    ErrorBaseDatos,
    ErrorCallbot,
    ErrorConfiguracion,
    ErrorConnect,
    LlamadasDesactivadas,
    PersonaNoEncontrada,
    TelefonoNoPermitido,
)
from core.lista_blanca import ListaBlanca
from core.mensaje import construir_mensaje_caso
from core.telefono import enmascarar_telefono
from handlers.config import (
    demo_activa,
    lista_blanca_desde_entorno,
    llamadas_activas,
)
from handlers.http import extraer_cuerpo, origen_del_error, respuesta_json
from handlers.servicio_aviso import avisar_alerta
from handlers.servicio_aviso import limpiar_cache as limpiar_cache_servicio

__all__ = ["handler", "limpiar_cache"]

logger = Logger(service="callbot")

CODIGO_INTERNO = "error_interno"
# código -> (estado HTTP, texto fijo). Nunca se devuelve `str(e)`.
_RESPUESTAS_ERROR: Mapping[str, tuple[int, str]] = {
    LlamadasDesactivadas.codigo: (503, "El servicio de llamadas no está activo."),
    AvisoInvalido.codigo: (400, "El aviso no es válido."),
    PersonaNoEncontrada.codigo: (400, "La persona indicada no existe."),
    TelefonoNoPermitido.codigo: (403, "No se permite llamar a ese teléfono."),
    ErrorBaseDatos.codigo: (500, "No se pudo registrar el aviso."),
    ErrorConnect.codigo: (500, "No se pudo iniciar la llamada."),
    ErrorConfiguracion.codigo: (500, "El servicio no está bien configurado."),
    CODIGO_INTERNO: (500, "Error interno."),
}


@dataclass(frozen=True)
class _Dependencias:
    connect: ConnectAdapter
    personas: PersonaEnMemoria
    lista_blanca: ListaBlanca


@functools.cache
def _dependencias() -> _Dependencias:
    """Crea las dependencias en la primera petición (no al importar).

    `functools.cache` no guarda las excepciones: si falla, se reintenta.
    """
    return _Dependencias(
        connect=ConnectAdapter.desde_entorno(os.environ),
        personas=PersonaEnMemoria.desde_entorno(os.environ),
        lista_blanca=lista_blanca_desde_entorno(os.environ),
    )


def limpiar_cache() -> None:
    """Olvida las dependencias creadas (para tests)."""
    _dependencias.cache_clear()
    limpiar_cache_servicio()


def _respuesta_error(codigo: str) -> dict[str, Any]:
    """Respuesta de error con el texto fijo del código (ya normalizado)."""
    estado, mensaje = _RESPUESTAS_ERROR[codigo]
    return respuesta_json(estado, {"error": {"codigo": codigo, "mensaje": mensaje}})


def _lanzar(evento: object) -> dict[str, Any]:
    """Flujo principal; las excepciones las traduce `handler`."""
    if not llamadas_activas(os.environ):
        raise LlamadasDesactivadas("Llamadas desactivadas por configuración.")
    aviso = parsear_cuerpo_json(extraer_cuerpo(evento))
    if isinstance(aviso, AvisoAlerta):
        return _avisar_alerta(aviso)
    if not demo_activa(os.environ):
        raise AvisoInvalido("La demo está apagada.")
    return _lanzar_demo(aviso)


def _avisar_alerta(aviso: AvisoAlerta) -> dict[str, Any]:
    """Ruta de VitaPlus: misma respuesta sea cual sea el desenlace."""
    avisar_alerta(aviso.alert_id)
    return respuesta_json(202, {"estado": "recibido"})


def _lanzar_demo(aviso: Aviso) -> dict[str, Any]:
    """Ruta de demo: persona y caso en memoria (se borrará)."""
    dependencias = _dependencias()
    persona = dependencias.personas.obtener(aviso.persona_id)
    telefono = persona.familiar.telefono
    if not dependencias.lista_blanca.permite(telefono):
        raise TelefonoNoPermitido("Teléfono fuera de la lista blanca.")
    mensaje = construir_mensaje_caso(
        aviso.caso, persona.nombre, persona.familiar.nombre
    )
    contact_id = dependencias.connect.iniciar_llamada(telefono, mensaje)
    logger.info(
        "llamada_iniciada",
        extra={"telefono": enmascarar_telefono(telefono), "contact_id": contact_id},
    )
    return respuesta_json(200, {"contact_id": contact_id})


def _registrar_rechazo(error: ErrorCallbot, codigo: str, estado: int) -> None:
    """Registra un error del dominio: `error` si es 5xx, `warning` si no.

    El 503 de llamadas desactivadas es un estado deliberado (interruptor de
    configuración), no un fallo: se registra como `warning`.
    """
    campos = {"codigo": codigo, "tipo": type(error).__name__}
    if estado >= 500 and codigo != LlamadasDesactivadas.codigo:
        logger.error("aviso_fallido", extra=campos)
    else:
        logger.warning("aviso_rechazado", extra=campos)


@logger.inject_lambda_context(log_event=False)
def handler(event: object, context: object) -> dict[str, Any]:
    """Atiende un evento proxy de API Gateway REST para `POST /avisos`."""
    try:
        return _lanzar(event)
    except ErrorCallbot as error:
        codigo = error.codigo if error.codigo in _RESPUESTAS_ERROR else CODIGO_INTERNO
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
