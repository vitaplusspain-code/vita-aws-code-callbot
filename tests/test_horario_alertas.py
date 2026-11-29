"""Horario nocturno de las alertas con protocolo (decisión 50)."""

from datetime import UTC, datetime, time

import pytest

from core.horario_alertas import (
    HORA_FIN_NOCHE,
    HORA_INICIO_NOCHE,
    es_noche,
    llamar_a_la_persona,
)


def _madrid(hora: int, minuto: int = 0) -> datetime:
    """Un día de invierno (UTC+1): las 12:00 de Madrid son las 11:00 UTC."""
    return datetime(2026, 11, 27, hora - 1, minuto, tzinfo=UTC)


def test_las_horas_de_la_noche_son_constantes() -> None:
    assert HORA_INICIO_NOCHE == time(21, 0)
    assert HORA_FIN_NOCHE == time(9, 0)


@pytest.mark.parametrize(
    ("hora", "minuto", "noche"),
    [
        (8, 59, True),
        (9, 0, False),
        (12, 0, False),
        (20, 59, False),
        (21, 0, True),
        (23, 59, True),
    ],
)
def test_limites_de_la_noche(hora: int, minuto: int, noche: bool) -> None:
    assert es_noche(_madrid(hora, minuto)) is noche


def test_medianoche_es_noche() -> None:
    assert es_noche(datetime(2026, 11, 26, 23, 0, tzinfo=UTC)) is True


def test_usa_la_hora_de_madrid_no_la_utc_en_verano() -> None:
    # 19:30 UTC en julio = 21:30 en Madrid (UTC+2): noche, aunque en UTC no.
    assert es_noche(datetime(2026, 7, 1, 19, 30, tzinfo=UTC)) is True
    assert es_noche(datetime(2026, 7, 1, 18, 30, tzinfo=UTC)) is False


def test_sin_zona_horaria_se_rechaza() -> None:
    with pytest.raises(ValueError, match="zona horaria"):
        es_noche(datetime(2026, 11, 27, 12, 0))


@pytest.mark.parametrize("protocolo", ["P2", "P4"])
def test_caida_y_geocerca_llaman_a_cualquier_hora(protocolo: str) -> None:
    assert llamar_a_la_persona(protocolo, _madrid(3)) is True
    assert llamar_a_la_persona(protocolo, _madrid(12)) is True


def test_inactividad_solo_llama_de_dia() -> None:
    assert llamar_a_la_persona("P3", _madrid(12)) is True
    assert llamar_a_la_persona("P3", _madrid(3)) is False
    assert llamar_a_la_persona("P3", _madrid(21)) is False
    assert llamar_a_la_persona("P3", _madrid(9)) is True


# --- inicio de la noche configurable (hotfix 1.0.1) ----------------------------


def test_el_inicio_de_la_noche_se_puede_mover() -> None:
    inicio = time(23, 0)

    assert es_noche(_madrid(22, 30), inicio) is False
    assert es_noche(_madrid(23, 0), inicio) is True
    assert es_noche(_madrid(8, 59), inicio) is True
    assert es_noche(_madrid(9, 0), inicio) is False


def test_p3_con_inicio_de_noche_movido_llama_hasta_esa_hora() -> None:
    inicio = time(23, 0)

    assert llamar_a_la_persona("P3", _madrid(22, 59), inicio) is True
    assert llamar_a_la_persona("P3", _madrid(23, 0), inicio) is False


def test_sin_inicio_de_noche_se_usa_el_de_siempre() -> None:
    assert llamar_a_la_persona("P3", _madrid(21, 0)) is False
    assert llamar_a_la_persona("P3", _madrid(20, 59)) is True
    assert es_noche(_madrid(21, 0)) is True


def test_el_inicio_de_noche_no_afecta_a_p2_ni_p4() -> None:
    for protocolo in ("P2", "P4"):
        assert llamar_a_la_persona(protocolo, _madrid(23, 30), time(23, 0)) is True
