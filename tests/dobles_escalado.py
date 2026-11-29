"""Dobles en memoria del puerto de escalado (sin AWS)."""

from dataclasses import dataclass, field

from core.destinatario import Destinatario
from core.errores import ErrorBaseDatos
from core.escalar import IntentosAviso, Reclamacion, ReservaEscalado

CALL_ID = "44444444-4444-4444-4444-444444444444"
ALERT_ID = "11111111-1111-1111-1111-111111111111"
PERSON_ID = "22222222-2222-2222-2222-222222222222"
CONTACTO_ID = "33333333-3333-3333-3333-333333333333"
TELEFONO = "+34600000001"
PERSONA = "Carmen"
FAMILIAR = "Francisco"

RECLAMACION = Reclamacion(ALERT_ID, PERSON_ID, "fall_confirmed", "critical")
RECLAMACION_CHECKIN = Reclamacion(None, PERSON_ID, None, None)
DESTINATARIO = Destinatario(contacto_id=CONTACTO_ID, nombre=FAMILIAR, telefono=TELEFONO)


@dataclass
class RepositorioEscaladoFalso:
    """Reclamación atómica en memoria: solo la primera llamada se la queda."""

    reclamacion: Reclamacion | None = RECLAMACION
    nombre: str | None = PERSONA
    consentimiento: bool = True
    contacto: Destinatario | None = DESTINATARIO
    intentos: IntentosAviso = IntentosAviso(0, 0, 0)
    reserva_libre: bool = True
    errores: dict[str, Exception] = field(default_factory=dict)
    reclamadas: list[tuple[str, str]] = field(default_factory=list)
    liberadas: list[str] = field(default_factory=list)
    reservas: list[ReservaEscalado] = field(default_factory=list)
    contactos_registrados: list[tuple[str, str]] = field(default_factory=list)
    fallos: list[tuple[str, str]] = field(default_factory=list)
    orden: list[str] = field(default_factory=list)
    permiso_pedido: str | None = None
    # Solo para E2: el aviso ya salió, edad de la reclamación (None: no elegible).
    aviso_ya_salido: bool = False
    edad: float | None = 0.0
    retomadas: list[tuple[str, str, int]] = field(default_factory=list)
    # Métodos llamados con `checkin=True`.
    de_checkin: list[str] = field(default_factory=list)
    padres_intentos: list[str] = field(default_factory=list)
    reclamar_desde_fin: list[bool] = field(default_factory=list)

    def _fallar(self, metodo: str) -> None:
        self.orden.append(metodo)
        if metodo in self.errores:
            raise self.errores[metodo]

    def _marca(self, metodo: str, checkin: bool) -> None:
        if checkin:
            self.de_checkin.append(metodo)

    def reclamar(
        self,
        call_id: str,
        nivel: str,
        *,
        checkin: bool = False,
        desde_fin_llamada: bool = False,
    ) -> Reclamacion | None:
        self._fallar("reclamar")
        self.reclamar_desde_fin.append(desde_fin_llamada)
        self._marca("reclamar", checkin)
        if self.reclamacion is None or self.reclamadas:
            return None
        self.reclamadas.append((call_id, nivel))
        return self.reclamacion

    def aviso_salido(self, call_id: str) -> bool:
        self._fallar("aviso_salido")
        return self.aviso_ya_salido

    def segundos_reclamada(
        self, call_id: str, *, checkin: bool = False
    ) -> float | None:
        self._fallar("segundos_reclamada")
        self._marca("segundos_reclamada", checkin)
        return self.edad

    def retomar(
        self, call_id: str, nivel: str, caducidad_s: int, *, checkin: bool = False
    ) -> Reclamacion | None:
        """Atómica: solo una la retoma y solo si la reclamación caducó."""
        self._fallar("retomar")
        self._marca("retomar", checkin)
        caducada = self.edad is not None and self.edad >= caducidad_s
        if self.reclamacion is None or self.retomadas or not caducada:
            return None
        self.retomadas.append((call_id, nivel, caducidad_s))
        self.reclamadas.append((call_id, nivel))
        self.edad = 0.0
        return self.reclamacion

    def liberar(self, call_id: str, *, checkin: bool = False) -> None:
        self._fallar("liberar")
        self._marca("liberar", checkin)
        self.liberadas.append(call_id)
        self.reclamadas.clear()

    def nombre_persona(self, person_id: str) -> str | None:
        self._fallar("nombre_persona")
        return self.nombre

    def tiene_consentimiento(self, person_id: str, permiso: str) -> bool:
        self._fallar("tiene_consentimiento")
        self.permiso_pedido = permiso
        return self.consentimiento

    def contacto_principal(self, person_id: str) -> Destinatario | None:
        self._fallar("contacto_principal")
        return self.contacto

    def intentos_aviso(self, alert_id: str, contacto_id: str) -> IntentosAviso:
        self._fallar("intentos_aviso")
        return self.intentos

    def intentos_aviso_checkin(
        self, parent_call_id: str, contacto_id: str
    ) -> IntentosAviso:
        self._fallar("intentos_aviso_checkin")
        self.padres_intentos.append(parent_call_id)
        return self.intentos

    def reservar_aviso(self, reserva: ReservaEscalado) -> bool:
        self._fallar("reservar_aviso")
        if not self.reserva_libre:
            return False
        self.reservas.append(reserva)
        return True

    def registrar_contacto(self, call_id: str, contact_id: str) -> None:
        self._fallar("registrar_contacto")
        self.contactos_registrados.append((call_id, contact_id))
        self.aviso_ya_salido = True

    def registrar_fallo(self, call_id: str, codigo: str) -> None:
        self._fallar("registrar_fallo")
        self.fallos.append((call_id, codigo))


def error_base_datos() -> ErrorBaseDatos:
    return ErrorBaseDatos("fallo")
