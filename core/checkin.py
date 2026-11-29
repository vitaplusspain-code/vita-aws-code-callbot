"""Conversación diaria con la persona mayor: función pura turno a turno.

Lex solo oye y habla; aquí se decide qué decir y qué guardar. El estado viaja
entre turnos en los `sessionAttributes` de Lex (`dict[str, str]`).
"""

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import date

from pydantic import TypeAdapter, ValidationError

from core.actividad import elegir_actividad
from core.checkin_acuses import ACUSE_CONTADO, ACUSE_SOLEDAD
from core.checkin_guion import (
    GUION,
    TEXTOS,
    VERSION_GUION_CHECKIN,
    Paso,
    Pregunta,
    TipoRespuesta,
    Trato,
)
from core.comida import comio_poco, limpiar_comida, plato_claro
from core.errores import EstadoInvalido, NombreInvalido, TratoInvalido
from core.incidente import detalle_incidente, quitar_negaciones, senal_de_ayuda
from core.interprete import LONGITUD_MAXIMA_TEXTO, Interprete
from core.motivo import detalle_motivo
from core.normalizar import limpiar_texto
from core.riesgo import (
    LONGITUD_MAXIMA_VERBATIM,
    SenalRiesgo,
    TipoRiesgo,
    detectar_riesgo,
)
from core.soledad import expresa_soledad
from core.tipos import NombrePersona

__all__ = [
    "EstadoCheckin",
    "Observacion",
    "Turno",
    "avanzar",
    "hay_estado",
    "iniciar",
    "trato_o_usted",
    "turno_de_riesgo_sin_estado",
]

_NOMBRE = TypeAdapter(NombrePersona)
_CLAVE_VERSION = "checkin_version"
_CLAVE_PASO = "checkin_paso"
_CLAVE_INTENTOS = "checkin_intentos"
_CLAVE_SIN_PASEO = "checkin_sin_paseo"
_CLAVE_SEGUIMIENTOS = "checkin_seguimientos"
_MAX_FALLOS = 1  # fallos de una pregunta antes de pasar a la siguiente
_INTENTOS_VALIDOS = {str(n): n for n in range(_MAX_FALLOS + 1)}
_SIN_PASEO_VALIDOS = {"0": False, "1": True}
# Tope de repreguntas de seguimiento por llamada (decisión 51): la conversación
# debe caber en un minuto aproximadamente.
_MAX_SEGUIMIENTOS = 2
_SEGUIMIENTOS_VALIDOS = {
    str(n): n for n in range(sum(p.seguimiento for p in GUION) + 1)
}
_LONGITUD_MAXIMA_ENTRADA = 5000  # solo para interpretar y guardar, no para el riesgo
_PREFIJO_CLAVES = "checkin_"

_VALORES_ENUM: dict[TipoRespuesta, frozenset[str]] = {
    TipoRespuesta.ANIMO: frozenset({"bien", "regular", "mal"}),
    TipoRespuesta.SUENO: frozenset({"bien", "regular", "mal"}),
    TipoRespuesta.SI_NO: frozenset({"si", "no"}),
    TipoRespuesta.INCIDENTE: frozenset({"si", "no"}),
}
_PREGUNTAS = {p.paso: p for p in GUION}
_PASOS_VALIDOS = frozenset({p.value for p in _PREGUNTAS} | {Paso.FIN.value})
# Respuestas que quitan las ganas o las fuerzas de una actividad de esfuerzo.
_PASOS_DE_MALESTAR = {Paso.ANIMO_HOY: "mal", Paso.SUENO: "mal", Paso.INCIDENTE: "si"}
_PASOS_DE_SEGUIMIENTO = frozenset(p.paso for p in GUION if p.seguimiento)
_PASOS_DE_INCIDENTE = frozenset({Paso.INCIDENTE, Paso.QUE_INCIDENTE})
_INDICADOR_SOLEDAD = "soledad"
_INDICADOR_CANTIDAD = "comida_cantidad"


