"""Puertos de la extracción posterior a la llamada."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable

from core.extraccion import Indicador, ResultadoExtraccion
from core.riesgo import SenalRiesgo
from core.transcripcion import Transcripcion

__all__ = [
    "ExtractorLLM",
    "LectorTranscripcion",
    "LlamadaExtraccion",
    "RepositorioExtraccion",
]


@dataclass(frozen=True)
class LlamadaExtraccion:
    """La llamada a la que pertenece la transcripción.

    `contacto_id` viaja con ella: toda escritura exige las dos cosas a la vez.
    """

    call_id: str
    contacto_id: str


@runtime_checkable
class LectorTranscripcion(Protocol):
    """Obtiene la transcripción de un contacto."""

    def leer(self, clave: str) -> Transcripcion:
        """Lee y parsea la transcripción guardada en `clave`.

        Lanza `TranscripcionInvalida` si el formato no es el esperado y
        `ErrorAlmacenamiento` si no se puede leer.
        """
        ...


@runtime_checkable
class ExtractorLLM(Protocol):
    """Pide a un modelo los datos de la conversación (salida sin validar)."""

    def extraer(
        self, transcripcion: Transcripcion, catalogo: tuple[Indicador, ...]
    ) -> Mapping[str, Any]:
        """Devuelve el objeto que propone el modelo.

        La salida no es de confianza: la valida `validar_salida`. Lanza
        `ErrorExtractor` si el modelo falla.
        """
        ...


@runtime_checkable
class RepositorioExtraccion(Protocol):
    """Lee y escribe la extracción con la llamada ya cerrada.

    Todas las escrituras se pueden repetir sin duplicar nada.
    """

    def llamada_por_contacto(self, contacto_id: str) -> LlamadaExtraccion | None:
        """La llamada de check-in de ese contacto de Connect, si existe."""
        ...

    def catalogo(self) -> tuple[Indicador, ...]:
        """Indicadores activos que la extracción sabe escribir."""
        ...

    def ya_extraida(self, llamada: LlamadaExtraccion) -> bool:
        """La llamada ya tiene la extracción `nova-v1` completa.

        Es la ficha con `summary`, que se escribe la última: una escritura a
        medias no cuenta y se reintenta.
        """
        ...

    def guardar_transcripcion(self, llamada: LlamadaExtraccion, clave: str) -> None:
        """Apunta dónde está la transcripción (`transcript_s3_key`)."""
        ...

    def guardar_riesgo(
        self, llamada: LlamadaExtraccion, senales: tuple[SenalRiesgo, ...]
    ) -> None:
        """Registra las señales de riesgo de la transcripción."""
        ...

    def guardar_extraccion(
        self,
        llamada: LlamadaExtraccion,
        resultado: ResultadoExtraccion,
        *,
        sin_frases: bool,
    ) -> None:
        """Escribe observaciones y, la última, la ficha.

        Con `sin_frases` (autolesión) además se quita el `verbatim`. El
        resultado ya viene saneado por `sanear_por_autolesion`.
        """
        ...
