"""Las cuatro opciones de la demo (los móviles no están aquí).

Cada opción del desplegable es una persona mayor inventada (la que recibe la
llamada de compañía, hito 2) y su familiar, que es una de las personas reales
que hacen la demo (el que recibe el aviso urgente, hito 1; el aviso se abre
sobre la persona mayor). El uuid coincide con el de `datos-demo.sql`. El móvil
de cada opción es el de quien hace la demo y vive solo en la base de datos.
"""

from dataclasses import dataclass

__all__ = ["PERSONAS", "Ficha", "Persona", "fichas_de", "persona_por_etiqueta"]

ICONO_FAMILIAR = "🧑"
PAPEL_MAYOR = "Persona mayor · recibe la llamada de compañía (hito 2)"
PAPEL_FAMILIAR = "Familiar · recibe el aviso urgente (hito 1)"


@dataclass(frozen=True)
class Persona:
    """Una opción del desplegable: quién coge el teléfono en la demo."""

    etiqueta: str
    mayor_id: str
    nombre_mayor: str
    nombre_familiar: str
    icono_mayor: str


PERSONAS: tuple[Persona, ...] = (
    Persona(
        etiqueta="Fran",
        mayor_id="d3e00000-0000-4000-8000-000000000011",
        nombre_mayor="Carmen",
        nombre_familiar="Gabriela",
        icono_mayor="👵",
    ),
    Persona(
        etiqueta="Tomás",
        mayor_id="d3e00000-0000-4000-8000-000000000012",
        nombre_mayor="Antonio",
        nombre_familiar="Gabriela",
        icono_mayor="👴",
    ),
    Persona(
        etiqueta="Jaime",
        mayor_id="d3e00000-0000-4000-8000-000000000013",
        nombre_mayor="Remedios",
        nombre_familiar="Gabriela",
        icono_mayor="👵",
    ),
    Persona(
        etiqueta="Gabriela",
        mayor_id="d3e00000-0000-4000-8000-000000000014",
        nombre_mayor="Dolores",
        nombre_familiar="Gabriela",
        icono_mayor="👵",
    ),
)


def persona_por_etiqueta(etiqueta: str) -> Persona:
    """Devuelve la persona con esa etiqueta; `KeyError` si no existe."""
    for persona in PERSONAS:
        if persona.etiqueta == etiqueta:
            return persona
    raise KeyError(etiqueta)


@dataclass(frozen=True)
class Ficha:
    """Lo que se pinta en una ficha: icono, nombre y papel en la demo."""

    icono: str
    nombre: str
    papel: str


def fichas_de(persona: Persona) -> tuple[Ficha, Ficha]:
    """Fichas de la persona mayor y de su familiar, en ese orden."""
    return (
        Ficha(persona.icono_mayor, persona.nombre_mayor, PAPEL_MAYOR),
        Ficha(ICONO_FAMILIAR, persona.nombre_familiar, PAPEL_FAMILIAR),
    )
