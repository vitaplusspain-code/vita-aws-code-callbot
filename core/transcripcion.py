"""Transcripción de una llamada: quién dijo qué.

Los textos son datos de salud: no salen en `repr` ni en los logs.
"""

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from core.errores import TranscripcionInvalida

__all__ = [
    "Rol",
    "Transcripcion",
    "TurnoTranscripcion",
    "parsear_contact_lens",
]

ESTADO_COMPLETADO = "COMPLETED"
_MENSAJE = "La transcripción no tiene el formato esperado."


class Rol(StrEnum):
    """Quién habla: la persona mayor o el asistente de IA."""

    MAYOR = "mayor"
    IA = "ia"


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

    def como_texto(self) -> str:
        """Una línea por turno, con el rol delante, para dárselo al modelo."""
        return "\n".join(f"{t.rol.name}: {t.texto}" for t in self.turnos)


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
    except ValueError:  # incluye UnicodeDecodeError
        raise TranscripcionInvalida(_MENSAJE) from None
    if not isinstance(datos, Mapping):
        raise TranscripcionInvalida(_MENSAJE)
    return datos


def parsear_contact_lens(crudo: str | bytes | Mapping[str, Any]) -> Transcripcion:
    """Convierte el JSON de Contact Lens en una `Transcripcion`.

    Se saltan los turnos sin texto. Lanza
    `TranscripcionInvalida` si el documento no tiene `Transcript` como lista de
    objetos con `Content` de texto.
    """
    datos = _cargar(crudo)
    elementos = datos.get("Transcript")
    if not isinstance(elementos, list):
        raise TranscripcionInvalida(_MENSAJE)
    roles = _roles_de_participantes(datos)
    turnos: list[TurnoTranscripcion] = []
    for elemento in elementos:
        if not isinstance(elemento, Mapping):
            raise TranscripcionInvalida(_MENSAJE)
        contenido = elemento.get("Content")
        if not isinstance(contenido, str):
            raise TranscripcionInvalida(_MENSAJE)
        texto = " ".join(contenido.split())
        if texto:
            turnos.append(TurnoTranscripcion(_rol_de(elemento, roles), texto))
    estado = datos.get("JobStatus")
    return Transcripcion(tuple(turnos), estado if isinstance(estado, str) else None)
