"""Motor de protocolos: función pura, turno a turno, sobre un árbol de datos.

Como el check-in (`core/checkin.py`), no habla con nadie: recibe lo que dijo la
persona y devuelve un `TurnoProtocolo` (un `Turno` con la `Salida` si el
protocolo acabó). El estado viaja en los `sessionAttributes` de Lex con el
prefijo `protocolo_*`, sin pisar los `checkin_*`.

Escalado (bloque E). El motor solo devuelve la `Salida`, que lleva su
`Escalado`, `validacion_humana`, `emergencias_si_procede` y la clave del texto
del familiar. Quien guarda el turno (adaptador de Aurora) y el servicio de
conversación leerán `turno.salida` y, si `escalado` no es `NONE`, llamarán al
puerto `Escalador.escalar(escalada)` que define la rama
`feature/llamada-no-contestada` en `core/fin_llamada.py` (no se duplica aquí).
Ese puerto debe ser idempotente: la reclamación atómica (`escalated_at IS NULL`)
la implementará el bloque E, todavía no existe. Cuando exista, valdrán a la vez
el disparo desde el turno final y el del evento DISCONNECTED.

Guardarraíles: el detector de riesgo corre siempre y primero. Cada nodo declara
qué riesgos «absorbe» (la respuesta esperada a su pregunta); los demás, y
siempre «socorro» y «auxilio», van a la salida de riesgo. Un estado roto o una
excepción van a la salida de error: una caída nunca acaba en silencio.
"""

import logging
import re
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from functools import lru_cache

from pydantic import TypeAdapter, ValidationError

from core.checkin import Observacion, Turno, trato_o_usted
from core.checkin_guion import TEXTOS, Trato
from core.errores import EstadoInvalido
from core.interprete import InterpreteDeTipo, interpretar_frases
from core.normalizar import limpiar_texto, normalizar
from core.protocolos.modelo import Nodo, Protocolo, Salida
from core.riesgo import (
    LONGITUD_MAXIMA_VERBATIM,
    SenalRiesgo,
    TipoRiesgo,
    detectar_riesgos,
)
from core.tipos import NombrePersona

__all__ = [
    "FIN",
    "MAX_FALLOS",
    "EstadoProtocolo",
    "TurnoProtocolo",
    "avanzar",
    "hay_estado",
    "iniciar",
]

logger = logging.getLogger(__name__)

FIN = "fin"
MAX_FALLOS = 1  # veces que se repite una pregunta antes de pasar a `si_no_entiende`
_PREFIJO_CLAVES = "protocolo_"
_CLAVE_VERSION = "protocolo_version"
_CLAVE_NODO = "protocolo_nodo"
_CLAVE_INTENTOS = "protocolo_intentos"
_INTENTOS_VALIDOS = {str(n): n for n in range(MAX_FALLOS + 1)}
_LONGITUD_MAXIMA_ENTRADA = 5000
# Palabras de ayuda que no cuentan como urgencia al decidir si se absorbe un riesgo.
_PALABRAS_AYUDA = ("que me ayuden", "necesito a alguien", "ayuda")
_NOMBRE = TypeAdapter(NombrePersona)
_AVISO_FAMILIA_AUTOLESION = {
    Trato.TU: "Voy a avisar a tu familia. Hasta luego.",
    Trato.USTED: "Voy a avisar a su familia. Hasta luego.",
}


