"""Dobles para probar la conversación de un protocolo y su escalado (E1)."""

from core.checkin import Turno
from core.fin_llamada import Escalada


class Bitacora:
    """Orden en el que se guardó y se escaló (el escalado va siempre después)."""

    def __init__(self) -> None:
        self.eventos: list[str] = []


class RegistroConBitacora:
    """Guarda los turnos en una lista y anota el evento en la bitácora."""

    def __init__(self, bitacora: Bitacora | None = None) -> None:
        self.bitacora = bitacora or Bitacora()
        self.turnos: list[tuple[str, Turno]] = []
        self.contactos: list[str] = []

    def guardar_turno(self, call_id: str, contacto_id: str, turno: Turno) -> None:
        self.bitacora.eventos.append("guardar")
        self.turnos.append((call_id, turno))
        self.contactos.append(contacto_id)


class EscaladorEspia:
    """Anota las escaladas recibidas."""

    def __init__(self, bitacora: Bitacora | None = None) -> None:
        self.bitacora = bitacora or Bitacora()
        self.escaladas: list[Escalada] = []

    def escalar(self, escalada: Escalada) -> None:
        self.bitacora.eventos.append("escalar")
        self.escaladas.append(escalada)


class EscaladorQueLanza:
    """Rompe siempre, como un Connect caído."""

    def escalar(self, escalada: Escalada) -> None:
        raise RuntimeError("Connect caído")
