"""Validación del árbol de un protocolo; se ejecuta al importarlo."""

from core.conversacion_comun import TipoRespuesta
from core.errores import ProtocoloInvalido
from core.protocolos.modelo import Escalado, Nodo, Protocolo, Salida
from core.riesgo import TipoRiesgo

__all__ = ["MAX_PREGUNTAS_POR_CAMINO", "validar"]

MAX_PREGUNTAS_POR_CAMINO = 4
_VALORES: dict[TipoRespuesta, frozenset[str]] = {
    TipoRespuesta.SI_NO: frozenset({"si", "no"}),
    TipoRespuesta.ANIMO: frozenset({"bien", "regular", "mal"}),
}
_ABSORBIBLES = frozenset({TipoRiesgo.FALL, TipoRiesgo.OTHER})


def _falla(protocolo: Protocolo, motivo: str) -> ProtocoloInvalido:
    return ProtocoloInvalido(f"Protocolo {protocolo.codigo}: {motivo}")


def _ids_unicos(protocolo: Protocolo) -> None:
    ids = [n.id for n in protocolo.nodos] + [s.codigo for s in protocolo.salidas]
    if len(set(ids)) != len(ids):
        raise _falla(protocolo, "id o código repetido")
    if not protocolo.tiene_nodo(protocolo.inicial):
        raise _falla(protocolo, "nodo inicial inexistente")


def _destinos(nodo: Nodo) -> tuple[str, ...]:
    return (*nodo.transiciones.values(), nodo.si_no_entiende)


def _nodo_correcto(protocolo: Protocolo, nodo: Nodo) -> None:
    if nodo.tipo not in _VALORES:
        raise _falla(protocolo, f"tipo no admitido en {nodo.id}")
    if set(nodo.transiciones) != _VALORES[nodo.tipo]:
        raise _falla(protocolo, f"transiciones incompletas en {nodo.id}")
    if not nodo.texto_tu.strip() or not nodo.texto_usted.strip():
        raise _falla(protocolo, f"texto vacío en {nodo.id}")
    if not nodo.riesgos_absorbidos <= _ABSORBIBLES:
        raise _falla(protocolo, f"riesgo grave absorbido en {nodo.id}")
    for destino in _destinos(nodo):
        if not protocolo.tiene_nodo(destino) and not protocolo.tiene_salida(destino):
            raise _falla(protocolo, f"destino inexistente en {nodo.id}")


def _salida_correcta(protocolo: Protocolo) -> None:
    for salida in protocolo.salidas:
        cierres = (salida.cierre_tu, salida.cierre_usted)
        if not all(c.strip() for c in cierres):
            raise _falla(protocolo, f"cierre vacío en {salida.codigo}")
        if salida.escalado is not Escalado.NONE and not salida.codigo_texto_familiar:
            raise _falla(protocolo, f"{salida.codigo} sin texto para el familiar")
        urgente = salida.escalado is Escalado.FAMILY_URGENT
        if urgente and not all("112" in c for c in cierres):
            raise _falla(protocolo, f"{salida.codigo} urgente sin el 112")


def _pide_validacion(salida: Salida) -> bool:
    return salida.validacion_humana and salida.emergencias_si_procede


def _salidas_de_emergencia(protocolo: Protocolo) -> None:
    for etiqueta, codigo in (
        ("riesgo", protocolo.salida_riesgo),
        ("error", protocolo.salida_error),
    ):
        urgente = (
            protocolo.tiene_salida(codigo)
            and protocolo.salida(codigo).escalado is Escalado.FAMILY_URGENT
        )
        if not urgente:
            raise _falla(protocolo, f"salida de {etiqueta} ausente o no urgente")
        if etiqueta == "riesgo" and not _pide_validacion(protocolo.salida(codigo)):
            raise _falla(protocolo, "la salida de riesgo exige validación y 112")


def _recorrido(protocolo: Protocolo) -> None:
    """Sin ciclos, todo alcanzable y como mucho N preguntas por camino."""
    profundidad: dict[str, int] = {}
    en_curso: set[str] = set()

    def preguntas(id_: str) -> int:
        if not protocolo.tiene_nodo(id_):
            return 0
        if id_ in en_curso:
            raise _falla(protocolo, f"ciclo en {id_}")
        if id_ not in profundidad:
            en_curso.add(id_)
            hijos = _destinos(protocolo.nodo(id_))
            profundidad[id_] = 1 + max(preguntas(h) for h in hijos)
            en_curso.discard(id_)
        return profundidad[id_]

    if preguntas(protocolo.inicial) > MAX_PREGUNTAS_POR_CAMINO:
        raise _falla(protocolo, "demasiadas preguntas en un camino")
    if len(profundidad) != len(protocolo.nodos):
        raise _falla(protocolo, "hay nodos no alcanzable desde el inicial")


def validar(protocolo: Protocolo) -> Protocolo:
    """Devuelve el protocolo si es coherente; si no, `ProtocoloInvalido`."""
    _ids_unicos(protocolo)
    for nodo in protocolo.nodos:
        _nodo_correcto(protocolo, nodo)
    _salida_correcta(protocolo)
    _salidas_de_emergencia(protocolo)
    _recorrido(protocolo)
    return protocolo
