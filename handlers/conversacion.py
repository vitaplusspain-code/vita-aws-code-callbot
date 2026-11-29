"""Lambda de la conversación diaria: code hook de Amazon Lex V2.

Lex solo oye y habla; aquí se decide qué decir. Nunca se relanza una
excepción a Lex: ante cualquier fallo se atiende el riesgo si lo hay y se
cierra la llamada con un texto fijo. En los logs solo van datos de control
(paso, intentos, terminado, tipo de riesgo, nº de observaciones, sessionId):
nunca el turno, la frase ni el nombre.
"""

import copy
import functools
import os
import traceback
from typing import Any, cast

from aws_lambda_powertools import Logger
from aws_lambda_powertools.logging import utils as logging_utils

from adapters.conversacion_en_memoria import ContextoEnMemoria, RegistroSinPersistencia
from adapters.lex import construir_respuesta, parsear_evento
from core.conversacion_comun import TEXTOS, Trato, Turno
from core.conversar import ServicioConversacion, turno_de_emergencia
from core.errores import ErrorConfiguracion
from core.fin_llamada import Escalador
from core.interprete import InterpreteReglas
from core.protocolos.motor import EstadoProtocolo, TurnoProtocolo
from handlers.config import aurora_configurada
from handlers.escalado import EscaladorRoto, construir_escalador

__all__ = ["handler", "limpiar_cache"]

logger = Logger(service="callbot")
# El core usa `logging` estándar (no importa Powertools): sus registros salen
# por el mismo formato y nivel que los del handler.
logging_utils.copy_config_to_registered_loggers(source_logger=logger, include={"core"})

# Último recurso si ni siquiera se puede construir la respuesta normal.
_CLOSE_FIJO: dict[str, Any] = {
    "sessionState": {
        "dialogAction": {"type": "Close"},
        "intent": {
            "name": "Conversacion",
            "state": "Fulfilled",
            "slots": {"respuesta": None},
        },
        "sessionAttributes": {},
    },
    "messages": [
        {"contentType": "PlainText", "content": TEXTOS[Trato.USTED].cierre_error}
    ],
}


def _escalador() -> Escalador:
    """Escalador de la conversación; una mala configuración no rompe a Lex.

    Con el fallo se registra solo el tipo (`escalado_fallido`) y cada intento
    de escalar vuelve a fallar cerrado; el evento de fin de llamada recoge el aviso.
    """
    try:
        return construir_escalador(os.environ)
    except ErrorConfiguracion as error:  # el mensaje nombra variables: solo el tipo
        logger.error("escalado_fallido", extra={"tipo": type(error).__name__})
        return EscaladorRoto(error)


@functools.cache
def _servicio() -> ServicioConversacion:
    """Crea el servicio en la primera petición (no al importar).

    Con las variables `DB_*` usa Aurora; sin ellas, la memoria (demo local).
    """
    if aurora_configurada(os.environ):
        # Import perezoso: sin Aurora (demo local) no se carga el adaptador.
        from adapters.aurora_checkin import AuroraCheckin

        aurora = AuroraCheckin.desde_entorno(os.environ)
        return ServicioConversacion(
            aurora, aurora, InterpreteReglas(), escalador=_escalador()
        )
    return ServicioConversacion(
        contexto=ContextoEnMemoria.desde_entorno(os.environ),
        registro=RegistroSinPersistencia(),
        interprete=InterpreteReglas(),
        escalador=_escalador(),
    )


def limpiar_cache() -> None:
    """Olvida las dependencias creadas (para tests)."""
    _servicio.cache_clear()


