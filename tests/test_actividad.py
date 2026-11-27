from datetime import date, timedelta

import pytest

from core.actividad import ACTIVIDADES, Actividad, elegir_actividad
from core.checkin_guion import Trato

HOY = date(2026, 11, 27)


def test_hay_entre_cuatro_y_seis_actividades_con_ambos_tratos() -> None:
    assert 4 <= len(ACTIVIDADES) <= 6
    for actividad in ACTIVIDADES:
        assert actividad.texto(Trato.USTED) != actividad.texto(Trato.TU)
        assert actividad.texto(Trato.USTED).endswith(".")


def test_es_determinista_por_persona_y_fecha() -> None:
    assert elegir_actividad("Carmen", HOY) == elegir_actividad("Carmen", HOY)
    assert elegir_actividad("Carmen", HOY) == elegir_actividad(" carmen ", HOY)


def test_varia_con_la_fecha_y_con_la_persona() -> None:
    por_dia = {elegir_actividad("Carmen", HOY + timedelta(days=n)) for n in range(30)}
    por_persona = {elegir_actividad(n, HOY) for n in ("Ana", "Luis", "Pepa", "Juan")}

    assert len(por_dia) == len(ACTIVIDADES)
    assert len(por_persona) > 1


def test_evitar_esfuerzo_nunca_propone_paseo() -> None:
    for dia in range(200):
        fecha = HOY + timedelta(days=dia)
        assert elegir_actividad("Carmen", fecha, evitar_esfuerzo=True).codigo != "paseo"


def test_sin_filtro_el_paseo_sale_alguna_vez() -> None:
    codigos = {
        elegir_actividad("Carmen", HOY + timedelta(days=n)).codigo for n in range(60)
    }

    assert "paseo" in codigos


def test_las_aficiones_tienen_prioridad() -> None:
    cartas = Actividad("cartas", "Jugar a las cartas.", "Jugar a las cartas.")

    assert elegir_actividad("Carmen", HOY, aficiones=(cartas,)) == cartas


def test_si_el_filtro_descarta_las_aficiones_se_usan_las_genericas() -> None:
    correr = Actividad("correr", "Correr.", "Correr.", exige_estar_bien=True)

    elegida = elegir_actividad("Carmen", HOY, evitar_esfuerzo=True, aficiones=(correr,))

    assert elegida in ACTIVIDADES
    assert not elegida.exige_estar_bien


def test_sin_actividades_posibles_falla() -> None:
    import core.actividad as modulo

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(modulo, "ACTIVIDADES", ())
        with pytest.raises(ValueError):
            modulo.elegir_actividad("Carmen", HOY)
