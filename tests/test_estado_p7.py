"""Estado de `checkin-v2`, reloj del servicio y limitaciones conocidas."""

from datetime import date

import pytest

from core.checkin import EstadoCheckin, avanzar
from core.checkin_guion import Paso, Trato
from core.conversar import ServicioConversacion
from core.errores import EstadoInvalido
from core.interprete import InterpreteReglas
from core.puertos_checkin import DatosConversacion
from core.riesgo import TipoRiesgo
from tests.dobles_checkin import ContextoFijo

CALL_ID = "0b6c1f0e-1111-4222-8333-444455556666"
CONTACTO = "5f0a9c2e-7777-4888-9999-aaaabbbbcccc"


class _Registro:
    def guardar_turno(self, call_id: str, contacto_id: str, turno: object) -> None:
        return None


def test_sin_paseo_solo_se_serializa_si_es_verdadero() -> None:
    assert "checkin_sin_paseo" not in EstadoCheckin(Paso.SUENO).a_atributos()
    atributos = EstadoCheckin(Paso.SUENO, 0, True).a_atributos()
    assert atributos["checkin_sin_paseo"] == "1"


@pytest.mark.parametrize("valor", ["2", "", "true", None, 1])
def test_sin_paseo_manipulado_es_estado_invalido(valor: object) -> None:
    atributos = {**EstadoCheckin(Paso.SUENO).a_atributos(), "checkin_sin_paseo": valor}

    with pytest.raises(EstadoInvalido):
        EstadoCheckin.desde_atributos(atributos)  # type: ignore[arg-type]


def test_el_paso_retirado_animo_semana_ya_no_es_valido() -> None:
    atributos = {
        **EstadoCheckin(Paso.SUENO).a_atributos(),
        "checkin_paso": "animo_semana",
    }

    with pytest.raises(EstadoInvalido):
        EstadoCheckin.desde_atributos(atributos)


def test_el_servicio_pasa_la_fecha_de_su_reloj() -> None:
    contexto = ContextoFijo(DatosConversacion(nombre="Carmen", trato=Trato.USTED))
    servicio = ServicioConversacion(
        contexto, _Registro(), InterpreteReglas(), hoy=lambda: date(2026, 11, 27)
    )
    atributos = EstadoCheckin(Paso.QUE_COMIDO).a_atributos()

    turno = servicio.responder(CALL_ID, CONTACTO, atributos, "lentejas")

    assert turno.terminado
    assert turno.texto_a_decir.startswith("Si ")
    assert turno.texto_a_decir.endswith("Hasta mañana.")


def _en_incidente(texto: str, paso: Paso = Paso.INCIDENTE):  # noqa: ANN202
    return avanzar(
        EstadoCheckin(paso), texto, InterpreteReglas(), "Carmen", Trato.USTED
    )


@pytest.mark.parametrize(
    ("texto", "tipo"),
    [
        ("no necesito ayuda, me he caído", TipoRiesgo.FALL),
        ("no me he caído pero me duele el pecho", TipoRiesgo.CHEST_PAIN),
        ("no me he caído, socorro", TipoRiesgo.OTHER),
        ("no necesito ayuda pero no puedo respirar", TipoRiesgo.BREATHING),
        ("sí, me he caído", TipoRiesgo.FALL),
        ("me caí ayer", TipoRiesgo.FALL),
    ],
)
def test_en_incidente_lo_que_queda_tras_la_negacion_sigue_saltando(
    texto: str, tipo: TipoRiesgo
) -> None:
    turno = _en_incidente(texto)

    assert turno.terminado
    assert "112" in turno.texto_a_decir
    assert turno.senal_riesgo is not None
    assert turno.senal_riesgo.kind is tipo


@pytest.mark.parametrize(
    "texto",
    [
        "No, no necesito ayuda",
        "No, no me he caído",
        "Ninguna caída, todo bien",
        "No he tenido ninguna caída ni ningún susto",
        "no me hace falta ayuda",
        "no necesito nada",
        "no me caí",
        "no me he caído ni nada",
        "ni caídas ni sustos, no",
    ],
)
def test_en_incidente_la_negacion_exacta_no_salta_y_es_incidente_no(
    texto: str,
) -> None:
    turno = _en_incidente(texto)

    assert turno.senal_riesgo is None
    assert not turno.terminado
    assert turno.estado.paso is Paso.COMIDA
    assert [(o.indicator_code, o.value_code) for o in turno.observaciones] == [
        ("incidente", "no")
    ]


@pytest.mark.parametrize("paso", [Paso.SUENO, Paso.ANIMO_HOY, Paso.COMIDA])
def test_limitacion_conocida_fuera_del_incidente_ayuda_sigue_disparando_el_112(
    paso: Paso,
) -> None:
    """El detector no entiende negaciones: solo el paso `incidente` las filtra."""
    turno = _en_incidente("no, no necesito ayuda", paso)

    assert turno.terminado
    assert "112" in turno.texto_a_decir
