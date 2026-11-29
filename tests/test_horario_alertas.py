"""Horario nocturno de las alertas con protocolo (decisión 50)."""

from datetime import UTC, datetime, time, timedelta

import pytest

from core.horario_alertas import (
    HORA_FIN_NOCHE,
    HORA_INICIO_NOCHE,
    es_noche,
    llamar_a_la_persona,
)


def _madrid(hora: int, minuto: int = 0) -> datetime:
    """Un día de invierno (UTC+1): las 12:00 de Madrid son las 11:00 UTC."""
    return datetime(2026, 11, 27, tzinfo=UTC) + timedelta(
        hours=hora - 1, minutes=minuto
    )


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


def test_con_la_regla_de_noche_activa_inactividad_solo_llama_de_dia() -> None:
    assert llamar_a_la_persona("P3", _madrid(12), noche_activa=True) is True
    assert llamar_a_la_persona("P3", _madrid(3), noche_activa=True) is False
    assert llamar_a_la_persona("P3", _madrid(21), noche_activa=True) is False
    assert llamar_a_la_persona("P3", _madrid(9), noche_activa=True) is True


def test_sin_regla_de_noche_inactividad_llama_a_cualquier_hora_en_el_mvp() -> None:
    for hora in (0, 3, 8, 9, 12, 21, 23):
        assert llamar_a_la_persona("P3", _madrid(hora)) is True
        assert llamar_a_la_persona("P3", _madrid(hora), noche_activa=False) is True


# --- inicio de la noche configurable (hotfix 1.0.1) ----------------------------


def test_el_inicio_de_la_noche_se_puede_mover() -> None:
    inicio = time(23, 0)

    assert es_noche(_madrid(22, 30), inicio) is False
    assert es_noche(_madrid(23, 0), inicio) is True
    assert es_noche(_madrid(8, 59), inicio) is True
    assert es_noche(_madrid(9, 0), inicio) is False


def test_p3_con_inicio_de_noche_movido_llama_hasta_esa_hora() -> None:
    inicio = time(23, 0)

    assert llamar_a_la_persona("P3", _madrid(22, 59), inicio, noche_activa=True) is True
    assert llamar_a_la_persona("P3", _madrid(23, 0), inicio, noche_activa=True) is False


def test_sin_inicio_de_noche_se_usa_el_de_produccion() -> None:
    assert llamar_a_la_persona("P3", _madrid(21, 0), noche_activa=True) is False
    assert llamar_a_la_persona("P3", _madrid(20, 59), noche_activa=True) is True
    assert es_noche(_madrid(21, 0)) is True


# --- fin de la noche configurable (FIN_NOCHE) -----------------------------------


def test_el_fin_de_la_noche_se_puede_mover() -> None:
    inicio, fin = time(21, 0), time(7, 30)

    assert es_noche(_madrid(7, 29), inicio, fin) is True
    assert es_noche(_madrid(7, 30), inicio, fin) is False
    assert es_noche(_madrid(8, 59), inicio, fin) is False


def test_la_noche_puede_no_cruzar_la_medianoche() -> None:
    inicio, fin = time(1, 0), time(6, 0)

    assert es_noche(_madrid(0, 59), inicio, fin) is False
    assert es_noche(_madrid(1, 0), inicio, fin) is True
    assert es_noche(_madrid(5, 59), inicio, fin) is True
    assert es_noche(_madrid(6, 0), inicio, fin) is False
    assert es_noche(_madrid(23, 0), inicio, fin) is False


def test_inicio_igual_al_fin_no_es_noche_nunca() -> None:
    assert es_noche(_madrid(3), time(9, 0), time(9, 0)) is False
    assert es_noche(_madrid(12), time(9, 0), time(9, 0)) is False


def test_p3_respeta_el_fin_de_la_noche_configurado() -> None:
    args = (time(21, 0), time(7, 0))

    assert llamar_a_la_persona("P3", _madrid(6, 59), *args, noche_activa=True) is False
    assert llamar_a_la_persona("P3", _madrid(7, 0), *args, noche_activa=True) is True


def test_con_la_regla_inactiva_inicio_y_fin_no_cuentan() -> None:
    assert llamar_a_la_persona("P3", _madrid(23), time(21, 0), time(9, 0)) is True


def test_el_inicio_de_noche_no_afecta_a_p2_ni_p4() -> None:
    for protocolo in ("P2", "P4"):
        resultado = llamar_a_la_persona(
            protocolo, _madrid(23, 30), time(23, 0), noche_activa=True
        )
        assert resultado is True
