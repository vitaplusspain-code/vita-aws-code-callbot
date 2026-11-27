"""Acuses breves que se dicen antes de seguir cuando la persona cuenta algo.

No dan consejo ni prometen nada: solo muestran que se ha escuchado.
"""

from core.checkin_guion import Trato

__all__ = ["ACUSE_CONTADO", "ACUSE_SOLEDAD"]

# Pendiente de validar con VitaPlus.
ACUSE_CONTADO: dict[Trato, str] = {
    Trato.USTED: "Gracias por contármelo.",
    Trato.TU: "Gracias por contármelo.",
}
ACUSE_SOLEDAD: dict[Trato, str] = {
    Trato.USTED: "Gracias por contármelo. Siento que se sienta así.",
    Trato.TU: "Gracias por contármelo. Siento que te sientas así.",
}