@dataclass(frozen=True)
class EstadoProtocolo:
    """Dónde va la conversación: versión del protocolo, pregunta e intentos."""

    version: str
    nodo: str
    intentos: int = 0

    @property
    def terminado(self) -> bool:
        """Indica si el protocolo ya acabó."""
        return self.nodo == FIN

    def a_atributos(self) -> dict[str, str]:
        """Serializa a `sessionAttributes` de Lex (el handler los FUSIONA)."""
        return {
            _CLAVE_VERSION: self.version,
            _CLAVE_NODO: self.nodo,
            _CLAVE_INTENTOS: str(self.intentos),
        }

    @classmethod
    def desde_atributos(
        cls, atributos: Mapping[str, str], protocolo: Protocolo
    ) -> "EstadoProtocolo":
        """Reconstruye validando contra `protocolo`; `EstadoInvalido` si falla.

        Los atributos no son de confianza: el nodo puede ser de otro protocolo.
        """
        if not isinstance(atributos, Mapping):
            raise EstadoInvalido("Estado de la conversación no válido.")
        nodo = atributos.get(_CLAVE_NODO)
        intentos = atributos.get(_CLAVE_INTENTOS)
        if (
            atributos.get(_CLAVE_VERSION) != protocolo.version
            or not isinstance(nodo, str)
            or not isinstance(intentos, str)
            or intentos not in _INTENTOS_VALIDOS
        ):
            raise EstadoInvalido("Estado de la conversación no válido.")
        estado = cls(protocolo.version, nodo, _INTENTOS_VALIDOS[intentos])
        if not _estado_valido(protocolo, estado):
            raise EstadoInvalido("Estado de la conversación no válido.")
        return estado


def hay_estado(atributos: Mapping[str, str]) -> bool:
    """Indica si los atributos traen alguna clave `protocolo_*`."""
    return any(clave.startswith(_PREFIJO_CLAVES) for clave in atributos)


@dataclass(frozen=True)
class TurnoProtocolo(Turno):
    """Un `Turno` con la salida del protocolo cuando este acaba.

    `senal_riesgo` va rellena también cuando el riesgo se absorbió (la
    conversación sigue): en ese caso `riesgo_absorbido` es `True`.
    """

    estado: EstadoProtocolo  # type: ignore[assignment]
    salida: Salida | None = None
    riesgo_absorbido: bool = field(default=False)


def _estado_valido(protocolo: Protocolo, estado: EstadoProtocolo) -> bool:
    return (
        estado.version == protocolo.version
        and isinstance(estado.intentos, int)
        and 0 <= estado.intentos <= MAX_FALLOS
        and (estado.terminado or protocolo.tiene_nodo(estado.nodo))
    )


def _como_texto(texto: object) -> str:
    return texto if isinstance(texto, str) else ""


def _nombre_o_nada(nombre: str) -> str | None:
    try:
        return _NOMBRE.validate_python(nombre)
    except ValidationError:
        return None


def _formatear(plantilla: str, nombre: str | None) -> str:
    if nombre is None:
        return plantilla.replace(", {nombre}", "")
    return plantilla.replace("{nombre}", nombre)


@lru_cache(maxsize=64)
def _patron_propias(frases: tuple[str, ...]) -> re.Pattern[str]:
    ordenadas = sorted({normalizar(f) for f in frases if normalizar(f)}, key=len)
    cuerpo = "|".join(re.escape(f) for f in reversed(ordenadas))
    return re.compile(rf"\b(?:{cuerpo})\b")


def _sin_frases_del_nodo(texto: str, nodo: Nodo) -> str:
    """Texto sin las frases propias del nodo ni las palabras de ayuda."""
    frases = (*nodo.frases_si, *nodo.frases_no, *_PALABRAS_AYUDA)
    return _patron_propias(frases).sub(" ", normalizar(texto))


def _clasificar(
    texto: str, nodo: Nodo | None
) -> tuple[SenalRiesgo | None, SenalRiesgo | None]:
    """Devuelve (riesgo que hay que atender, riesgo absorbido) del texto.

    Se miran todas las señales, no solo la principal. Un riesgo solo se absorbe
    si, quitadas las frases del nodo y las palabras de ayuda, no queda ninguna
    señal: «no necesito ayuda, estoy sangrando» no se absorbe. Así «socorro» y
    «auxilio» (que el detector da como `OTHER`) nunca se absorben.
    """
    absorbidos = nodo.riesgos_absorbidos if nodo else frozenset()
    senales = detectar_riesgos(texto)
    grave = next((s for s in senales if s.kind not in absorbidos), None)
    if grave is None and senales and nodo is not None:
        restantes = detectar_riesgos(_sin_frases_del_nodo(texto, nodo))
        if restantes:
            tipo = restantes[0].kind
            grave = next((s for s in senales if s.kind is tipo), restantes[0])
    absorbida = next((s for s in senales if s.kind in absorbidos), None)
    return grave, absorbida


