"""Lectura de la configuración de las Lambdas desde variables de entorno."""

import logging
import re
from collections.abc import Mapping
from datetime import time

from adapters.aurora import VARIABLES_AURORA
from core.alerta import ReglasAviso
from core.errores import ErrorConfiguracion
from core.horario_alertas import HORA_FIN_NOCHE, HORA_INICIO_NOCHE
from core.lanzador import HORA_MAXIMA_CALL_TIME, HORA_MINIMA_LLAMADA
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
    "VAR_FIN_NOCHE",
    "VAR_FRANJA_HORA_FIN",
    "VAR_FRANJA_HORA_INICIO",
    "VAR_INICIO_NOCHE",
    "VAR_LISTA_BLANCA",
    "VAR_LLAMADAS_ACTIVAS",
    "VAR_NOCHE_P3_ACTIVA",
    "VAR_PROTOCOLOS_ACTIVOS",
    "VAR_PRUEBAS_ACTIVAS",
    "VAR_REGLAS_SIEMPRE",
    "aurora_configurada",
    "demo_activa",
    "flujo_checkin_nova",
    "flujo_conversacion_valido",
    "fin_llamada_activa",
    "fin_noche",
    "franja_hora_fin",
    "franja_hora_inicio",
    "inicio_noche",
    "lista_blanca_desde_entorno",
    "llamadas_activas",
    "modo_checkin",
    "noche_p3_activa",
    "protocolos_activos",
    "pruebas_activas",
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
VAR_PRUEBAS_ACTIVAS = "PRUEBAS_ACTIVAS"
VAR_CONNECT_INSTANCE_ARN = "CONNECT_INSTANCE_ARN"
VAR_FIN_LLAMADA_ACTIVA = "FIN_LLAMADA_ACTIVA"
VAR_ANTIGUEDAD_MAXIMA = "ANTIGUEDAD_MAXIMA_SEGUNDOS"
VAR_REGLAS_SIEMPRE = "REGLAS_SIEMPRE"
VAR_FRANJA_HORA_INICIO = "FRANJA_HORA_INICIO"
VAR_FRANJA_HORA_FIN = "FRANJA_HORA_FIN"
VAR_NOCHE_P3_ACTIVA = "NOCHE_P3_ACTIVA"
VAR_INICIO_NOCHE = "INICIO_NOCHE"
VAR_FIN_NOCHE = "FIN_NOCHE"
# Igual que `AllowedPattern` de los parámetros de hora de la plantilla.
_PATRON_HORA = re.compile(r"([01][0-9]|2[0-3]):[0-5][0-9]", re.ASCII)
# Franja de producción: la que se usa si la configuración de la franja es inválida.
FRANJA_SEGURA = (time(9, 0), time(20, 45))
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


def pruebas_activas(entorno: Mapping[str, str]) -> bool:
    """Indica si `POST /pruebas` está encendido: solo `true` exacto.

    Falla cerrado: cualquier otro valor, o la ausencia, es apagado.
    """
    return entorno.get(VAR_PRUEBAS_ACTIVAS, "").strip().lower() == "true"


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


def _hora_opcional(texto: str) -> time | None:
    """Convierte `HH:MM` estricto en hora; `None` si no tiene esa forma."""
    if _PATRON_HORA.fullmatch(texto) is None:
        return None
    return time(int(texto[:2]), int(texto[3:]))


def _hora_de_variable(
    entorno: Mapping[str, str], variable: str, defecto: time, aviso: str
) -> time:
    """Lee una hora `HH:MM`; ausente o vacía, `defecto`; inválida, `defecto` y aviso.

    El aviso del log nunca lleva el valor.
    """
    texto = entorno.get(variable, "").strip()
    if not texto:
        return defecto
    hora = _hora_opcional(texto)
    if hora is None:
        logger.warning(aviso)
        return defecto
    return hora


def _hora_de_franja(
    entorno: Mapping[str, str], variable: str, defecto: time, aviso: str
) -> time | None:
    """Lee una hora de la franja; ausente o vacía, `defecto`; inválida, `None`.

    Una inválida se anota como error sin el valor.
    """
    texto = entorno.get(variable, "").strip()
    if not texto:
        return defecto
    hora = _hora_opcional(texto)
    if hora is None:
        logger.error(aviso)
    return hora


def _franja(entorno: Mapping[str, str]) -> tuple[time, time]:
    """Inicio y fin de la franja del check-in.

    Falla cerrado: una hora presente pero inválida, o un inicio no menor que el
    fin, no abre las 24 h, sino que deja la franja de producción.
    """
    inicio = _hora_de_franja(
        entorno,
        VAR_FRANJA_HORA_INICIO,
        HORA_MINIMA_LLAMADA,
        "franja_hora_inicio_invalida",
    )
    fin = _hora_de_franja(
        entorno, VAR_FRANJA_HORA_FIN, HORA_MAXIMA_CALL_TIME, "franja_hora_fin_invalida"
    )
    if inicio is None or fin is None:
        return FRANJA_SEGURA
    if inicio >= fin:
        logger.error("franja_horas_incoherentes")
        return FRANJA_SEGURA
    return inicio, fin


def franja_hora_inicio(entorno: Mapping[str, str]) -> time:
    """Inicio de la franja del check-in (`FRANJA_HORA_INICIO`, `HH:MM`, 00:00-23:59).

    Opcional: ausente o vacía, 00:00 (MVP, sin límite). Debe ser menor que el fin
    de la franja; si no, o si alguna de las dos no es válida, se usa la franja de
    producción (`FRANJA_SEGURA`) y se anota un error sin el valor.
    """
    return _franja(entorno)[0]


def franja_hora_fin(entorno: Mapping[str, str]) -> time:
    """Fin de la franja del check-in (`FRANJA_HORA_FIN`, `HH:MM`, 00:00-23:59).

    Opcional: ausente o vacía, 23:59 (MVP, sin límite). Mismas reglas que
    `franja_hora_inicio`. En producción, 20:45.
    """
    return _franja(entorno)[1]


def noche_p3_activa(entorno: Mapping[str, str]) -> bool:
    """Indica si P3 respeta la noche: `NOCHE_P3_ACTIVA` en `true` (MVP: `false`).

    Ausente o vacía es `false` (P3 llama siempre). Falla cerrado: una inválida
    es `true` (respeta la noche) y se anota como error sin el valor.
    """
    texto = entorno.get(VAR_NOCHE_P3_ACTIVA, "").strip().lower()
    if texto in ("", "false"):
        return False
    if texto == "true":
        return True
    logger.error("noche_p3_activa_invalida")
    return True


def inicio_noche(entorno: Mapping[str, str]) -> time:
    """Inicio de la noche de P3 (`INICIO_NOCHE`, `HH:MM`); solo cuenta si está activa.

    Opcional: ausente o vacía, 21:00. Inválida: 21:00 y aviso sin el valor.
    """
    return _hora_de_variable(
        entorno, VAR_INICIO_NOCHE, HORA_INICIO_NOCHE, "inicio_noche_invalido"
    )


def fin_noche(entorno: Mapping[str, str]) -> time:
    """Fin de la noche de P3 (`FIN_NOCHE`, `HH:MM`); solo cuenta si está activa.

    Opcional: ausente o vacía, 09:00. Inválida: 09:00 y aviso sin el valor.
    """
    return _hora_de_variable(
        entorno, VAR_FIN_NOCHE, HORA_FIN_NOCHE, "fin_noche_invalido"
    )
