"""Casos de uso de las Lambdas de Nova: datos de sesión y herramientas.

Sin AWS: hablan con puertos. Una llamada solo se reconoce por el
`connect_contact_id` del contacto que invoca y solo si es un check-in en curso.
Los servicios no lanzan hacia quien llama (Connect, el modelo): registran el
tipo del fallo, nunca datos personales, y devuelven un resultado cerrado.
"""

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from core.checkin_guion import Trato
from core.datos_sesion import datos_de_sesion
from core.escalar import MotivoCheckin
from core.tipos import es_uuid

__all__ = [
    "MARGEN_DESPERTAR_MS",
    "MARGEN_MS",
    "MOTIVO_EMERGENCIA",
    "ColaEscalado",
    "LlamadaNova",
    "OrigenEscalado",
    "RepositorioNova",
    "ResultadoHerramienta",
    "ResultadoSesion",
    "ServicioDatosSesion",
    "ServicioHerramientas",
    "SesionAsistente",
]

logger = logging.getLogger(__name__)

# Margen mínimo (ms) para empezar otra llamada: Connect corta la Lambda a los 8 s.
MARGEN_MS = 1500
# Para despertar Aurora hace falta además el peor caso de la invocación (1 s).
MARGEN_DESPERTAR_MS = MARGEN_MS + 1000
# Motivo con el que la herramienta «emergencia» escala (E1, urgente).
MOTIVO_EMERGENCIA = "riesgo"


class ResultadoSesion(StrEnum):
    """Lo que la Lambda de datos de sesión devuelve al flujo (solo cadenas)."""

    OK = "ok"
    SIN_LLAMADA = "sin_llamada"
    ERROR = "error"


class ResultadoHerramienta(StrEnum):
    """Lo que las herramientas devuelven al flujo o al modelo."""

    EN_CURSO = "en_curso"
    # Ya no se devuelve (el aviso es asíncrono); el flujo lo sigue aceptando.
    AVISADO = "avisado"
    NO_APLICA = "no_aplica"
    ERROR = "error"


class OrigenEscalado(StrEnum):
    """Por dónde llegó la petición de escalar: flujo de Connect o MCP."""

    FLUJO = "flujo"
    MCP = "mcp"


@dataclass(frozen=True)
class LlamadaNova:
    """Check-in en curso y datos de la persona (el nombre es dato personal)."""

    call_id: str
    nombre: str
    trato: Trato
    gustos: str | None
    rutinas: str | None

    def __repr__(self) -> str:
        """Sin datos personales."""
        return "LlamadaNova(...)"


class RepositorioNova(Protocol):
    """Lecturas y marcas de la base para las Lambdas de Nova."""

    def llamada_en_curso(self, contacto_id: str) -> LlamadaNova | None:
        """Check-in sin terminar de ese contacto, con los datos de la persona."""

    def marcar_contestada(self, call_id: str, contacto_id: str) -> None:
        """Rellena `answered_at` si estaba vacío."""


class SesionAsistente(Protocol):
    """Sesión del asistente de Connect (`DescribeContact` + `UpdateSessionData`)."""

    def actualizar_datos(self, contacto_id: str, datos: Mapping[str, str]) -> None:
        """Escribe los datos en la sesión del contacto; lanza si no puede."""


class ColaEscalado(Protocol):
    """Cola hacia la Lambda asíncrona de escalado (`InvocationType=Event`)."""

    def encolar(
        self, contacto_id: str, motivo: str, call_id: str | None, origen: str
    ) -> None:
        """Encola el escalado; lanza si no se pudo encolar."""

    def despertar(self, contacto_id: str) -> None:
        """Pide despertar Aurora y reescribir la sesión; no debe lanzar."""