def _turno_salida(
    protocolo: Protocolo,
    codigo: str,
    nombre: str | None,
    trato: Trato,
    *,
    prefijo: str = "",
    observaciones: tuple[Observacion, ...] = (),
    senal: SenalRiesgo | None = None,
    absorbido: bool = False,
) -> TurnoProtocolo:
    salida = protocolo.salida(codigo)
    cierre = _formatear(salida.cierre(trato), nombre)
    return TurnoProtocolo(
        estado=EstadoProtocolo(protocolo.version, FIN),
        texto_a_decir=f"{prefijo}{cierre}",
        observaciones=observaciones,
        senal_riesgo=senal,
        salida=salida,
        riesgo_absorbido=absorbido,
    )


def _turno_riesgo(
    protocolo: Protocolo, senal: SenalRiesgo, nombre: str | None, trato: Trato
) -> TurnoProtocolo:
    turno = _turno_salida(
        protocolo, protocolo.salida_riesgo, nombre, trato, senal=senal
    )
    if senal.kind is not TipoRiesgo.SELF_HARM:
        return turno
    autolesion = _formatear(TEXTOS[trato].autolesion, nombre)
    texto = f"{autolesion} {_AVISO_FAMILIA_AUTOLESION[trato]}"
    return replace(turno, texto_a_decir=texto)


def _turno_pregunta(
    protocolo: Protocolo,
    nodo: Nodo,
    trato: Trato,
    *,
    prefijo: str = "",
    intentos: int = 0,
    observaciones: tuple[Observacion, ...] = (),
    senal: SenalRiesgo | None = None,
) -> TurnoProtocolo:
    return TurnoProtocolo(
        estado=EstadoProtocolo(protocolo.version, nodo.id, intentos),
        texto_a_decir=f"{prefijo}{nodo.texto(trato)}",
        observaciones=observaciones,
        senal_riesgo=senal,
        riesgo_absorbido=senal is not None,
    )


def _ir_a(
    protocolo: Protocolo,
    destino: str,
    nombre: str | None,
    trato: Trato,
    *,
    prefijo: str = "",
    observaciones: tuple[Observacion, ...] = (),
    senal: SenalRiesgo | None = None,
) -> TurnoProtocolo:
    """Turno que lleva a un nodo (pregunta) o a una salida (cierre)."""
    if protocolo.tiene_salida(destino):
        return _turno_salida(
            protocolo,
            destino,
            nombre,
            trato,
            prefijo=prefijo,
            observaciones=observaciones,
            senal=senal,
            absorbido=senal is not None,
        )
    return _turno_pregunta(
        protocolo,
        protocolo.nodo(destino),
        trato,
        prefijo=prefijo,
        observaciones=observaciones,
        senal=senal,
    )


def _observacion(nodo: Nodo, valor: str, texto: str) -> Observacion:
    return Observacion(
        indicator_code=nodo.indicador,
        value_code=valor,
        value_text=None,
        verbatim=texto[:LONGITUD_MAXIMA_VERBATIM],
    )


def iniciar(
    protocolo: Protocolo, nombre: str, trato: Trato, texto: str = ""
) -> TurnoProtocolo:
    """Primer turno, con lo que la persona contestó al «¿Me oyes bien?».

    Presenta el caso y hace la primera pregunta. Si la persona ya la contestó
    con una frase propia del nodo («sí, me he caído»), se da por respondida y
    se sigue; un «sí» suelto no cuenta. No lanza por nombre o trato inválidos.
    """
    trato = trato_o_usted(trato)
    nombre_ok = _nombre_o_nada(nombre)
    nodo = protocolo.nodo(protocolo.inicial)
    completo = _como_texto(texto)
    grave, absorbida = _clasificar(completo, nodo)
    if grave is not None:
        return _turno_riesgo(protocolo, grave, nombre_ok, trato)
    prefijo = f"{_formatear(protocolo.intro(trato), nombre_ok)} "
    limpio = limpiar_texto(completo[:_LONGITUD_MAXIMA_ENTRADA])
    valor = interpretar_frases(limpio, nodo.frases_si, nodo.frases_no)
    if valor is None:
        return _turno_pregunta(protocolo, nodo, trato, prefijo=prefijo, senal=absorbida)
    return _ir_a(
        protocolo,
        nodo.transiciones[valor],
        nombre_ok,
        trato,
        prefijo=prefijo,
        observaciones=(_observacion(nodo, valor, limpio),),
        senal=absorbida,
    )


