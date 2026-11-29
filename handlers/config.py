"""Lectura de la configuración de las Lambdas desde variables de entorno."""

import logging
import re
from collections.abc import Mapping

from adapters.aurora import VARIABLES_AURORA
from core.alerta import ReglasAviso
from core.errores import ErrorConfiguracion
from core.lista_blanca import ListaBlanca

__all__ = [
    "ANTIGUEDAD_POR_DEFECTO_SEGUNDOS",
    "ANTIGUEDAD_TOPE_SEGUNDOS",
    "VAR_ANTIGUEDAD_MAXIMA",
    "VAR_CONNECT_INSTANCE_ARN",
    "VAR_DEMO_ACTIVA",
    "VAR_FLUJO_CHECKIN_NOVA",
    "VAR_FLUJO_CONVERSACION",
    "VAR_MODO_CHECKIN",
    "VAR_FIN_LLAMADA_ACTIVA",
    "VAR_LISTA_BLANCA",
    "VAR_LLAMADAS_ACTIVAS",
    "VAR_PROTOCOLOS_ACTIVOS",
    "VAR_REGLAS_SIEMPRE",
    "aurora_configurada",
    "demo_activa",
    "flujo_checkin_nova",
    "flujo_conversacion_valido",
    "fin_llamada_activa",
    "lista_blanca_desde_entorno",
    "llamadas_activas",
    "modo_checkin",
    "protocolos_activos",
    "reglas_desde_entorno",
]

logger = logging.getLogger(__name__)

VAR_LLAMADAS_ACTIVAS = "LLAMADAS_ACTIVAS"
VAR_PROTOCOLOS_ACTIVOS = "PROTOCOLOS_ACTIVOS"
VAR_FLUJO_CONVERSACION = "CONNECT_FLUJO_CONVERSACION_ID"
VAR_MODO_CHECKIN = "MODO_CHECKIN"
VAR_FLUJO_CHECKIN_NOVA = "CONNECT_FLUJO_CHECKIN_NOVA_ID"
MODO_GUION = "guion"
MODO_NOVA = "nova"
# Igual que `AllowedPattern` de `ProtocolosActivos` en la plantilla de Irlanda.
_PATRON_PROTOCOLOS = re.compile(r"(|P[2-4](,P[2-4])*)")
# Igual que `AllowedPattern` de `ConnectFlujoCheckinId` (sin vacío).
_PATRON_FLUJO = re.compile(r"[A-Za-z0-9-]{1,64}")
VAR_LISTA_BLANCA = "LISTA_BLANCA"
VAR_DEMO_ACTIVA = "DEMO_ACTIVA"
VAR_CONNECT_INSTANCE_ARN = "CONNECT_INSTANCE_ARN"
VAR_FIN_LLAMADA_ACTIVA = "FIN_LLAMADA_ACTIVA"
VAR_ANTIGUEDAD_MAXIMA = "ANTIGUEDAD_MAXIMA_SEGUNDOS"
VAR_REGLAS_SIEMPRE = "REGLAS_SIEMPRE"
ANTIGUEDAD_POR_DEFECTO_SEGUNDOS = 900
# Igual que el máximo de la plantilla SAM (un día).
ANTIGUEDAD_TOPE_SEGUNDOS = 86400
# Un texto más largo que el tope ya no cabe: se rechaza antes de `int()`.
_MAX_CIFRAS_ANTIGUEDAD = len(str(ANTIGUEDAD_TOPE_SEGUNDOS)) + 1


def llamadas_activas(entorno: Mapping[str, str]) -> bool:
    """Indica si se permite llamar: solo `true` (sin mayúsculas ni espacios).

    Falla cerrado: cualquier otro valor, o la ausencia, es desactivado.
    """
    return entorno.get(VAR_LLAMADAS_ACTIVAS, "").strip().lower() == "true"


def aurora_configurada(entorno: Mapping[str, str]) -> bool:
    """Indica si hay alguna variable `DB_*` con valor (se quiere usar Aurora).

    Con alguna basta: si faltan otras, el adaptador falla nombrándolas, en vez
    de caer en silencio a la memoria.
    """
    return any(entorno.get(variable, "").strip() for variable in VARIABLES_AURORA)


def demo_activa(entorno: Mapping[str, str]) -> bool:
    """Indica si la demo temporal está encendida: solo `true` exacto.

    Falla cerrado: cualquier otro valor, o la ausencia, es apagada.
    """
    return entorno.get(VAR_DEMO_ACTIVA, "").strip().lower() == "true"


def lista_blanca_desde_entorno(entorno: Mapping[str, str]) -> ListaBlanca:
    """Crea la lista blanca desde `LISTA_BLANCA` (teléfonos separados por comas).

    La variable debe existir (puede estar vacía: no permite nada). Las entradas
    que no son E.164 se rechazan con `ErrorConfiguracion`, no se corrigen.
    """
    if VAR_LISTA_BLANCA not in entorno:
        raise ErrorConfiguracion(f"Falta la variable {VAR_LISTA_BLANCA}.")
    return ListaBlanca.desde_texto(entorno[VAR_LISTA_BLANCA])


