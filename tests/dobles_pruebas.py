"""Dobles en memoria de los puertos de `ServicioPruebas` (sin AWS)."""

from dataclasses import dataclass, field

from core.avisar import Desenlace
from core.destinatario import Destinatario
from core.errores import CompaniaYaHechaHoy
from core.pruebas import PersonaPrueba


@dataclass
class RepositorioPruebasFalso:
    """Implementa `RepositorioPruebas`; anota todo lo que se escribe."""

    personas: dict[str, PersonaPrueba] = field(default_factory=dict)
    contactos: dict[str, Destinatario] = field(default_factory=dict)
    en_curso: set[str] = field(default_factory=set)
    companias_hoy: set[str] = field(default_factory=set)
    reserva_posible: bool = True
    alertas: list[tuple[str, str]] = field(default_factory=list)
    reservas: list[tuple[str, str, str]] = field(default_factory=list)
    contactos_registrados: list[tuple[str, str]] = field(default_factory=list)
    fallos: list[tuple[str, str]] = field(default_factory=list)
    id_alerta: str = "0b6f1c1e-4a52-4d0e-9d6a-1f2b3c4d5e6f"

    def persona_de_prueba(self, person_id: str) -> PersonaPrueba | None:
        return self.personas.get(person_id)

    def contacto_principal(self, person_id: str) -> Destinatario | None:
        return self.contactos.get(person_id)

    def hay_llamada_en_curso(self, person_id: str) -> bool:
        return person_id in self.en_curso

    def crear_alerta_simulada(self, person_id: str, tipo: str) -> str:
        self.alertas.append((person_id, tipo))
        return self.id_alerta

    def reservar_compania(self, call_id: str, person_id: str, telefono: str) -> bool:
        if person_id in self.companias_hoy:
            raise CompaniaYaHechaHoy("Ya hay una compañía hoy.")
        if not self.reserva_posible:
            return False
        self.reservas.append((call_id, person_id, telefono))
        return True

    def registrar_contacto(self, call_id: str, contact_id: str) -> None:
        self.contactos_registrados.append((call_id, contact_id))

    def registrar_fallo(self, call_id: str, codigo: str) -> None:
        self.fallos.append((call_id, codigo))


@dataclass
class AvisadorFalso:
    """Implementa `Avisador`: devuelve el desenlace indicado y anota las alertas."""

    desenlace: Desenlace | None = None
    alertas: list[str] = field(default_factory=list)

    def __call__(self, alert_id: str) -> Desenlace | None:
        self.alertas.append(alert_id)
        return self.desenlace