def _registrar_fallo(error: Exception) -> None:
    """Deja constancia del tipo de error, nunca del texto ni del nombre."""
    logger.warning("protocolo_fallido", extra={"tipo": type(error).__name__})


def _interpretar(
    interprete: InterpreteDeTipo, nodo: Nodo, texto: str, trato: Trato
) -> str | None:
    """Valor válido para el nodo; si el intérprete lanza o no entiende, `None`."""
    if not texto:
        return None
    try:
        valor = interprete.interpretar_tipo(
            nodo.tipo,
            texto,
            trato,
            frases_si=nodo.frases_si,
            frases_no=nodo.frases_no,
        )
    except Exception as error:  # un intérprete roto cuenta como no entendido
        _registrar_fallo(error)
        return None
    return valor if valor in nodo.transiciones else None


def _responder(
    protocolo: Protocolo,
    estado: EstadoProtocolo,
    nodo: Nodo,
    limpio: str,
    interprete: InterpreteDeTipo,
    nombre: str | None,
    trato: Trato,
    absorbida: SenalRiesgo | None,
) -> TurnoProtocolo:
    valor = _interpretar(interprete, nodo, limpio, trato)
    if valor is None and estado.intentos < MAX_FALLOS:
        aviso = f"{TEXTOS[trato].no_entendido} "
        return _turno_pregunta(
            protocolo,
            nodo,
            trato,
            prefijo=aviso,
            intentos=estado.intentos + 1,
        )
    if valor is None:
        return _ir_a(protocolo, nodo.si_no_entiende, nombre, trato, senal=absorbida)
    return _ir_a(
        protocolo,
        nodo.transiciones[valor],
        nombre,
        trato,
        observaciones=(_observacion(nodo, valor, limpio),),
        senal=absorbida,
    )


def avanzar(
    protocolo: Protocolo,
    estado: EstadoProtocolo,
    texto: str,
    interprete: InterpreteDeTipo,
    nombre: str,
    trato: Trato,
) -> TurnoProtocolo:
    """Procesa lo que dijo la persona y devuelve el siguiente turno.

    El detector de riesgo corre lo primero y siempre, también con el protocolo
    terminado o el estado roto. Nunca lanza: un estado manipulado o un fallo
    inesperado dan la salida de error del protocolo.
    """
    trato = trato_o_usted(trato)
    nombre_ok = _nombre_o_nada(nombre)
    try:
        return _avanzar(protocolo, estado, texto, interprete, nombre_ok, trato)
    except Exception as error:  # una caída nunca acaba en silencio
        _registrar_fallo(error)
        return _turno_salida(protocolo, protocolo.salida_error, nombre_ok, trato)


def _avanzar(
    protocolo: Protocolo,
    estado: EstadoProtocolo,
    texto: str,
    interprete: InterpreteDeTipo,
    nombre: str | None,
    trato: Trato,
) -> TurnoProtocolo:
    valido = _estado_valido(protocolo, estado)
    nodo = protocolo.nodo(estado.nodo) if valido and not estado.terminado else None
    completo = _como_texto(texto)
    grave, absorbida = _clasificar(completo, nodo)
    if grave is not None:
        return _turno_riesgo(protocolo, grave, nombre, trato)
    if not valido:
        return _turno_salida(protocolo, protocolo.salida_error, nombre, trato)
    if nodo is None:
        return TurnoProtocolo(estado=estado, texto_a_decir="")
    limpio = limpiar_texto(completo[:_LONGITUD_MAXIMA_ENTRADA])
    return _responder(
        protocolo, estado, nodo, limpio, interprete, nombre, trato, absorbida
    )
