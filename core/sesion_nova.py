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
from core.escalar import ResultadoEscalado
from core.tipos import es_uuid

__all__ = [
    "MOTIVO_EMERGENCIA",
    "AvisadorCheckin",
    "LlamadaNova",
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
# Motivo con el que la herramienta «emergencia» escala (E1, urgente).
MOTIVO_EMERGENCIA = "riesgo"


class ResultadoSesion(StrEnum):
    """Lo que la Lambda de datos de sesión devuelve al flujo (solo cadenas)."""

    OK = "ok"
    SIN_LLAMADA = "sin_llamada"
    ERROR = "error"


class ResultadoHerramienta(StrEnum):
    """Lo que las herramientas devuelven al flujo o al modelo."""

    AVISADO = "avisado"
    NO_APLICA = "no_aplica"
    ERROR = "error"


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

    def call_id_en_curso(self, contacto_id: str) -> str | None:
        """`call_id` del check-in sin terminar de ese contacto."""


class SesionAsistente(Protocol):
    """Sesión del asistente de Connect (`DescribeContact` + `UpdateSessionData`)."""

    def actualizar_datos(self, contacto_id: str, datos: Mapping[str, str]) -> None:
        """Escribe los datos en la sesión del contacto; lanza si no puede."""


class AvisadorCheckin(Protocol):
    """Parte de `ServicioEscalado` que usan las herramientas."""

    def escalar_checkin(self, call_id: str, motivo: object) -> ResultadoEscalado:
        """Escala el check-in al familiar (E1)."""


class ServicioDatosSesion:
    """Prepara la sesión del asistente con los datos de la persona."""

    def __init__(self, repositorio: RepositorioNova, sesion: SesionAsistente) -> None:
        """Recibe los puertos."""
        self._repositorio = repositorio
        self._sesion = sesion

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
            self._hay_tiempo(restante_ms)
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

    @staticmethod
    def _hay_tiempo(restante_ms: Callable[[], int] | None) -> None:
        """Lanza `TimeoutError` si no queda margen para otra llamada."""
        if restante_ms is not None and restante_ms() < MARGEN_MS:
            raise TimeoutError("Sin tiempo para otra llamada.")


# Resultados en los que el familiar ya ha sido avisado (ahora o antes).
_AVISADO = frozenset(
    {
        ResultadoEscalado.LLAMADA,
        ResultadoEscalado.LLAMADA_SIN_REGISTRO,
        ResultadoEscalado.YA_ESCALADA,
        ResultadoEscalado.YA_AVISADA,
    }
)


class ServicioHerramientas:
    """Escala un check-in en curso a petición del flujo o del modelo."""

    def __init__(self, repositorio: RepositorioNova, avisador: AvisadorCheckin) -> None:
        """Recibe los puertos."""
        self._repositorio = repositorio
        self._avisador = avisador

    def escalar(self, contacto_id: object, motivo: object) -> ResultadoHerramienta:
        """Resuelve el `call_id` del contacto y escala con ese motivo.

        Solo `avisado` si de verdad hay aviso; cualquier otra cosa que no sea un
        fallo (sin llamada, motivo inválido, sin contacto...) es `no_aplica`.
        """
        if not es_uuid(contacto_id):
            logger.warning("nova_herramienta_contacto_invalido")
            return ResultadoHerramienta.NO_APLICA
        try:
            call_id = self._repositorio.call_id_en_curso(str(contacto_id).lower())
            if call_id is None:
                logger.warning("nova_herramienta_sin_llamada")
                return ResultadoHerramienta.NO_APLICA
            resultado = self._avisador.escalar_checkin(call_id, motivo)
        except Exception as error:  # nunca lanza hacia el flujo ni el modelo
            logger.error(
                "nova_herramienta_fallida", extra={"tipo": type(error).__name__}
            )
            return ResultadoHerramienta.ERROR
        logger.info("nova_herramienta_resultado", extra={"resultado": resultado.value})
        if resultado in _AVISADO:
            return ResultadoHerramienta.AVISADO
        return ResultadoHerramienta.NO_APLICA
