"""Textos de la llamada de aviso, con los guardarraíles de la decisión 9.

La llamada tiene dos partes (decisión 37): un saludo que solo nombra al
familiar y le pide confirmar su identidad, y el detalle con el motivo, que el
flujo de Connect solo reproduce si pulsa 1.
"""

from collections.abc import Mapping
from types import MappingProxyType

__all__ = [
    "FRASES_ALARMA_RELOJ",
    "FRASES_ESCALADO",
    "FRASES_POR_REGLA",
    "FRASE_ALARMA_RELOJ",
    "FRASE_ESCALADO_GENERICA",
    "FRASE_GENERICA",
    "REGLA_ALARMA_RELOJ",
    "VERSION_GUION",
    "texto_detalle",
    "texto_detalle_escalado",
    "texto_saludo",
]

# Se guarda en `callbot_call.script_version`: cambiarla al cambiar los textos.
VERSION_GUION = "aviso-v5"

_SALUDO = (
    "Hola, buenas. Soy VITA, la asistente de inteligencia artificial de "
    "VitaPlus, y te llamo con un aviso para {familiar}. Si eres tú, "
    "pulsa 1, por favor."
)
_CIERRE = (
    " Te recomendamos que hables con {persona} lo antes posible. "
    "Si crees que es una urgencia, llama al 112. "
    "Si quieres escuchar el mensaje otra vez, pulsa 1."
)

FRASE_GENERICA = "Hemos recibido una alerta importante de tu familiar {persona}."

# Frase por `alert.rule_id`. Se rellena cuando Jaime pase la lista de reglas
# (duda 2 de la solicitud de la BD v1); hasta entonces todas usan la genérica.
# El único marcador admitido es `{persona}`; cualquier otro se lee tal cual.
FRASES_POR_REGLA: Mapping[str, str] = MappingProxyType({})


# Alertas del reloj: la regla `watch_alarm` trae en `detail.kind` si ha sido un SOS
# (`sos`) o una caída (`fall`). Sin un tipo válido se dice «alerta del reloj».
REGLA_ALARMA_RELOJ = "watch_alarm"
FRASES_ALARMA_RELOJ: Mapping[str, str] = MappingProxyType(
    {
        "sos": (
            "Tu familiar {persona} acaba de pulsar el botón de emergencia de su reloj."
        ),
        "fall": "El reloj de tu familiar {persona} ha detectado una posible caída.",
    }
)
FRASE_ALARMA_RELOJ = "El reloj de tu familiar {persona} ha enviado una alerta."


def texto_saludo(familiar: str) -> str:
    """Saludo con el nombre del familiar; no dice nada de la persona ni del motivo."""
    return _SALUDO.replace("{familiar}", familiar)


def _frase_de(rule_id: str, frases: Mapping[str, str], tipo_alerta: str | None) -> str:
    """Frase de la regla; la de `watch_alarm` depende del tipo de alerta."""
    if rule_id in frases:
        return frases[rule_id]
    if rule_id == REGLA_ALARMA_RELOJ:
        return FRASES_ALARMA_RELOJ.get(tipo_alerta or "", FRASE_ALARMA_RELOJ)
    return FRASE_GENERICA


def texto_detalle(
    rule_id: str,
    persona: str,
    frases: Mapping[str, str] = FRASES_POR_REGLA,
    tipo_alerta: str | None = None,
) -> str:
    """Motivo del aviso (frase de la regla o la genérica) y cierre con el 112.

    `tipo_alerta` (`sos` o `fall`) solo cuenta en las alertas del reloj.

    Se sustituye con `replace` en una sola pasada: una frase mal escrita no
    lanza excepción y un nombre con llaves no se vuelve a interpretar.
    """
    frase = _frase_de(rule_id, frases, tipo_alerta)
    return (frase + _CIERRE).replace("{persona}", persona)


# Escalado de un protocolo (decisión 47: al familiar, de tú). La llamada es la
# misma de dos partes: este es el detalle, que el flujo solo reproduce si el
# familiar pulsa 1. Las claves son el `codigo_texto_familiar` del motor
# (`<protocolo>_<salida>`). Sin consejo clínico y sin dirección: de P4 solo se
# dice que la última ubicación está en la aplicación. Neutros en género.
_CIERRE_FAMILIA = _CIERRE
_CIERRE_URGENTE = (
    " Te recomendamos que contactes con {persona} ahora mismo o te acerques a "
    "donde esté. Si crees que es una urgencia, llama al 112. "
    "Si quieres escuchar el mensaje otra vez, pulsa 1."
)
_UBICACION = " Puedes ver su última ubicación en la aplicación de VitaPlus."
_LLAMADO = "Hemos llamado a {persona} porque "
_HABLADO = "Hemos hablado con {persona} en su llamada diaria y "
_CAIDA = "se ha detectado una posible caída y "
_SIN_MOVIMIENTO = "se ha detectado un periodo largo sin movimiento y "
_FUERA_ZONA = "ha salido de su zona habitual y "

