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
class ColaFalsa:
    """Registra lo que se encolaría y los despertares."""

    error_encolar: Exception | None = None
    error_despertar: Exception | None = None
    encoladas: list[tuple[str, str, str | None, str]] = field(default_factory=list)
    despertadas: list[str] = field(default_factory=list)

    def encolar(
        self, contacto_id: str, motivo: str, call_id: str | None, origen: str
    ) -> None:
        if self.error_encolar:
            raise self.error_encolar
        self.encoladas.append((contacto_id, motivo, call_id, origen))

    def despertar(self, contacto_id: str) -> None:
        self.despertadas.append(contacto_id)
        if self.error_despertar:
            raise self.error_despertar


@dataclass
class AvisadorFalso:
    """Registra las peticiones de escalado (acepta una lista de resultados)."""

    resultados: list[ResultadoEscalado] = field(
        default_factory=lambda: [ResultadoEscalado.LLAMADA]
    )
    error: Exception | None = None
    peticiones: list[tuple[str, object, bool]] = field(default_factory=list)

    def escalar_checkin(
        self, call_id: str, motivo: object, *, desde_fin_llamada: bool = False
    ) -> ResultadoEscalado:
        self.peticiones.append((call_id, motivo, desde_fin_llamada))
        if self.error:
            raise self.error
        indice = min(len(self.peticiones), len(self.resultados)) - 1
        return self.resultados[indice]


@dataclass
class LlamadasRecientesFalsas:
    """Devuelve, en orden, lo que `llamada_reciente` iría leyendo."""

    lecturas: list[tuple[str, bool] | None] = field(
        default_factory=lambda: [(CALL_ID, False)]
    )
    error: Exception | None = None
    consultas: list[str] = field(default_factory=list)

    def llamada_reciente(self, contacto_id: str) -> tuple[str, bool] | None:
        self.consultas.append(contacto_id)
        if self.error:
            raise self.error
        indice = min(len(self.consultas), len(self.lecturas)) - 1
        return self.lecturas[indice]
