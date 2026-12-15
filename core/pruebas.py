"""Pruebas de los tres carriles del callbot (`POST /pruebas`).

Sirve para que el equipo funcional compruebe a mano el callbot con personas de
la base y móviles de la lista blanca; nunca se pueden escribir números. Cada
carril hace lo mismo que en producción:

- `comprobacion`: abre una alerta de caída simulada y el motor de protocolos
  llama a la persona (hace falta P2 activo).
- `emergencia`: abre un SOS simulado y se llama al familiar de prioridad 1.
- `compania`: llama a la persona con el flujo de Nova ahora mismo.

La lista blanca (del móvil que va a sonar) se comprueba ANTES de crear nada, y
no se lanza otra llamada si la persona ya tiene una abierta. Sin AWS: todo por
puertos.
"""

import logging
from collections.abc import Callable, Collection
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Protocol, runtime_checkable
from uuid import uuid4

from pydantic import BaseModel, ConfigDict

from core.avisar import Desenlace, Resultado
from core.aviso import validar_cuerpo_json
from core.destinatario import Destinatario
from core.errores import (
    CarrilNoDisponible,
    DatosInvalidos,
    ErrorConnect,
    LlamadaEnCurso,
    PersonaNoEncontrada,
    TelefonoNoPermitido,
)
from core.lanzador import (
    VERSION_NOVA_PRUEBA,
    CanalCheckin,
    RegistroLlamada,
    ResultadoLlamada,
    llamar_reservado,
)
from core.lista_blanca import ListaBlanca
from core.tipos import Uuid

__all__ = [
    "KIND_CAIDA",
    "KIND_SOS",
    "PROTOCOLO_COMPROBACION",
    "VERSION_NOVA_PRUEBA",
    "Avisador",
    "Carril",
    "PersonaPrueba",
    "RepositorioPruebas",
    "ResultadoPrueba",
    "ServicioPruebas",
    "SolicitudPrueba",
    "parsear_solicitud_json",
]

logger = logging.getLogger(__name__)

# Tipos de la alerta simulada (`detail.kind` de `callbot_open_alert`).
KIND_CAIDA = "fall"
KIND_SOS = "sos"
# Protocolo que atiende la caída: sin él, la caída avisaría directo al familiar.
PROTOCOLO_COMPROBACION = "P2"
_FALLOS_DEL_CANAL = frozenset(
    {Resultado.FALLO_CANAL, Resultado.FALLO_CANAL_SIN_REGISTRO}
)


class Carril(StrEnum):
    """Los tres carriles que se pueden probar."""

    COMPROBACION = "comprobacion"
    EMERGENCIA = "emergencia"
    COMPANIA = "compania"


