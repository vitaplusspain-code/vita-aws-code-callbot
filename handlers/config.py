"""Lectura de la configuración de las Lambdas desde variables de entorno."""

import logging
import re
from collections.abc import Mapping
from datetime import time

from adapters.aurora import VARIABLES_AURORA
from core.alerta import ReglasAviso
from core.errores import ErrorConfiguracion
from core.horario_alertas import HORA_INICIO_NOCHE
from core.lanzador import HORA_MAXIMA_CALL_TIME
from core.lista_blanca import ListaBlanca

__all__ = [
    "ANTIGUEDAD_POR_DEFECTO_SEGUNDOS",
    "ANTIGUEDAD_TOPE_SEGUNDOS",
    "VAR_ANTIGUEDAD_MAXIMA",
    "VAR_CONNECT_INSTANCE_ARN",
    "VAR_DEMO_ACTIVA",
    "VAR_FLUJO_CONVERSACION",
    "VAR_FRANJA_HORA_FIN",
    "VAR_INICIO_NOCHE",
    "VAR_FIN_LLAMADA_ACTIVA",
    "VAR_LISTA_BLANCA",
    "VAR_LLAMADAS_ACTIVAS",
    "VAR_PROTOCOLOS_ACTIVOS",
    "VAR_REGLAS_SIEMPRE",
    "aurora_configurada",
    "demo_activa",
    "flujo_conversacion_valido",
    "franja_hora_fin",
    "inicio_noche",
    "fin_llamada_activa",
    "lista_blanca_desde_entorno",
    "llamadas_activas",
    "protocolos_activos",
    "reglas_desde_entorno",
]

logger = logging.getLogger(__name__)

VAR_LLAMADAS_ACTIVAS = "LLAMADAS_ACTIVAS"
VAR_PROTOCOLOS_ACTIVOS = "PROTOCOLOS_ACTIVOS"
VAR_FLUJO_CONVERSACION = "CONNECT_FLUJO_CONVERSACION_ID"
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
VAR_FRANJA_HORA_FIN = "FRANJA_HORA_FIN"
VAR_INICIO_NOCHE = "INICIO_NOCHE"
# Igual que `AllowedPattern` de `FranjaHoraFin` e `InicioNoche` en la plantilla.
_PATRON_HORA = re.compile(r"([01][0-9]|2[0-3]):[0-5][0-9]", re.ASCII)
_FRANJA_FIN_MINIMA, _FRANJA_FIN_MAXIMA = time(18, 0), time(23, 30)
_INICIO_NOCHE_MINIMO, _INICIO_NOCHE_MAXIMO = time(20, 0), time(23, 59)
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


def _hora_opcional(texto: str) -> time | None:
    """Convierte `HH:MM` estricto en hora; `None` si no tiene esa forma."""
    if _PATRON_HORA.fullmatch(texto) is None:
        return None
    return time(int(texto[:2]), int(texto[3:]))


def franja_hora_fin(entorno: Mapping[str, str]) -> time:
    """Fin de la franja del check-in (`FRANJA_HORA_FIN`, `HH:MM`, 18:00 a 23:30).

    Opcional: ausente o vacía, 20:45. Si el valor no es válido o queda fuera de
    rango, se usa 20:45 y se anota un aviso sin el valor.
    """
    texto = entorno.get(VAR_FRANJA_HORA_FIN, "").strip()
    if not texto:
        return HORA_MAXIMA_CALL_TIME
    hora = _hora_opcional(texto)
    if hora is None or not _FRANJA_FIN_MINIMA <= hora <= _FRANJA_FIN_MAXIMA:
        logger.warning("franja_hora_fin_invalida")
        return HORA_MAXIMA_CALL_TIME
    return hora


def inicio_noche(entorno: Mapping[str, str]) -> time:
    """Inicio de la noche de P3 (`INICIO_NOCHE`, `HH:MM`, 20:00 a 23:59).

    Opcional: ausente o vacía, 21:00. Nunca puede ser anterior a la franja
    efectiva del check-in (`franja_hora_fin`). Si el valor no es válido, se usa
    21:00 y se anota un aviso sin el valor.
    """
    texto = entorno.get(VAR_INICIO_NOCHE, "").strip()
    if not texto:
        return HORA_INICIO_NOCHE
    hora = _hora_opcional(texto)
    valida = (
        hora is not None
        and _INICIO_NOCHE_MINIMO <= hora <= _INICIO_NOCHE_MAXIMO
        and hora >= franja_hora_fin(entorno)
    )
    if not valida:
        logger.warning("inicio_noche_invalido")
        return HORA_INICIO_NOCHE
    return hora
