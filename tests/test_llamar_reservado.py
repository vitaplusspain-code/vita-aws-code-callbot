"""`llamar_reservado`: la llamada ya reservada, común al lanzador y a /pruebas."""

import pytest

from core.errores import ErrorBaseDatos, ErrorConnect
from core.lanzador import ResultadoLlamada, llamar_reservado
from tests.dobles_lanzador import CanalCheckinFalso, RepositorioDiarioFalso

CALL_ID = "44444444-4444-4444-4444-444444444444"
DESTINO = "+34611111111"


def test_llamada_correcta_registra_el_contacto() -> None:
    repo, canal = RepositorioDiarioFalso(), CanalCheckinFalso()

    resultado = llamar_reservado(repo, canal, DESTINO, CALL_ID)

    assert resultado is ResultadoLlamada.LLAMADA
    assert canal.llamadas == [(DESTINO, CALL_ID)]
    assert repo.contactos == [(CALL_ID, "contacto-1")]
    assert repo.fallos == []


def test_si_no_se_guarda_el_contacto_la_llamada_salio_igual() -> None:
    repo = RepositorioDiarioFalso(error_al_registrar_contacto=ErrorBaseDatos("x"))

    resultado = llamar_reservado(repo, CanalCheckinFalso(), DESTINO, CALL_ID)

    assert resultado is ResultadoLlamada.LLAMADA_SIN_REGISTRO


def test_fallo_del_canal_marca_la_fila_como_fallida() -> None:
    repo = RepositorioDiarioFalso()
    canal = CanalCheckinFalso(error=ErrorConnect("x"))

    resultado = llamar_reservado(repo, canal, DESTINO, CALL_ID)

    assert resultado is ResultadoLlamada.FALLO
    assert repo.fallos == [(CALL_ID, ErrorConnect.codigo)]
    assert repo.contactos == []


def test_fallo_del_canal_sin_poder_marcarlo() -> None:
    repo = RepositorioDiarioFalso(error_al_registrar_fallo=ErrorBaseDatos("x"))
    canal = CanalCheckinFalso(error=ErrorConnect("x"))

    resultado = llamar_reservado(repo, canal, DESTINO, CALL_ID)

    assert resultado is ResultadoLlamada.FALLO_SIN_REGISTRO


def test_error_inesperado_marca_la_fila_y_se_propaga() -> None:
    repo = RepositorioDiarioFalso()
    canal = CanalCheckinFalso(error=RuntimeError("boom"))

    with pytest.raises(RuntimeError):
        llamar_reservado(repo, canal, DESTINO, CALL_ID)

    assert repo.fallos == [(CALL_ID, "error_interno")]