class SolicitudPrueba(BaseModel):
    """Cuerpo de `POST /pruebas`: a quién y por qué carril. Nada más."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    persona_id: Uuid
    carril: Carril


def parsear_solicitud_json(cuerpo: str | bytes | None) -> SolicitudPrueba:
    """Valida el cuerpo; lanza `AvisoInvalido` con un mensaje fijo si no cumple."""
    return validar_cuerpo_json(SolicitudPrueba, cuerpo)


@dataclass(frozen=True)
class PersonaPrueba:
    """Persona de la base; el móvil (dato personal) es el de su perfil activo."""

    person_id: str
    telefono: str | None = field(default=None, repr=False)


@dataclass(frozen=True)
class ResultadoPrueba:
    """Qué se lanzó: el carril, la referencia (alerta o llamada) y el desenlace."""

    carril: Carril
    referencia: str
    resultado: str


@runtime_checkable
class RepositorioPruebas(RegistroLlamada, Protocol):
    """Lecturas y escrituras de `/pruebas` en Aurora.

    Todos los métodos lanzan `ErrorBaseDatos` si Aurora falla.
    """

    def persona_de_prueba(self, person_id: str) -> PersonaPrueba | None:
        """La persona y el móvil de su perfil activo; `None` si no existe."""
        ...

    def contacto_principal(self, person_id: str) -> Destinatario | None:
        """El familiar de prioridad 1 que recibe avisos, si lo hay."""
        ...

    def hay_llamada_en_curso(self, person_id: str) -> bool:
        """Indica si la persona tiene una llamada abierta y reciente."""
        ...

    def crear_alerta_simulada(self, person_id: str, tipo: str) -> str:
        """Abre una alerta de reloj (`fall` o `sos`) y devuelve su `alert_id`."""
        ...

    def reservar_compania(self, call_id: str, person_id: str, telefono: str) -> bool:
        """Crea la fila de la llamada de compañía de prueba.

        `False` si ya no procede (el perfil cambió). Lanza `CompaniaYaHechaHoy`
        si el índice del día rechaza la fila.
        """
        ...


# Avisa de la alerta por el camino de producción (protocolo o directo).
Avisador = Callable[[str], Desenlace | None]


def _uuid_nuevo() -> str:
    return str(uuid4())


@dataclass(frozen=True)
class ServicioPruebas:
    """Orquesta los tres carriles contra los puertos; no sabe nada de AWS."""

    repositorio: RepositorioPruebas
    canal_nova: CanalCheckin
    avisar_alerta: Avisador
    lista_blanca: ListaBlanca
    protocolos_activos: Collection[str]
    nuevo_id: Callable[[], str] = _uuid_nuevo

    def lanzar(self, solicitud: SolicitudPrueba) -> ResultadoPrueba:
        """Lanza el carril pedido para esa persona.

        Lanza `PersonaNoEncontrada`, `CarrilNoDisponible`, `TelefonoNoPermitido`,
        `LlamadaEnCurso`, `CompaniaYaHechaHoy`, `ErrorConnect` o `ErrorBaseDatos`.
        Nada se crea hasta pasar la lista blanca.
        """
        carril = solicitud.carril
        if (
            carril is Carril.COMPROBACION
            and PROTOCOLO_COMPROBACION not in self.protocolos_activos
        ):
            raise CarrilNoDisponible("La comprobación necesita P2 activo.")
        persona = self.repositorio.persona_de_prueba(solicitud.persona_id)
        if persona is None:
            raise PersonaNoEncontrada("La persona no existe.")
        telefono = self._telefono_que_sonara(carril, persona)
        if not self.lista_blanca.permite(telefono):
            raise TelefonoNoPermitido("Teléfono fuera de la lista blanca.")
        if self.repositorio.hay_llamada_en_curso(persona.person_id):
            raise LlamadaEnCurso("La persona tiene una llamada en curso.")
        if carril is Carril.COMPANIA:
            return self._compania(persona.person_id, telefono)
        tipo = KIND_CAIDA if carril is Carril.COMPROBACION else KIND_SOS
        return self._alerta(carril, persona.person_id, tipo)

    def _telefono_que_sonara(self, carril: Carril, persona: PersonaPrueba) -> str:
        """Móvil de la persona, o el del familiar de prioridad 1 en emergencia."""
        telefono = persona.telefono
        if carril is Carril.EMERGENCIA:
            contacto = self.repositorio.contacto_principal(persona.person_id)
            telefono = contacto.telefono if contacto is not None else None
        if telefono is None:
            raise CarrilNoDisponible("No hay a quién llamar en ese carril.")
        return telefono

    def _alerta(self, carril: Carril, person_id: str, tipo: str) -> ResultadoPrueba:
        """Abre la alerta simulada y la atiende como en producción."""
        alert_id = self.repositorio.crear_alerta_simulada(person_id, tipo)
        desenlace = self.avisar_alerta(alert_id)
        if desenlace is None:
            raise DatosInvalidos("La alerta simulada no es válida.")
        if desenlace.resultado in _FALLOS_DEL_CANAL:
            # El `alert_id` no es dato personal: deja rastro de la alerta creada.
            logger.error(
                "prueba_canal_fallido",
                extra={"carril": carril.value, "alert_id": alert_id},
            )
            raise ErrorConnect("No se pudo iniciar la llamada.")
        logger.info(
            "prueba_lanzada",
            extra={"carril": carril.value, "resultado": desenlace.resultado.value},
        )
        return ResultadoPrueba(carril, alert_id, desenlace.resultado.value)

    def _compania(self, person_id: str, telefono: str) -> ResultadoPrueba:
        """Reserva la fila y llama con el flujo de Nova."""
        call_id = self.nuevo_id()
        if not self.repositorio.reservar_compania(call_id, person_id, telefono):
            raise CarrilNoDisponible("No se pudo reservar la llamada.")
        resultado = llamar_reservado(
            self.repositorio, self.canal_nova, telefono, call_id
        )
        if resultado in (ResultadoLlamada.FALLO, ResultadoLlamada.FALLO_SIN_REGISTRO):
            raise ErrorConnect("No se pudo iniciar la llamada.")
        logger.info(
            "prueba_lanzada",
            extra={"carril": Carril.COMPANIA.value, "resultado": resultado.value},
        )
        return ResultadoPrueba(Carril.COMPANIA, call_id, resultado.value)
