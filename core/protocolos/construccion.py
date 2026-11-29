"""Textos comunes y constructores para escribir protocolos como datos.

Los cierres están pendientes de validación clínica por VitaPlus. Sin consejo
clínico, sin palabras con género y con «Hasta luego».
"""

from dataclasses import dataclass

from core.protocolos.modelo import Escalado, Salida

__all__ = [
    "AVISO_FAMILIA_LLAMA",
    "AVISO_URGENTE",
    "AVISO_URGENTE_MAL",
    "BIEN_APUNTADO",
    "FRASES_AYUDA_NO",
    "FRASES_AYUDA_SI",
    "SIN_RESPUESTA",
    "Cierre",
    "salida",
]


@dataclass(frozen=True)
class Cierre:
    """Un mismo cierre en tú y en usted."""

    tu: str
    usted: str


BIEN_APUNTADO = Cierre(
    tu="Me alegro de que estés bien, {nombre}. Lo dejo apuntado. Hasta luego.",
    usted="Me alegro de que esté bien, {nombre}. Lo dejo apuntado. Hasta luego.",
)
AVISO_FAMILIA_LLAMA = Cierre(
    tu=(
        "De acuerdo, {nombre}. Ahora mismo aviso a tu familia para que te llame. "
        "Si empeoras, llama al 112. Hasta luego."
    ),
    usted=(
        "De acuerdo, {nombre}. Ahora mismo aviso a su familia para que le llame. "
        "Si empeora, llame al 112. Hasta luego."
    ),
)
AVISO_URGENTE = Cierre(
    tu=(
        "De acuerdo, {nombre}. Aviso ahora mismo a tu familia. "
        "Si necesitas ayuda urgente, llama al 112. Hasta luego."
    ),
    usted=(
        "De acuerdo, {nombre}. Aviso ahora mismo a su familia. "
        "Si necesita ayuda urgente, llame al 112. Hasta luego."
    ),
)
AVISO_URGENTE_MAL = Cierre(
    tu=(
        "Siento que no te encuentres bien, {nombre}. Aviso ahora mismo a tu "
        "familia. Si necesitas ayuda urgente, llama al 112. Hasta luego."
    ),
    usted=(
        "Siento que no se encuentre bien, {nombre}. Aviso ahora mismo a su "
        "familia. Si necesita ayuda urgente, llame al 112. Hasta luego."
    ),
)
SIN_RESPUESTA = Cierre(
    tu=(
        "No te he oído bien. Voy a avisar a tu familia. "
        "Si necesitas ayuda, llama al 112. Hasta luego."
    ),
    usted=(
        "No le he oído bien. Voy a avisar a su familia. "
        "Si necesita ayuda, llame al 112. Hasta luego."
    ),
)

# Vocabulario de las preguntas «¿Necesitas ayuda?».
# Ante la duda, «no estoy bien» cuenta como que sí necesita ayuda.
FRASES_AYUDA_SI = (
    "necesito ayuda",
    "necesito un médico",
    "necesito que me ayuden",
    "no estoy bien",
    "no me encuentro bien",
    "estoy mal",
)
FRASES_AYUDA_NO = (
    "no necesito ayuda",
    "no necesito que me ayuden",
    "no necesito nada",
    "no hace falta",
)


def salida(
    protocolo: str,
    codigo: str,
    escalado: Escalado,
    cierre: Cierre,
    *,
    validacion_humana: bool = False,
) -> Salida:
    """Salida con el texto del familiar `<protocolo>_<codigo>` si hay escalado.

    Pide emergencias («si procede») exactamente cuando pide validación humana.
    """
    return Salida(
        codigo=codigo,
        escalado=escalado,
        validacion_humana=validacion_humana,
        emergencias_si_procede=validacion_humana,
        cierre_tu=cierre.tu,
        cierre_usted=cierre.usted,
        codigo_texto_familiar=(
            None if escalado is Escalado.NONE else f"{protocolo}_{codigo}"
        ),
    )
