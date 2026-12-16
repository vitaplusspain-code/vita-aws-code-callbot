"""Red de seguridad: riesgo en lo que dijo la persona mayor en la llamada."""

from core.riesgo import SenalRiesgo, TipoRiesgo, detectar_riesgos
from core.transcripcion import Transcripcion

__all__ = ["senales_de_transcripcion"]


def senales_de_transcripcion(transcripcion: Transcripcion) -> tuple[SenalRiesgo, ...]:
    """Una señal por tipo (la primera frase que la dispara), por prioridad.

    Solo se mira lo que dijo la persona mayor: el asistente puede nombrar el 112
    sin que haya riesgo.
    """
    primeras: dict[TipoRiesgo, SenalRiesgo] = {}
    for frase in transcripcion.frases_mayor():
        for senal in detectar_riesgos(frase):
            primeras.setdefault(senal.kind, senal)
    return tuple(primeras[tipo] for tipo in TipoRiesgo if tipo in primeras)
