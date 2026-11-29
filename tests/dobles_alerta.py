"""Dobles en memoria del modo protocolo (sin AWS)."""

from dataclasses import dataclass, field

from core.errores import ErrorCallbot
from core.puertos import ReservaProtocolo
from tests.dobles import RepositorioFalso


@dataclass
class RepositorioAlertasFalso(RepositorioFalso):
    """Implementa `RepositorioAlertas`: aviso directo y llamada de protocolo."""

    moviles: dict[str, str] = field(default_factory=dict)
    reservas_protocolo: list[ReservaProtocolo] = field(default_factory=list)
    fallar_al_reservar_protocolo: ErrorCallbot | None = None
    fallar_al_leer_alerta: ErrorCallbot | None = None

    def alerta_abierta(self, alert_id: str):  # type: ignore[no-untyped-def]
        if self.fallar_al_leer_alerta is not None:
            raise self.fallar_al_leer_alerta
        return super().alerta_abierta(alert_id)

    def movil_de_persona(self, person_id: str) -> str | None:
        return self.moviles.get(person_id)

    def reservar_llamada_protocolo(self, reserva: ReservaProtocolo) -> bool:
        if self.fallar_al_reservar_protocolo is not None:
            raise self.fallar_al_reservar_protocolo
        ya = any(
            r.alerta.alert_id == reserva.alerta.alert_id
            for r in self.reservas_protocolo
        )
        if ya:
            return False
        self.reservas_protocolo.append(reserva)
        return True


@dataclass
class CanalConversacionFalso:
    """Implementa `CanalCheckin`: devuelve un id fijo o lanza el error indicado."""

    contact_id: str = "contacto-conversacion"
    error: Exception | None = None
    llamadas: list[tuple[str, str]] = field(default_factory=list)

    def iniciar_llamada_checkin(self, destino: str, call_id: str) -> str:
        self.llamadas.append((destino, call_id))
        if self.error is not None:
            raise self.error
        return self.contact_id
