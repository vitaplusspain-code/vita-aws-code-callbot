"""Transcripción de una llamada: quién dijo qué.

Los textos son datos de salud: no salen en `repr` ni en los logs.
"""

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from core.errores import TranscripcionInvalida
from core.normalizar import limpiar_texto

__all__ = [
    "MAXIMO_CARACTERES",
    "MAXIMO_TURNOS",
    "Rol",
    "Transcripcion",
    "TurnoTranscripcion",
    "parsear_contact_lens",
]

ESTADO_COMPLETADO = "COMPLETED"
# Topes de entrada. Una transcripción que los pasa se RECHAZA entera
# (`TranscripcionInvalida`, permanente) en vez de truncarse: truncar dejaría sin
# mirar el final de la llamada, justo donde puede estar el riesgo. Una llamada
# de 10 minutos son unas decenas de turnos y pocos miles de caracteres.
MAXIMO_TURNOS = 2000
MAXIMO_CARACTERES = 200_000
_MENSAJE = "La transcripción no tiene el formato esperado."


class Rol(StrEnum):
    """Quién habla: la persona mayor o el asistente de IA."""

    MAYOR = "mayor"
    IA = "ia"


def _sin_delimitadores(texto: str) -> str:
    return texto.replace("<", " ").replace(">", " ")


@dataclass(frozen=True)
class TurnoTranscripcion:
    """Una intervención con su rol."""

    rol: Rol
    texto: str = field(repr=False)


@dataclass(frozen=True)
class Transcripcion:
    """Los turnos de la llamada, en orden."""

    turnos: tuple[TurnoTranscripcion, ...]
    # `JobStatus` del análisis; `None` si el documento no lo trae.
    estado_analisis: str | None = None

    @property
    def completada(self) -> bool:
        """El análisis terminó bien (o el documento no dice su estado)."""
        return self.estado_analisis in (None, ESTADO_COMPLETADO)

    def frases_mayor(self) -> tuple[str, ...]:
        """Solo lo que dijo la persona mayor, turno a turno."""
        return tuple(t.texto for t in self.turnos if t.rol is Rol.MAYOR)

    def frases_ia(self) -> tuple[str, ...]:
        """Lo que dijo el asistente (o cualquier otro que no sea el mayor)."""
        return tuple(t.texto for t in self.turnos if t.rol is not Rol.MAYOR)

    def como_texto(self) -> str:
        """Una línea por turno, con el rol delante, para dárselo al modelo.

        Se quitan `<` y `>` de los textos para que nadie pueda cerrar el
        delimitador `<transcripcion>` del mensaje y colar instrucciones.
        """
        return "\n".join(
            f"{t.rol.name}: {_sin_delimitadores(t.texto)}" for t in self.turnos
        )


# Único sitio que conoce el formato de Contact Lens (análisis posterior a la
# llamada, versión 1.1.0): `Transcript[]` con `ParticipantId` y `Content`, y
# `Participants[]` con `ParticipantId`/`ParticipantRole` (CUSTOMER, AGENT). En
# llamadas solo con bot la IA puede ser AGENT o SYSTEM: solo CUSTOMER es el
# mayor y todo lo demás es la IA. Ajustar solo aquí.
_CLIENTE = "CUSTOMER"


def _roles_de_participantes(datos: Mapping[str, Any]) -> dict[str, str]:
    participantes = datos.get("Participants")
    if not isinstance(participantes, list):
        return {}
    return {
        p["ParticipantId"]: p["ParticipantRole"]
        for p in participantes
        if isinstance(p, Mapping)
        and isinstance(p.get("ParticipantId"), str)
        and isinstance(p.get("ParticipantRole"), str)
    }


def _rol_de(elemento: Mapping[str, Any], roles: Mapping[str, str]) -> Rol:
    identificador = elemento.get("ParticipantId")
    rol = roles.get(identificador) if isinstance(identificador, str) else None
    rol = rol or elemento.get("ParticipantRole") or identificador
    return Rol.MAYOR if rol == _CLIENTE else Rol.IA


def _cargar(crudo: str | bytes | Mapping[str, Any]) -> Mapping[str, Any]:
    if isinstance(crudo, Mapping):
        return crudo
    if not isinstance(crudo, str | bytes):
        raise TranscripcionInvalida(_MENSAJE)
    try:
        datos = json.loads(crudo)
    except (ValueError, RecursionError, MemoryError):  # incl. UnicodeDecodeError
        raise TranscripcionInvalida(_MENSAJE) from None
    if not isinstance(datos, Mapping):
        raise TranscripcionInvalida(_MENSAJE)
    return datos


def parsear_contact_lens(crudo: str | bytes | Mapping[str, Any]) -> Transcripcion:
    """Convierte el JSON de Contact Lens en una `Transcripcion`.

    Se limpian los textos (sin NUL ni caracteres de control) y se saltan los
    turnos sin texto. Lanza `TranscripcionInvalida` si se pasan los topes
    (`MAXIMO_TURNOS`, `MAXIMO_CARACTERES`) o si el documento no tiene
    `Transcript` como lista de
    objetos con `Content` de texto.
    """
    datos = _cargar(crudo)
    elementos = datos.get("Transcript")
    if not isinstance(elementos, list):
        raise TranscripcionInvalida(_MENSAJE)
    roles = _roles_de_participantes(datos)
    if len(elementos) > MAXIMO_TURNOS:
        raise TranscripcionInvalida(_MENSAJE)
    turnos: list[TurnoTranscripcion] = []
    caracteres = 0
    for elemento in elementos:
        if not isinstance(elemento, Mapping):
            raise TranscripcionInvalida(_MENSAJE)
        contenido = elemento.get("Content")
        if not isinstance(contenido, str):
            raise TranscripcionInvalida(_MENSAJE)
        texto = limpiar_texto(contenido)
        caracteres += len(texto)
        if caracteres > MAXIMO_CARACTERES:
            raise TranscripcionInvalida(_MENSAJE)
        if texto:
            turnos.append(TurnoTranscripcion(_rol_de(elemento, roles), texto))
    estado = datos.get("JobStatus")
    return Transcripcion(tuple(turnos), estado if isinstance(estado, str) else None)