FRASE_ESCALADO_GENERICA = "Hemos llamado a {persona} por una alerta importante."


def _escalado(frase: str, *, urgente: bool, ubicacion: bool = False) -> str:
    """Frase completa: motivo, ubicación si procede y cierre según la urgencia."""
    cierre = _CIERRE_URGENTE if urgente else _CIERRE_FAMILIA
    return frase + (_UBICACION if ubicacion else "") + cierre


FRASES_ESCALADO: Mapping[str, str] = MappingProxyType(
    {
        "p2_fall_help": _escalado(
            _LLAMADO + _CAIDA + "nos ha dicho que necesita ayuda.", urgente=False
        ),
        "p2_fall_cannot_get_up": _escalado(
            _LLAMADO + _CAIDA + "nos ha dicho que no puede levantarse.", urgente=True
        ),
        "p2_fall_unwell": _escalado(
            _LLAMADO + _CAIDA + "nos ha dicho que no se encuentra bien.", urgente=True
        ),
        "p2_no_response": _escalado(
            _LLAMADO + _CAIDA + "no ha contestado a nuestra llamada.", urgente=True
        ),
        "p3_needs_help": _escalado(
            _LLAMADO + _SIN_MOVIMIENTO + "nos ha dicho que necesita ayuda.",
            urgente=False,
        ),
        "p3_cannot_move": _escalado(
            _LLAMADO + _SIN_MOVIMIENTO + "nos ha dicho que no puede moverse.",
            urgente=True,
        ),
        "p3_urgent": _escalado(
            _LLAMADO + _SIN_MOVIMIENTO + "nos ha dicho que no se encuentra bien.",
            urgente=True,
        ),
        "p3_no_response": _escalado(
            _LLAMADO + _SIN_MOVIMIENTO + "no ha contestado a nuestra llamada.",
            urgente=True,
        ),
        "p4_unexpected_controlled": _escalado(
            _LLAMADO
            + _FUERA_ZONA
            + "nos ha dicho que no se encuentra del todo bien, aunque sabe "
            "dónde está y no ha pedido ayuda.",
            urgente=False,
            ubicacion=True,
        ),
        "p4_disoriented": _escalado(
            _LLAMADO + _FUERA_ZONA + "nos ha dicho que no sabe dónde está.",
            urgente=True,
            ubicacion=True,
        ),
        "p4_asks_help": _escalado(
            _LLAMADO + _FUERA_ZONA + "nos ha pedido ayuda para volver.",
            urgente=True,
            ubicacion=True,
        ),
        "p4_risk": _escalado(
            _LLAMADO + _FUERA_ZONA + "durante la llamada ha dicho algo que nos "
            "preocupa.",
            urgente=True,
            ubicacion=True,
        ),
        "p4_no_response": _escalado(
            _LLAMADO + _FUERA_ZONA + "no ha contestado a nuestra llamada.",
            urgente=True,
            ubicacion=True,
        ),
        # Check-in de Nova (sin alerta): motivo cerrado que informa el modelo.
        "p7_riesgo": _escalado(
            _HABLADO + "durante la llamada ha dicho algo que nos preocupa.",
            urgente=True,
        ),
        "p7_ayuda": _escalado(
            _HABLADO + "nos ha dicho que necesita ayuda.", urgente=False
        ),
        "p7_caida": _escalado(
            _HABLADO + "nos ha contado que se ha caído.", urgente=True
        ),
        "p7_malestar": _escalado(
            _HABLADO + "nos ha dicho que no se encuentra bien.", urgente=False
        ),
    }
)


def texto_detalle_escalado(codigo: str | None, persona: str, *, urgente: bool) -> str:
    """Detalle del aviso de un protocolo; sin texto para el código, el genérico.

    El genérico cierra según `urgente`. Se sustituye con `replace`: un nombre
    con llaves no se vuelve a interpretar ni lanza excepción.
    """
    texto = FRASES_ESCALADO.get(codigo or "")
    if texto is None:
        texto = _escalado(FRASE_ESCALADO_GENERICA, urgente=urgente)
    return texto.replace("{persona}", persona)
