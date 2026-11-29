"""Conversaciones completas del guion `checkin-v2` (protocolo P7)."""

from dataclasses import dataclass
from datetime import date, timedelta

from core.actividad import ACTIVIDADES
from core.checkin import EstadoCheckin, Observacion, Turno, avanzar, iniciar
from core.checkin_guion import GUION, Paso, Trato
from core.interprete import InterpreteReglas
from core.riesgo import TipoRiesgo

HOY = date(2026, 11, 27)
MAX_TURNOS_NORMAL = 6
PASEO_USTED = next(a for a in ACTIVIDADES if a.codigo == "paseo").texto(Trato.USTED)
DESPEDIDA = "Muchas gracias, Carmen. Que tenga un buen día. Hasta mañana."


@dataclass
class Conversacion:
    turnos: list[Turno]

    @property
    def dicho(self) -> list[str]:
        return [t.texto_a_decir for t in self.turnos]

    @property
    def observaciones(self) -> dict[str, Observacion]:
        return {o.indicator_code: o for t in self.turnos for o in t.observaciones}

    @property
    def senales(self) -> list[TipoRiesgo]:
        return [t.senal_riesgo.kind for t in self.turnos if t.senal_riesgo]

    @property
    def final(self) -> str:
        return self.turnos[-1].texto_a_decir


def _conversar(
    respuestas: list[str],
    trato: Trato = Trato.USTED,
    fecha: date = HOY,
    nombre: str = "Carmen",
) -> Conversacion:
    turno = iniciar(nombre, trato)
    turnos = [turno]
    for respuesta in respuestas:
        assert not turno.terminado, "la conversación acabó antes de lo previsto"
        turno = avanzar(
            turno.estado, respuesta, InterpreteReglas(), nombre, trato, fecha
        )
        turnos.append(turno)
    return Conversacion(turnos)


def test_orden_del_guion() -> None:
    assert [p.paso for p in GUION] == [
        Paso.ANIMO_HOY,
        Paso.ANIMO_MOTIVO,
        Paso.SUENO,
        Paso.SUENO_MOTIVO,
        Paso.INCIDENTE,
        Paso.QUE_INCIDENTE,
        Paso.COMIDA,
        Paso.QUE_COMIDO,
    ]


def test_todo_bien_con_plato_dicho_en_cinco_turnos_del_bot() -> None:
    conv = _conversar(
        ["bien", "he dormido bien", "no, nada", "sí, he comido lentejas, hija"]
    )

    assert conv.turnos[-1].terminado
    assert len(conv.turnos) == 5 <= MAX_TURNOS_NORMAL
    assert conv.dicho[1] == "¿Y qué tal ha dormido últimamente? ¿Ha descansado bien?"
    assert conv.dicho[2] == (
        "¿Ha tenido algún susto, alguna caída o necesita ayuda con algo?"
    )
    assert conv.dicho[3] == "¿Ha comido hoy?"
    assert conv.final.endswith(DESPEDIDA)
    assert conv.final.startswith("Si ")
    obs = conv.observaciones
    assert obs["animo_hoy"].value_code == "bien"
    assert obs["sueno"].value_code == "bien"
    assert obs["incidente"].value_code == "no"
    assert obs["que_ha_comido"].value_text == "lentejas"
    assert "incidente_detalle" not in obs
    assert "soledad" not in obs
    assert conv.senales == []


def test_todo_bien_preguntando_que_ha_comido_es_el_maximo_normal() -> None:
    conv = _conversar(["bien", "bien", "no", "sí", "un yogur"])

    assert conv.turnos[-1].terminado
    assert len(conv.turnos) == MAX_TURNOS_NORMAL


def test_todo_bien_con_tuteo() -> None:
    conv = _conversar(
        ["bien", "he descansado bien", "no, todo bien", "no he comido"],
        trato=Trato.TU,
        nombre="Luis",
    )

    assert conv.dicho[1] == "¿Y qué tal has dormido últimamente? ¿Has descansado bien?"
    assert conv.dicho[2] == (
        "¿Has tenido algún susto, alguna caída o necesitas ayuda con algo?"
    )
    assert conv.final.endswith("Que tengas un buen día. Hasta mañana.")
    assert "Si te " in conv.final