@dataclass(frozen=True)
class EstadoCheckin:
    """Dónde va la conversación: pregunta pendiente e intentos fallidos.

    No guarda respuestas: cada observación sale en el turno en que se da. La
    única memoria es `sin_paseo`: si la persona ha dicho que está mal, ha
    dormido mal o ha tenido un incidente, al despedirse no se le propone una
    actividad de esfuerzo.
    """

    paso: Paso
    intentos: int = 0
    sin_paseo: bool = False
    seguimientos: int = 0

    @property
    def terminado(self) -> bool:
        """Indica si la conversación ya acabó."""
        return self.paso is Paso.FIN

    def a_atributos(self) -> dict[str, str]:
        """Serializa a `sessionAttributes` de Lex.

        El handler debe FUSIONAR este diccionario con el resto de los
        `sessionAttributes`, no reemplazarlos. Esos atributos no son de
        confianza: el paso puede manipularse desde fuera. El impacto es de
        integridad de datos (preguntas saltadas o repetidas), no clínico,
        porque el detector de riesgo corre en todos los turnos.
        """
        atributos = {
            _CLAVE_VERSION: VERSION_GUION_CHECKIN,
            _CLAVE_PASO: self.paso.value,
            _CLAVE_INTENTOS: str(self.intentos),
        }
        if self.sin_paseo:
            atributos[_CLAVE_SIN_PASEO] = "1"
        if self.seguimientos:
            atributos[_CLAVE_SEGUIMIENTOS] = str(self.seguimientos)
        return atributos

    @classmethod
    def desde_atributos(cls, atributos: Mapping[str, str]) -> "EstadoCheckin":
        """Reconstruye validando; `EstadoInvalido` (sin reflejar nada) si falla."""
        if not isinstance(atributos, Mapping):
            raise EstadoInvalido("Estado de la conversación no válido.")
        version = atributos.get(_CLAVE_VERSION)
        paso = atributos.get(_CLAVE_PASO)
        intentos = atributos.get(_CLAVE_INTENTOS)
        sin_paseo = atributos.get(_CLAVE_SIN_PASEO, "0")
        seguimientos = atributos.get(_CLAVE_SEGUIMIENTOS, "0")
        if (
            version != VERSION_GUION_CHECKIN
            or not isinstance(paso, str)
            or paso not in _PASOS_VALIDOS
            or not isinstance(intentos, str)
            or intentos not in _INTENTOS_VALIDOS
            or not isinstance(sin_paseo, str)
            or sin_paseo not in _SIN_PASEO_VALIDOS
            or not isinstance(seguimientos, str)
            or seguimientos not in _SEGUIMIENTOS_VALIDOS
        ):
            raise EstadoInvalido("Estado de la conversación no válido.")
        return cls(
            Paso(paso),
            _INTENTOS_VALIDOS[intentos],
            _SIN_PASEO_VALIDOS[sin_paseo],
            _SEGUIMIENTOS_VALIDOS[seguimientos],
        )


def hay_estado(atributos: Mapping[str, str]) -> bool:
    """Indica si los atributos traen alguna clave `checkin_*`.

    Si no trae ninguna, es una sesión nueva. Si trae alguna pero falta el paso,
    `desde_atributos` lo rechaza como `EstadoInvalido`.
    """
    return any(clave.startswith(_PREFIJO_CLAVES) for clave in atributos)


@dataclass(frozen=True)
class Observacion:
    """Dato a guardar; lleva lo que dijo la persona, que es dato de salud."""

    indicator_code: str
    value_code: str | None = field(repr=False)
    value_text: str | None = field(repr=False)
    verbatim: str = field(repr=False)


@dataclass(frozen=True)
class Turno:
    """Resultado de un turno: qué decir, nuevo estado y qué guardar.

    `senal_riesgo` con el turno sin terminar es una señal sin urgencia
    (`needs_help`): se registra y la conversación sigue.
    """

    estado: EstadoCheckin
    texto_a_decir: str = field(repr=False)
    observaciones: tuple[Observacion, ...] = ()
    senal_riesgo: SenalRiesgo | None = None

    @property
    def terminado(self) -> bool:
        """Indica si la conversación acabó con este turno."""
        return self.estado.terminado


def _nombre_valido(nombre: str) -> str:
    try:
        return _NOMBRE.validate_python(nombre)
    except ValidationError:
        raise NombreInvalido("El nombre no es válido.") from None


def _trato_valido(trato: Trato | str) -> Trato:
    try:
        return Trato(trato)
    except ValueError:
        raise TratoInvalido("El trato no es válido.") from None


