"""Textos de la llamada de aviso, con los guardarraíles de la decisión 9.

La llamada tiene dos partes (decisión 37): un saludo que solo nombra al
familiar y le pide confirmar su identidad, y el detalle con el motivo, que el
flujo de Connect solo reproduce si pulsa 1.
"""

from collections.abc import Mapping
from types import MappingProxyType

__all__ = [
    "FRASES_ALARMA_RELOJ",
    "FRASES_POR_REGLA",
    "FRASE_ALARMA_RELOJ",
    "FRASE_GENERICA",
    "REGLA_ALARMA_RELOJ",
    "VERSION_GUION",
    "texto_detalle",
    "texto_saludo",
]

# Se guarda en `callbot_call.script_version`: cambiarla al cambiar los textos.
VERSION_GUION = "aviso-v4"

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
