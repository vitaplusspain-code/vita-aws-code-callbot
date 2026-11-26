"""Las tres personas de la demo (todas inventadas; los móviles no están aquí).

Cada opción del desplegable es una persona mayor ficticia (la que recibe la
llamada de compañía, hito 2) y un familiar ficticio suyo (el que recibe el aviso
urgente, hito 1; el aviso se abre sobre la persona mayor). El uuid coincide con
el de `datos-demo.sql`. El móvil de
cada opción es el de quien hace la demo y vive solo en la base de datos.
"""

from dataclasses import dataclass

__all__ = ["PERSONAS", "Persona", "persona_por_etiqueta"]


@dataclass(frozen=True)
class Persona:
    """Una opción del desplegable: quién coge el teléfono en la demo."""

    etiqueta: str
    mayor_id: str
    nombre_mayor: str
    nombre_familiar: str


PERSONAS: tuple[Persona, ...] = (
    Persona(
        etiqueta="Francisco",
        mayor_id="d3e00000-0000-4000-8000-000000000011",
        nombre_mayor="Carmen",
        nombre_familiar="Marta",
    ),
    Persona(
        etiqueta="Tomás",
        mayor_id="d3e00000-0000-4000-8000-000000000012",
        nombre_mayor="Antonio",
        nombre_familiar="Luis",
    ),
    Persona(
        etiqueta="Jaime",
        mayor_id="d3e00000-0000-4000-8000-000000000013",
        nombre_mayor="Remedios",
        nombre_familiar="Pilar",
    ),
)


def persona_por_etiqueta(etiqueta: str) -> Persona:
    """Devuelve la persona con esa etiqueta; `KeyError` si no existe."""
    for persona in PERSONAS:
        if persona.etiqueta == etiqueta:
            return persona
    raise KeyError(etiqueta)
