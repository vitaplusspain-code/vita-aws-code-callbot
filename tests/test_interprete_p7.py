"""Intérprete de las preguntas de sueño e incidentes (protocolo P7)."""

import pytest

from core.checkin_guion import GUION, TipoRespuesta, Trato
from core.interprete import InterpreteReglas

_PREGUNTAS = {p.tipo: p for p in GUION}


def _interpretar(tipo: TipoRespuesta, texto: str) -> str | None:
    return InterpreteReglas().interpretar(_PREGUNTAS[tipo], texto, Trato.USTED)


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("he dormido bien", "bien"),
        ("he descansado bien, gracias", "bien"),
        ("como un tronco", "bien"),
        ("de un tirón", "bien"),
        ("no me puedo quejar", "bien"),
        ("más o menos", "regular"),
        ("regular, me despierto varias veces", "regular"),
        ("no he dormido mal", "regular"),
        ("mal", "mal"),
        ("he dormido poco", "mal"),
        ("fatal, no he pegado ojo", "mal"),
        ("no he dormido nada", "mal"),
        ("no he podido dormir", "mal"),
        ("no he dormido bien", "mal"),
        ("no he descansado", "mal"),
        ("tengo insomnio", "mal"),
        ("pues qué sé yo", None),
    ],
)
def test_interpreta_sueno(texto: str, esperado: str | None) -> None:
    assert _interpretar(TipoRespuesta.SUENO, texto) == esperado


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("no", "no"),
        ("no, nada", "no"),
        ("nada", "no"),
        ("ninguno", "no"),
        ("no he tenido ningún susto", "no"),
        ("todo bien", "no"),
        ("sí", "si"),
        ("sí, me he golpeado", "si"),
        ("claro que sí", "si"),
        ("no sé", None),
        ("", None),
    ],
)
def test_interpreta_incidente(texto: str, esperado: str | None) -> None:
    assert _interpretar(TipoRespuesta.INCIDENTE, texto) == esperado


@pytest.mark.parametrize("tipo", list(TipoRespuesta))
def test_interpretar_tipo_conoce_todos_los_tipos_de_respuesta(
    tipo: TipoRespuesta,
) -> None:
    # Arrange
    interprete = InterpreteReglas()

    # Act
    valor = interprete.interpretar_tipo(tipo, "bien", Trato.TU)

    # Assert: ningún tipo cae en «tipo de respuesta desconocido».
    assert valor is None or isinstance(valor, str)