def test_duerme_mal_y_soledad_sin_urgencia_ni_paseo() -> None:
    conv = _conversar(
        [
            "regular",
            "me duele la rodilla",
            "he dormido fatal, y no viene nadie",
            "no",
            "sí, muy poquito",
            "un yogur, hija",
        ]
    )

    obs = conv.observaciones
    assert obs["sueno"].value_code == "mal"
    assert obs["soledad"].value_code == "si"
    assert obs["comida_cantidad"].value_code == "poco"
    assert obs["que_ha_comido"].value_text == "yogur"
    assert conv.senales == []
    assert "112" not in " ".join(conv.dicho)
    assert conv.turnos[-1].terminado
    assert PASEO_USTED not in conv.final


def test_sin_paseo_si_duerme_mal_en_cualquier_fecha() -> None:
    for dia in range(60):
        fecha = HOY + timedelta(days=dia)
        conv = _conversar(["bien", "mal", "el ruido", "no", "no"], fecha=fecha)
        assert PASEO_USTED not in conv.final


def test_con_buen_dia_el_paseo_se_propone_alguna_vez() -> None:
    finales = [
        _conversar(["bien", "bien", "no", "no"], fecha=HOY + timedelta(days=d)).final
        for d in range(60)
    ]

    assert any(PASEO_USTED in f for f in finales)


def test_caida_leve_sin_urgencia_registra_needs_help_y_sigue() -> None:
    conv = _conversar(
        [
            "bien",
            "bien",
            "sí, me he golpeado el brazo con la puerta",
            "sí, he comido pollo",
        ]
    )

    obs = conv.observaciones
    assert obs["incidente"].value_code == "si"
    assert (
        obs["incidente_detalle"].value_text == "me he golpeado el brazo con la puerta"
    )
    assert conv.senales == [TipoRiesgo.NEEDS_HELP]
    assert conv.dicho[3] == "Gracias por contármelo. ¿Ha comido hoy?"
    assert conv.turnos[-1].terminado
    assert PASEO_USTED not in conv.final


def test_incidente_con_repregunta_corta() -> None:
    conv = _conversar(["bien", "bien", "sí", "se me ha caído la olla"])

    assert conv.dicho[3] == "¿Qué ha pasado?"
    assert conv.dicho[4] == "Gracias por contármelo. ¿Ha comido hoy?"
    assert conv.observaciones["incidente_detalle"].value_text == (
        "se me ha caído la olla"
    )
    assert conv.senales == [TipoRiesgo.NEEDS_HELP]


def test_susto_sin_ayuda_ni_caida_no_es_senal() -> None:
    conv = _conversar(["bien", "bien", "sí", "un susto con el gas"])

    assert conv.observaciones["incidente_detalle"].value_text == "un susto con el gas"
    assert conv.senales == []


def test_caida_real_en_el_incidente_manda_el_112_y_cierra() -> None:
    conv = _conversar(["bien", "bien", "sí, me he caído en el baño"])

    assert conv.turnos[-1].terminado
    assert "112" in conv.final
    assert conv.senales == [TipoRiesgo.FALL]


def test_autolesion_en_sueno_da_024() -> None:
    conv = _conversar(["bien", "no quiero seguir viviendo"])

    assert "024" in conv.final
    assert conv.senales == [TipoRiesgo.SELF_HARM]


def test_la_marca_sin_paseo_viaja_en_los_atributos() -> None:
    estado = _conversar(["mal"]).turnos[-1].estado

    assert estado.sin_paseo
    assert EstadoCheckin.desde_atributos(estado.a_atributos()) == estado


def test_sin_fecha_no_se_propone_actividad() -> None:
    turno = avanzar(
        EstadoCheckin(Paso.QUE_COMIDO),
        "sopa",
        InterpreteReglas(),
        "Carmen",
        Trato.USTED,
    )

    assert turno.texto_a_decir == DESPEDIDA