class ServicioDatosSesion:
    """Prepara la sesión del asistente con los datos de la persona."""

    def __init__(
        self,
        repositorio: RepositorioNova,
        sesion: SesionAsistente,
        cola: ColaEscalado | None = None,
    ) -> None:
        """Recibe los puertos; sin `cola` no se despierta a nadie."""
        self._repositorio = repositorio
        self._sesion = sesion
        self._cola = cola

    def preparar(
        self,
        contacto_id: object,
        restante_ms: Callable[[], int] | None = None,
    ) -> ResultadoSesion:
        """Marca la llamada como contestada y escribe los datos en la sesión.

        Con `restante_ms` (milisegundos que quedan a la Lambda) no empieza otra
        llamada si quedan menos de `MARGEN_MS`: devuelve `error`.
        """
        if not es_uuid(contacto_id):
            logger.warning("nova_sesion_contacto_invalido")
            return ResultadoSesion.SIN_LLAMADA
        contacto = str(contacto_id).lower()
        try:
            restante = self._hay_tiempo(restante_ms)
            if restante is None or restante >= MARGEN_DESPERTAR_MS:
                self._despertar(contacto)
            llamada = self._repositorio.llamada_en_curso(contacto)
            if llamada is None:
                logger.warning("nova_sesion_sin_llamada")
                return ResultadoSesion.SIN_LLAMADA
            self._hay_tiempo(restante_ms)
            self._repositorio.marcar_contestada(llamada.call_id, contacto)
            datos = datos_de_sesion(
                nombre=llamada.nombre,
                trato=llamada.trato,
                gustos=llamada.gustos,
                rutinas=llamada.rutinas,
                contacto=contacto,
            )
            self._hay_tiempo(restante_ms)
            self._sesion.actualizar_datos(contacto, datos)
        except Exception as error:  # nunca lanza hacia Connect
            logger.error("nova_sesion_fallida", extra={"tipo": type(error).__name__})
            return ResultadoSesion.ERROR
        return ResultadoSesion.OK

    def _despertar(self, contacto: str) -> None:
        """Despierta Aurora en segundo plano; un fallo solo se registra."""
        if self._cola is None:
            return
        try:
            self._cola.despertar(contacto)
        except Exception as error:  # el despertar nunca cambia el resultado
            logger.warning(
                "nova_sesion_despertar_fallido", extra={"tipo": type(error).__name__}
            )

    @staticmethod
    def _hay_tiempo(restante_ms: Callable[[], int] | None) -> int | None:
        """Milisegundos que quedan; lanza `TimeoutError` si no hay margen."""
        if restante_ms is None:
            return None
        restante = restante_ms()
        if restante < MARGEN_MS:
            raise TimeoutError("Sin tiempo para otra llamada.")
        return restante


_MOTIVOS = frozenset(motivo.value for motivo in MotivoCheckin)


class ServicioHerramientas:
    """Encola el escalado de un check-in en curso y contesta sin esperar."""

    def __init__(self, cola: ColaEscalado) -> None:
        """Recibe la cola; no toca la base (la Lambda asíncrona sí)."""
        self._cola = cola

    def escalar(
        self,
        contacto_id: object,
        motivo: object,
        origen: OrigenEscalado = OrigenEscalado.FLUJO,
        call_id: object = None,
    ) -> ResultadoHerramienta:
        """Valida el contacto y el motivo y encola el escalado.

        `en_curso` si se encoló; `no_aplica` si el contacto o el motivo no son
        válidos; `error` si falla el encolado. `call_id` es solo una pista: la
        Lambda asíncrona decide con lo que dice la base.
        """
        if not es_uuid(contacto_id):
            logger.warning("nova_herramienta_contacto_invalido")
            return ResultadoHerramienta.NO_APLICA
        if not isinstance(motivo, str) or motivo not in _MOTIVOS:
            logger.warning("nova_herramienta_motivo_invalido")
            return ResultadoHerramienta.NO_APLICA
        pista = str(call_id).lower() if es_uuid(call_id) else None
        try:
            self._cola.encolar(str(contacto_id).lower(), motivo, pista, origen.value)
        except Exception as error:  # nunca lanza hacia el flujo ni el modelo
            logger.error(
                "nova_herramienta_fallida", extra={"tipo": type(error).__name__}
            )
            return ResultadoHerramienta.ERROR
        logger.info("nova_herramienta_encolada", extra={"origen": origen.value})
        return ResultadoHerramienta.EN_CURSO