def _registrar_turno(turno: Turno, session_id: str) -> None:
    riesgo = turno.senal_riesgo
    estado = turno.estado
    # El protocolo tiene `nodo`; la conversación diaria, `paso` (ids fijos del
    # guion). No se importa `EstadoCheckin` para no depender de P7.
    if isinstance(estado, EstadoProtocolo):
        paso = estado.nodo
    else:
        paso = cast(Any, estado).paso.value
    salida = turno.salida if isinstance(turno, TurnoProtocolo) else None
    logger.info(
        "turno",
        extra={
            "paso": paso,
            "salida": salida.codigo if salida else None,
            "intentos": estado.intentos,
            "terminado": turno.terminado,
            "riesgo": riesgo.kind.value if riesgo else None,
            "n_observaciones": len(turno.observaciones),
            "session_id": session_id,
        },
    )


def _origen(error: BaseException) -> str:
    """Fichero:línea donde se lanzó la excepción (sin ruta ni mensaje)."""
    marcos = traceback.extract_tb(error.__traceback__)
    if not marcos:
        return "desconocido"
    return f"{os.path.basename(marcos[-1].filename)}:{marcos[-1].lineno}"


def _servicio_registrado() -> ServicioConversacion:
    try:
        return _servicio()
    except ErrorConfiguracion as error:  # solo el tipo: el mensaje nombra variables
        logger.error("servicio_no_disponible", extra={"tipo": type(error).__name__})
        raise


def _registrar_sin_fallar(turno: Turno, session_id: str) -> None:
    try:
        _registrar_turno(turno, session_id)
    except Exception:  # un log roto no descarta el turno calculado
        pass


def _ms_restantes(context: object) -> int | None:
    """Milisegundos de Lambda que quedan; `None` si no se pueden saber."""
    leer = getattr(context, "get_remaining_time_in_millis", None)
    if not callable(leer):
        return None
    try:
        restante = leer()
    except Exception:  # sin dato fiable se escala: mejor avisar que callar
        return None
    return restante if isinstance(restante, int) else None


def _atender(evento: object, context: object = None) -> dict[str, Any]:
    entrada = parsear_evento(evento)
    servicio = _servicio_registrado()
    try:
        turno = servicio.responder(
            entrada.call_id,
            entrada.contacto_id,
            entrada.atributos,
            entrada.texto,
            ms_restantes=_ms_restantes(context),
        )
    except Exception as error:
        logger.error("fallo_de_turno", extra={"tipo": type(error).__name__})
        raise
    respuesta = construir_respuesta(turno, entrada.atributos)
    _registrar_sin_fallar(turno, entrada.session_id)
    return respuesta


def _emergencia(evento: object) -> dict[str, Any]:
    """Atiende el riesgo si lo hay; si no, cierra con el texto de error."""
    try:
        entrada = parsear_evento(evento)
        # Límite conocido: aquí no hay contexto, así que el trato es siempre usted
        # (ver `no_subir/proyecto/afinado-post-mvp.md`).
        turno = turno_de_emergencia(entrada.texto, Trato.USTED)
        return construir_respuesta(turno, entrada.atributos)
    except Exception:  # último recurso: respuesta fija
        return copy.deepcopy(_CLOSE_FIJO)


def _calentar() -> dict[str, Any]:
    """Crea el servicio (clientes de boto3) para que la primera frase vaya rápida."""
    try:
        _servicio()
    except Exception as error:  # calentar nunca falla: el fallo real saldrá en Lex
        logger.warning("calentar_sin_servicio", extra={"tipo": type(error).__name__})
    logger.info("calentado")
    return {"calentado": True}


@logger.inject_lambda_context(log_event=False)
def handler(event: object, context: object) -> dict[str, Any]:
    """Atiende un evento de Lex V2 y devuelve siempre una respuesta válida.

    Un evento `{"calentar": true}` (del lanzador) solo despierta la Lambda: los
    imports ya se pagaron al arrancar y aquí se crean los clientes (sin red ni
    Aurora). Lex nunca envía esa clave.
    """
    if isinstance(event, dict) and event.get("calentar") is True:
        return _calentar()
    try:
        return _atender(event, context)
    except Exception as error:  # última barrera: nunca se relanza a Lex
        logger.error(
            "error_inesperado",
            extra={"tipo": type(error).__name__, "origen": _origen(error)},
        )
        return _emergencia(event)