def trato_o_usted(trato: Trato | str) -> Trato:
    """Trato válido o, si no lo es, usted."""
    try:
        return _trato_valido(trato)
    except TratoInvalido:
        return Trato.USTED


def _nombre_o_nada(nombre: str) -> str | None:
    try:
        return _nombre_valido(nombre)
    except NombreInvalido:
        return None


def _como_texto(texto: object) -> str:
    """Texto recibido completo: lo que no es `str` cuenta como vacío.

    El detector de riesgo recibe el texto entero: una urgencia dicha al final
    de una transcripción larga no debe perderse.
    """
    return texto if isinstance(texto, str) else ""


def iniciar(nombre: str, trato: Trato) -> Turno:
    """Primer turno: saludo y primera pregunta."""
    trato = _trato_valido(trato)
    saludo = TEXTOS[trato].saludo.format(nombre=_nombre_valido(nombre))
    return Turno(
        estado=EstadoCheckin(GUION[0].paso),
        texto_a_decir=f"{saludo} {GUION[0].texto(trato)}",
    )


def _siguiente(actual: Pregunta, valor: str | None, seguimientos: int = 0) -> Paso:
    """Siguiente pregunta que aplica tras responder (o saltarse) la actual.

    Las repreguntas de seguimiento se saltan al llegar al tope por llamada.
    """
    pendientes = GUION[GUION.index(actual) + 1 :]
    for pregunta in pendientes:
        if pregunta.seguimiento and seguimientos >= _MAX_SEGUIMIENTOS:
            continue
        if pregunta.aplica_tras(actual.paso.value, valor):
            return pregunta.paso
    return Paso.FIN


def _valor_valido(pregunta: Pregunta, valor: str | None) -> str | None:
    """Descarta lo que el intérprete devuelva fuera de lo que admite el guion."""
    if valor is None:
        return None
    if pregunta.tipo is TipoRespuesta.TEXTO_LIBRE:
        return limpiar_texto(valor)[:LONGITUD_MAXIMA_TEXTO].rstrip() or None
    return valor if valor in _VALORES_ENUM[pregunta.tipo] else None


def _observacion(pregunta: Pregunta, valor: str, texto: str) -> Observacion:
    es_texto = pregunta.tipo is TipoRespuesta.TEXTO_LIBRE
    return Observacion(
        indicator_code=pregunta.paso.value,
        value_code=None if es_texto else valor,
        value_text=valor if es_texto else None,
        verbatim=limpiar_texto(texto)[:LONGITUD_MAXIMA_VERBATIM],
    )


def _observacion_limpia(pregunta: Pregunta, valor: str, texto: str) -> Observacion:
    """Observación de `que_ha_comido` sin relleno; si no queda nada, el original."""
    return _observacion(pregunta, limpiar_comida(valor) or valor, texto)


def _con_texto_original(senal: SenalRiesgo | None, texto: str) -> SenalRiesgo | None:
    """La frase de la señal sale del texto original, no del que quedó sin negaciones.

    Si el texto es más largo que el máximo se deja la frase recortada del detector.
    """
    if senal is None:
        return None
    limpio = limpiar_texto(texto)
    if len(limpio) > LONGITUD_MAXIMA_VERBATIM:
        return senal
    return replace(senal, verbatim=limpio)


def _turno_riesgo(senal: SenalRiesgo, nombre: str | None, trato: Trato) -> Turno:
    textos = TEXTOS[trato]
    es_autolesion = senal.kind is TipoRiesgo.SELF_HARM
    plantilla = textos.autolesion if es_autolesion else textos.urgencia
    if nombre is None:
        texto = plantilla.replace(", {nombre}", "")
    else:
        texto = plantilla.format(nombre=nombre)
    return Turno(
        estado=EstadoCheckin(Paso.FIN), texto_a_decir=texto, senal_riesgo=senal
    )


def turno_de_riesgo_sin_estado(texto: str, trato: Trato) -> Turno | None:
    """Turno de riesgo (sin nombre) si el texto lo tiene; `None` si no.

    Para el handler de Lex cuando `desde_atributos` lanza `EstadoInvalido`:
    el riesgo se atiende igual.
    """
    senal = detectar_riesgo(_como_texto(texto))
    if senal is None:
        return None
    return _turno_riesgo(senal, None, trato_o_usted(trato))


