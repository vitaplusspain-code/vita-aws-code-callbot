"""Dobles de los puertos de la extracción para los tests."""

from collections.abc import Mapping
from typing import Any

from core.errores import ErrorExtractor
from core.extraccion import Indicador, ResultadoExtraccion
from core.puertos_extraccion import LlamadaExtraccion
from core.riesgo import SenalRiesgo
from core.transcripcion import Transcripcion

CATALOGO = (
    Indicador("sueno", "Cómo ha dormido", "enum", ("bien", "regular", "mal")),
    Indicador("animo_motivo", "Qué le pasa", "text", ()),
)


class LectorFalso:
    def __init__(self, transcripcion: Transcripcion) -> None:
        self.transcripcion = transcripcion
        self.claves: list[str] = []

    def leer(self, clave: str) -> Transcripcion:
        self.claves.append(clave)
        return self.transcripcion


class ExtractorFalso:
    def __init__(
        self, salida: Mapping[str, Any] | None = None, *, falla: bool = False
    ) -> None:
        self.salida = salida if salida is not None else {"observaciones": []}
        self.falla = falla
        self.llamadas = 0

    def extraer(
        self, transcripcion: Transcripcion, catalogo: tuple[Indicador, ...]
    ) -> Mapping[str, Any]:
        self.llamadas += 1
        if self.falla:
            raise ErrorExtractor("fallo")
        return self.salida


class RepositorioFalso:
    def __init__(self, llamada: LlamadaExtraccion | None) -> None:
        self.llamada = llamada
        self.eventos: list[str] = []
        self.claves: list[str] = []
        self.senales: tuple[SenalRiesgo, ...] = ()
        self.resultado: ResultadoExtraccion | None = None
        self.sin_frases: bool | None = None
        self.extraida = False

    def llamada_por_contacto(self, contacto_id: str) -> LlamadaExtraccion | None:
        return self.llamada

    def catalogo(self) -> tuple[Indicador, ...]:
        return CATALOGO

    def ya_extraida(self, llamada: LlamadaExtraccion) -> bool:
        return self.extraida

    def guardar_transcripcion(self, llamada: LlamadaExtraccion, clave: str) -> None:
        self.eventos.append("transcripcion")
        self.claves.append(clave)

    def guardar_riesgo(
        self, llamada: LlamadaExtraccion, senales: tuple[SenalRiesgo, ...]
    ) -> None:
        self.eventos.append("riesgo")
        self.senales = senales

    def guardar_extraccion(
        self,
        llamada: LlamadaExtraccion,
        resultado: ResultadoExtraccion,
        *,
        sin_frases: bool,
    ) -> None:
        self.eventos.append("extraccion")
        self.resultado = resultado
        self.sin_frases = sin_frases
