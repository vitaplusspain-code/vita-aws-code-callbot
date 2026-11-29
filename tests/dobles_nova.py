"""Dobles de los puertos de las Lambdas de Nova (sin AWS)."""

from collections.abc import Mapping
from dataclasses import dataclass, field

from core.checkin_guion import Trato
from core.escalar import ResultadoEscalado
from core.sesion_nova import LlamadaNova

CONTACTO = "5f0a9c2e-7777-4888-9999-aaaabbbbcccc"
CALL_ID = "44444444-4444-4444-4444-444444444444"
LLAMADA = LlamadaNova(CALL_ID, "Carmen", Trato.TU, "la huerta", None)


@dataclass
class RepositorioNovaFalso:
    """Check-in en curso de un único contacto."""

    llamada: LlamadaNova | None = LLAMADA
    contacto: str = CONTACTO
    errores: dict[str, Exception] = field(default_factory=dict)
    marcadas: list[tuple[str, str]] = field(default_factory=list)
    orden: list[str] = field(default_factory=list)

    def _paso(self, nombre: str) -> None:
        self.orden.append(nombre)
        if nombre in self.errores:
            raise self.errores[nombre]

    def llamada_en_curso(self, contacto_id: str) -> LlamadaNova | None:
        self._paso("llamada_en_curso")
        return self.llamada if contacto_id == self.contacto else None

    def call_id_en_curso(self, contacto_id: str) -> str | None:
        self._paso("call_id_en_curso")
        if self.llamada is None or contacto_id != self.contacto:
            return None
        return self.llamada.call_id

    def marcar_contestada(self, call_id: str, contacto_id: str) -> None:
        self._paso("marcar_contestada")
        self.marcadas.append((call_id, contacto_id))


@dataclass
class SesionFalsa:
    """Guarda lo que se escribiría en la sesión del asistente."""

    error: Exception | None = None
    escritas: list[tuple[str, Mapping[str, str]]] = field(default_factory=list)

    def actualizar_datos(self, contacto_id: str, datos: Mapping[str, str]) -> None:
        if self.error:
            raise self.error
        self.escritas.append((contacto_id, datos))


@dataclass
class AvisadorFalso:
    """Registra las peticiones de escalado."""

    resultado: ResultadoEscalado = ResultadoEscalado.LLAMADA
    error: Exception | None = None
    peticiones: list[tuple[str, object]] = field(default_factory=list)

    def escalar_checkin(self, call_id: str, motivo: object) -> ResultadoEscalado:
        self.peticiones.append((call_id, motivo))
        if self.error:
            raise self.error
        return self.resultado