def _decir(paso: Paso, trato: Trato, nombre: str, prefijo: str = "") -> str:
    if paso is Paso.FIN:
        return f"{prefijo}{TEXTOS[trato].despedida.format(nombre=nombre)}"
    return f"{prefijo}{_PREGUNTAS[paso].texto(trato)}"


def _interpretar(
    interprete: Interprete, pregunta: Pregunta, texto: str, trato: Trato
) -> str | None:
    """Valor válido del intérprete; si lanza o no entiende, `None`."""
    if not texto:
        return None
    try:
        return _valor_valido(pregunta, interprete.interpretar(pregunta, texto, trato))
    except Exception:  # un intérprete roto cuenta como no entendido
        return None


@dataclass(frozen=True)
class _Respuesta:
    """Lo que se saca de una respuesta: valor, observaciones, siguiente y señal."""

    valor: str | None
    observaciones: tuple[Observacion, ...]
    siguiente: Paso
    senal: SenalRiesgo | None = None
    seguimientos: int = 0
    seguimiento: Pregunta | None = None  # rama de seguimiento que se activó


def _detalle_ya_dado(
    pregunta: Pregunta, valor: str, texto: str, siguiente: Paso
) -> str | None:
    """Detalle que la persona ya dio junto al sí, para no repetir la pregunta.

    «Sí, he comido fabada» responde a `que_ha_comido`; «sí, me he golpeado el
    brazo» responde a `incidente_detalle`; «regular, me duele la rodilla»
    responde a `animo_motivo`. Ante la duda, `None` y se pregunta.
    """
    if siguiente in _PASOS_DE_SEGUIMIENTO:
        return detalle_motivo(texto)
    if valor != "si":
        return None
    if pregunta.paso is Paso.COMIDA:
        return plato_claro(texto)
    if pregunta.paso is Paso.INCIDENTE:
        return detalle_incidente(texto)
    return None


def _observacion_de(pregunta: Pregunta, valor: str, texto: str) -> Observacion:
    if pregunta.paso is Paso.QUE_COMIDO:
        return _observacion_limpia(pregunta, valor, texto)
    return _observacion(pregunta, valor, texto)


def _responder(
    pregunta: Pregunta, valor: str | None, texto: str, seguimientos: int
) -> _Respuesta:
    """Observaciones, señal sin urgencia y siguiente paso de una respuesta."""
    senal = None
    if pregunta.paso in _PASOS_DE_INCIDENTE:  # también con `incidente=no`
        senal = senal_de_ayuda(texto)
    if valor is None:
        siguiente = _siguiente(pregunta, None, seguimientos)
        return _Respuesta(None, (), siguiente, senal, seguimientos)
    observaciones = (_observacion_de(pregunta, valor, texto),)
    siguiente = _siguiente(pregunta, valor, seguimientos)
    rama = _PREGUNTAS[siguiente] if siguiente in _PASOS_DE_SEGUIMIENTO else None
    seguimientos += rama is not None
    detalle = _detalle_ya_dado(pregunta, valor, texto, siguiente)
    if detalle is not None:  # ya lo dijo: no se repite la pregunta
        pregunta_detalle = _PREGUNTAS[siguiente]
        observaciones += (_observacion(pregunta_detalle, detalle, texto),)
        siguiente = _siguiente(pregunta_detalle, detalle, seguimientos)
    return _Respuesta(valor, observaciones, siguiente, senal, seguimientos, rama)


def _observaciones_extra(
    pregunta: Pregunta, valor: str | None, texto: str
) -> tuple[Observacion, ...]:
    """Soledad (en cualquier respuesta) y cantidad de comida (si ha comido).

    La soledad se guarda con la frase literal (decisión 52, RGPD flexible en el
    MVP). TODO(producción): minimización y retención según el consentimiento.
    """
    verbatim = texto[:LONGITUD_MAXIMA_VERBATIM]
    extra: list[Observacion] = []
    es_comida = pregunta.paso in (Paso.COMIDA, Paso.QUE_COMIDO)
    if es_comida and valor != "no" and comio_poco(texto):
        extra.append(Observacion(_INDICADOR_CANTIDAD, "poco", None, verbatim))
    if expresa_soledad(texto):
        extra.append(Observacion(_INDICADOR_SOLEDAD, "si", None, verbatim))
    return tuple(extra)


