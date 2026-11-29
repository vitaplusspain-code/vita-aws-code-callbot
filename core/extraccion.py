"""Salida del modelo de extracción y su validación determinista.

El modelo propone, el código dispone: una observación solo vale si su indicador
está en el catálogo, su valor es admisible y su `verbatim` es una frase literal
(normalizada) de lo que dijo la persona mayor. Lo que no cumple se descarta con
un aviso en el log (sin el texto) y no tumba el resto.
"""

import logging
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from core.errores import SalidaExtractorInvalida
from core.normalizar import normalizar
from core.transcripcion import Transcripcion

__all__ = [
    "LONGITUD_MAXIMA_RESUMEN",
    "LONGITUD_MAXIMA_TEXTO",
    "MAXIMO_TEMAS",
    "TIPOS_ADMITIDOS",
    "Indicador",
    "ObservacionExtraida",
    "ResultadoExtraccion",
    "esquema_salida",
    "validar_salida",
]

logger = logging.getLogger(__name__)

# Tipos de indicador que sabe escribir la extracción (`value_code` o
# `value_text`). Los `boolean` y `number` del catálogo no se ofrecen al modelo.
TIPO_ENUM = "enum"
TIPO_TEXTO = "text"
TIPOS_ADMITIDOS = (TIPO_ENUM, TIPO_TEXTO)

LONGITUD_MAXIMA_RESUMEN = 4000  # CHECK de `callbot_checkin.summary`
LONGITUD_MAXIMA_TEXTO = 1000  # CHECK de `value_text` y `verbatim`
LONGITUD_MAXIMA_TEMA = 200
MAXIMO_TEMAS = 5


@dataclass(frozen=True)
class Indicador:
    """Una fila del catálogo `callbot_indicator`."""

    code: str
    description: str
    value_type: str
    allowed_values: tuple[str, ...] = ()


@dataclass(frozen=True)
class ObservacionExtraida:
    """Observación ya validada, lista para `callbot_observation`."""

    indicator_code: str
    value_code: str | None
    value_text: str | None = field(repr=False)
    verbatim: str = field(repr=False)


@dataclass(frozen=True)
class ResultadoExtraccion:
    """Lo aprovechable de la salida del modelo."""

    observaciones: tuple[ObservacionExtraida, ...]
    resumen: str = field(repr=False)
    explicacion: str = field(repr=False)
    temas_seguimiento: tuple[str, ...] = field(repr=False)
    descartadas: int = 0


def esquema_salida(catalogo: tuple[Indicador, ...]) -> dict[str, Any]:
    """JSON schema de la salida; los códigos posibles son los del catálogo."""
    observacion = {
        "type": "object",
        "properties": {
            "indicator_code": {
                "type": "string",
                "enum": [i.code for i in catalogo],
            },
            "valor": {"type": "string"},
            "verbatim": {"type": "string"},
        },
        "required": ["indicator_code", "valor", "verbatim"],
    }
    return {
        "type": "object",
        "properties": {
            "observaciones": {"type": "array", "items": observacion},
            "resumen": {"type": "string"},
            "explicacion": {"type": "string"},
            "temas_seguimiento": {"type": "array", "items": {"type": "string"}},
        },
        "required": ["observaciones", "resumen"],
    }


def _texto_opcional(salida: Mapping[str, Any], clave: str) -> str:
    valor = salida.get(clave, "")
    if not isinstance(valor, str):
        raise SalidaExtractorInvalida("Salida del extractor con forma inesperada.")
    return valor.strip()


def _temas(salida: Mapping[str, Any]) -> tuple[str, ...]:
    crudos = salida.get("temas_seguimiento", [])
    if not isinstance(crudos, list):
        raise SalidaExtractorInvalida("Salida del extractor con forma inesperada.")
    temas: list[str] = []
    for crudo in crudos:
        tema = crudo.strip()[:LONGITUD_MAXIMA_TEMA] if isinstance(crudo, str) else ""
        if tema and tema not in temas:
            temas.append(tema)
    return tuple(temas[:MAXIMO_TEMAS])


