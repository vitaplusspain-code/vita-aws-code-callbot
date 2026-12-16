"""Modelo de un protocolo: nodos (preguntas), salidas y el protocolo entero."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from types import MappingProxyType

from core.conversacion_comun import TipoRespuesta, Trato
from core.riesgo import TipoRiesgo

__all__ = ["Escalado", "Nodo", "Protocolo", "Salida", "TipoRespuesta"]


class Escalado(StrEnum):
    """A quién hay que avisar tras la llamada a la persona."""

    NONE = "none"
    FAMILY = "family"
    FAMILY_URGENT = "family_urgent"


@dataclass(frozen=True)
class Salida:
    """Final de un protocolo: qué se dice, a quién se avisa y qué se marca.

    `cierre_*` lleva `{nombre}` (solo precedido de «, »). El texto que se dice
    al familiar no vive aquí: `codigo_texto_familiar` es la clave con la que el
    bloque de escalado lo busca; es obligatoria si hay escalado.
    """

    codigo: str
    escalado: Escalado
    validacion_humana: bool
    emergencias_si_procede: bool
    cierre_tu: str = field(repr=False)
    cierre_usted: str = field(repr=False)
    codigo_texto_familiar: str | None = None

    def cierre(self, trato: Trato) -> str:
        """Texto de cierre con el trato indicado."""
        return self.cierre_tu if trato is Trato.TU else self.cierre_usted


@dataclass(frozen=True)
class Nodo:
    """Una pregunta del árbol.

    `transiciones` va de valor (`si`/`no` o `bien`/`regular`/`mal`) a destino
    (id de nodo o código de salida). `riesgos_absorbidos` son los riesgos que
    son la respuesta esperada a esta pregunta; nunca pueden ser pecho,
    respiración ni autolesión. `frases_si`/`frases_no` son el vocabulario propio
    del nodo («me he caído»).
    """

    id: str
    indicador: str
    tipo: TipoRespuesta
    texto_tu: str = field(repr=False)
    texto_usted: str = field(repr=False)
    transiciones: Mapping[str, str]
    si_no_entiende: str
    riesgos_absorbidos: frozenset[TipoRiesgo] = frozenset()
    frases_si: tuple[str, ...] = ()
    frases_no: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        """Congela las transiciones para que no se puedan mutar."""
        object.__setattr__(
            self, "transiciones", MappingProxyType(dict(self.transiciones))
        )

    def texto(self, trato: Trato) -> str:
        """Texto de la pregunta con el trato indicado."""
        return self.texto_tu if trato is Trato.TU else self.texto_usted


@dataclass(frozen=True)
class Protocolo:
    """Árbol completo: intro, nodos, salidas y las dos salidas de emergencia.

    `proposito` es el `callbot_call.purpose` que lo activa y `version` va a
    `script_version` y al estado de sesión.
    """

    codigo: str
    proposito: str
    version: str
    intro_tu: str = field(repr=False)
    intro_usted: str = field(repr=False)
    inicial: str
    nodos: tuple[Nodo, ...]
    salidas: tuple[Salida, ...]
    salida_riesgo: str
    salida_error: str
    _nodos: Mapping[str, Nodo] = field(init=False, repr=False, compare=False)
    _salidas: Mapping[str, Salida] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        """Indexa nodos y salidas por id (el último gana; `validar` lo prohíbe)."""
        object.__setattr__(self, "_nodos", {n.id: n for n in self.nodos})
        object.__setattr__(self, "_salidas", {s.codigo: s for s in self.salidas})

    def intro(self, trato: Trato) -> str:
        """Frase de presentación del caso con el trato indicado."""
        return self.intro_tu if trato is Trato.TU else self.intro_usted

    def nodo(self, id_: str) -> Nodo:
        """Nodo por id; `KeyError` si no existe."""
        return self._nodos[id_]

    def tiene_nodo(self, id_: str) -> bool:
        """Indica si existe un nodo con ese id."""
        return id_ in self._nodos

    def salida(self, codigo: str) -> Salida:
        """Salida por código; `KeyError` si no existe."""
        return self._salidas[codigo]

    def tiene_salida(self, codigo: str) -> bool:
        """Indica si existe una salida con ese código."""
        return codigo in self._salidas