def _valor_con_matiz(pregunta: Pregunta, valor: str | None, texto: str) -> str | None:
    """«Casi nada» a «¿Ha comido hoy?» es que ha comido, poco: cuenta como sí."""
    if pregunta.paso is Paso.COMIDA and valor is None and comio_poco(texto):
        return "si"
    return valor


def _acuse(trato: Trato, pregunta: Pregunta, texto: str, respuesta: _Respuesta) -> str:
    """Frase breve que muestra que se ha escuchado lo que ha contado."""
    if expresa_soledad(texto):
        return f"{ACUSE_SOLEDAD[trato]} "
    contado = respuesta.senal is not None or pregunta.paso is Paso.QUE_INCIDENTE
    if contado:
        return f"{ACUSE_CONTADO[trato]} "
    if respuesta.seguimiento is not None:
        return f"{respuesta.seguimiento.acuse(trato)} "
    return ""


def _cierre_actividad(
    estado: EstadoCheckin, nombre: str, trato: Trato, fecha: date | None
) -> str:
    """Frase de actividad antes de la despedida; vacía si no hay fecha."""
    if fecha is None:
        return ""
    actividad = elegir_actividad(nombre, fecha, evitar_esfuerzo=estado.sin_paseo)
    return f"{actividad.texto(trato)} "


def avanzar(
    estado: EstadoCheckin,
    texto: str,
    interprete: Interprete,
    nombre: str,
    trato: Trato,
    fecha: date | None = None,
) -> Turno:
    """Procesa lo que dijo la persona y devuelve el siguiente turno.

    El detector de riesgo corre lo primero y siempre, también con la
    conversación terminada o con un nombre inválido. `fecha` (la del día de la
    llamada) permite proponer una actividad al despedirse; sin ella no se
    propone ninguna.
    """
    completo = _como_texto(texto)
    # Solo en `incidente` se quitan las negaciones exactas antes del detector.
    para_riesgo = (
        quitar_negaciones(completo) if estado.paso is Paso.INCIDENTE else completo
    )
    senal = _con_texto_original(detectar_riesgo(para_riesgo), completo)
    if senal is not None:
        return _turno_riesgo(senal, _nombre_o_nada(nombre), trato_o_usted(trato))
    nombre = _nombre_valido(nombre)
    trato = _trato_valido(trato)
    if estado.terminado:
        return Turno(estado=estado, texto_a_decir="")

    pregunta = _PREGUNTAS[estado.paso]
    limpio = limpiar_texto(completo[:_LONGITUD_MAXIMA_ENTRADA])
    valor = _valor_con_matiz(
        pregunta, _interpretar(interprete, pregunta, limpio, trato), limpio
    )
    soledad = expresa_soledad(limpio)
    if valor is None and estado.intentos < _MAX_FALLOS and not soledad:
        aviso = f"{TEXTOS[trato].no_entendido} "
        return Turno(
            estado=replace(estado, intentos=estado.intentos + 1),
            texto_a_decir=_decir(estado.paso, trato, nombre, aviso),
        )
    respuesta = _responder(pregunta, valor, limpio, estado.seguimientos)
    sin_paseo = estado.sin_paseo or _malestar(pregunta, valor)
    nuevo = EstadoCheckin(respuesta.siguiente, 0, sin_paseo, respuesta.seguimientos)
    prefijo = _acuse(trato, pregunta, limpio, respuesta)
    if respuesta.siguiente is Paso.FIN:
        prefijo += _cierre_actividad(nuevo, nombre, trato, fecha)
    return Turno(
        estado=nuevo,
        texto_a_decir=_decir(respuesta.siguiente, trato, nombre, prefijo),
        observaciones=respuesta.observaciones
        + _observaciones_extra(pregunta, valor, limpio),
        senal_riesgo=respuesta.senal,
    )


def _malestar(pregunta: Pregunta, valor: str | None) -> bool:
    """Indica si la respuesta es de las que desaconsejan una actividad de esfuerzo."""
    return _PASOS_DE_MALESTAR.get(pregunta.paso) == valor