def _descartar(motivo: str, codigo: str | None = None) -> None:
    """Deja constancia sin el texto: solo el motivo y un código del catálogo."""
    logger.warning(
        "extraccion_descartada", extra={"motivo": motivo, "indicador": codigo}
    )


def _dicho_por_el_mayor(verbatim: str, transcripcion: Transcripcion) -> bool:
    """El verbatim (normalizado, por palabras) está dentro de un turno del mayor."""
    buscado = normalizar(verbatim)
    if not buscado:
        return False
    return any(
        f" {buscado} " in f" {normalizar(frase)} "
        for frase in transcripcion.frases_mayor()
    )


def _valor(indicador: Indicador, valor: str) -> tuple[str | None, str | None] | None:
    """(`value_code`, `value_text`) admisibles, o `None` si no vale."""
    valor = valor.strip()
    if indicador.value_type == TIPO_ENUM:
        for permitido in indicador.allowed_values:
            if permitido.lower() == valor.lower():
                return permitido, None
        return None
    if valor and len(valor) <= LONGITUD_MAXIMA_TEXTO:
        return None, valor
    return None


def _validar_observacion(
    bruta: object, catalogo: Mapping[str, Indicador], transcripcion: Transcripcion
) -> ObservacionExtraida | None:
    if not isinstance(bruta, Mapping):
        _descartar("forma_invalida")
        return None
    codigo, valor, verbatim = (bruta.get(k) for k in _CLAVES_OBSERVACION)
    if not all(isinstance(x, str) for x in (codigo, valor, verbatim)):
        _descartar("forma_invalida")
        return None
    indicador = catalogo.get(codigo)  # type: ignore[arg-type]
    if indicador is None:
        _descartar("indicador_desconocido")
        return None
    if len(verbatim) > LONGITUD_MAXIMA_TEXTO or not _dicho_por_el_mayor(
        verbatim, transcripcion
    ):
        _descartar("verbatim_no_literal", indicador.code)
        return None
    admitido = _valor(indicador, valor)  # type: ignore[arg-type]
    if admitido is None:
        _descartar("valor_no_admitido", indicador.code)
        return None
    return ObservacionExtraida(
        indicador.code,
        admitido[0],
        admitido[1],
        verbatim.strip(),  # type: ignore[union-attr]
    )


_CLAVES_OBSERVACION = ("indicator_code", "valor", "verbatim")


def validar_salida(
    salida: object, catalogo: tuple[Indicador, ...], transcripcion: Transcripcion
) -> ResultadoExtraccion:
    """Valida la salida del modelo contra el catálogo y la transcripción.

    Lanza `SalidaExtractorInvalida` solo si no tiene la forma mínima (un objeto
    con `observaciones` como lista y textos donde toca). Los fallos de cada
    observación se descartan y se cuentan en `descartadas`.
    """
    if not isinstance(salida, Mapping) or not isinstance(
        salida.get("observaciones"), list
    ):
        raise SalidaExtractorInvalida("Salida del extractor con forma inesperada.")
    resumen = _texto_opcional(salida, "resumen")[:LONGITUD_MAXIMA_RESUMEN]
    explicacion = _texto_opcional(salida, "explicacion")
    temas = _temas(salida)
    por_codigo = {i.code: i for i in catalogo}
    validas: dict[str, ObservacionExtraida] = {}
    descartadas = 0
    for bruta in salida["observaciones"]:
        observacion = _validar_observacion(bruta, por_codigo, transcripcion)
        if observacion is None:
            descartadas += 1
        elif observacion.indicator_code in validas:
            _descartar("indicador_repetido", observacion.indicator_code)
            descartadas += 1
        else:
            validas[observacion.indicator_code] = observacion
    return ResultadoExtraccion(
        tuple(validas.values()), resumen, explicacion, temas, descartadas
    )