def _antiguedad_maxima(entorno: Mapping[str, str]) -> int:
    """Lee la antigüedad máxima: entero de 1 a `ANTIGUEDAD_TOPE_SEGUNDOS`."""
    if VAR_ANTIGUEDAD_MAXIMA not in entorno:
        return ANTIGUEDAD_POR_DEFECTO_SEGUNDOS
    texto = entorno[VAR_ANTIGUEDAD_MAXIMA].strip()
    valido = (
        len(texto) <= _MAX_CIFRAS_ANTIGUEDAD
        and texto.isascii()
        and texto.isdigit()
        and 0 < int(texto) <= ANTIGUEDAD_TOPE_SEGUNDOS
    )
    if not valido:
        raise ErrorConfiguracion(
            f"La variable {VAR_ANTIGUEDAD_MAXIMA} debe ser un entero entre 1 y "
            f"{ANTIGUEDAD_TOPE_SEGUNDOS}."
        )
    return int(texto)


def reglas_desde_entorno(entorno: Mapping[str, str]) -> ReglasAviso:
    """Crea las reglas de aviso desde `ANTIGUEDAD_MAXIMA_SEGUNDOS` y `REGLAS_SIEMPRE`.

    Ambas son opcionales (900 s y ninguna regla). Los errores nombran la
    variable, nunca su valor.
    """
    antiguedad = _antiguedad_maxima(entorno)
    crudas = entorno.get(VAR_REGLAS_SIEMPRE, "").split(",")
    reglas = frozenset(r.strip() for r in crudas if r.strip())
    try:
        return ReglasAviso(reglas, antiguedad)
    except ErrorConfiguracion:
        raise ErrorConfiguracion(
            f"La variable {VAR_REGLAS_SIEMPRE} no es válida."
        ) from None


def fin_llamada_activa(entorno: Mapping[str, str]) -> bool:
    """Indica si el cierre de llamadas por evento está encendido: solo `true`.

    Falla cerrado: cualquier otro valor, o la ausencia, es apagado.
    """
    return entorno.get(VAR_FIN_LLAMADA_ACTIVA, "").strip().lower() == "true"


def modo_checkin(entorno: Mapping[str, str]) -> str:
    """Modo del check-in: `guion` o `nova`; falla cerrado a `guion`.

    Ausente es `guion` sin ruido; un valor que no es ninguno de los dos también
    es `guion`, y se anota en el log (sin el valor).
    """
    texto = entorno.get(VAR_MODO_CHECKIN, "")
    if texto in (MODO_GUION, MODO_NOVA):
        return texto
    if texto.strip():
        logger.warning("modo_checkin_invalido")
    return MODO_GUION


def flujo_checkin_nova(entorno: Mapping[str, str]) -> str:
    """Id del flujo del check-in Nova; obligatorio en modo `nova`.

    Lanza `ErrorConfiguracion` nombrando la variable, nunca su valor.
    """
    valor = entorno.get(VAR_FLUJO_CHECKIN_NOVA, "").strip()
    if not flujo_conversacion_valido(valor):
        raise ErrorConfiguracion(
            f"Falta la variable {VAR_FLUJO_CHECKIN_NOVA} (o no es válida)."
        )
    return valor


def flujo_conversacion_valido(valor: str) -> bool:
    """Indica si el id del flujo de conversación tiene la forma de un id de Connect."""
    return _PATRON_FLUJO.fullmatch(valor) is not None


def protocolos_activos(entorno: Mapping[str, str]) -> frozenset[str]:
    """Códigos de protocolo activos (`P2`, `P3`, `P4`) de `PROTOCOLOS_ACTIVOS`.

    Vacío o ausente, ninguno: la alerta avisa directamente al familiar, como
    antes de los protocolos. Falla cerrado: un valor que no cumple el patrón, o
    con protocolos pero sin un `CONNECT_FLUJO_CONVERSACION_ID` válido, deja los
    protocolos apagados y lo anota en el log (sin el valor). Así una mala
    configuración nunca deja una caída sin aviso.
    """
    texto = entorno.get(VAR_PROTOCOLOS_ACTIVOS, "").strip()
    if _PATRON_PROTOCOLOS.fullmatch(texto) is None:
        logger.warning("protocolos_activos_invalido")
        return frozenset()
    if not texto:
        return frozenset()
    if not flujo_conversacion_valido(entorno.get(VAR_FLUJO_CONVERSACION, "").strip()):
        logger.warning("flujo_conversacion_invalido")
        return frozenset()
    return frozenset(texto.split(","))
