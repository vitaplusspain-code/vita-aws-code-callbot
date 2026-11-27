"""Árbol de seguimiento (decisión 51): una repregunta si contesta regular o mal."""

from datetime import date

import pytest

import core.checkin as checkin
from core.checkin import EstadoCheckin, Observacion, Turno, avanzar, iniciar
from core.checkin_guion import GUION, Paso, Pregunta, TipoRespuesta, Trato
from core.errores import EstadoInvalido
from core.interprete import InterpreteReglas
from core.motivo import detalle_motivo
from core.riesgo import TipoRiesgo

HOY = date(2026, 11, 27)
ACUSE = "Vaya, siento oír eso."
MAX_TURNOS_TODO_MAL = 8


def _conversar(
    respuestas: list[str], trato: Trato = Trato.USTED, nombre: str = "Carmen"
) -> list[Turno]:
    turno = iniciar(nombre, trato)
    turnos = [turno]
    for respuesta in respuestas:
        assert not turno.terminado, "la conversación acabó antes de lo previsto"
        turno = avanzar(turno.estado, respuesta, InterpreteReglas(), nombre, trato, HOY)
        turnos.append(turno)
    return turnos


def _codigos(turnos: list[Turno]) -> list[str]:
    return [o.indicator_code for t in turnos for o in t.observaciones]


def _obs(turnos: list[Turno], codigo: str) -> Observacion:
    return next(
        o for t in turnos for o in t.observaciones if o.indicator_code == codigo
    )


def test_guion_con_las_ramas_de_seguimiento_como_datos() -> None:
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
    animo = next(p for p in GUION if p.paso is Paso.ANIMO_MOTIVO)
    sueno = next(p for p in GUION if p.paso is Paso.SUENO_MOTIVO)
    assert animo.texto_usted == "¿Y eso? ¿Qué le pasa?"
    assert animo.texto_tu == "¿Y eso? ¿Qué te pasa?"
    assert sueno.texto_usted == "¿Y qué no le deja descansar?"
    assert sueno.texto_tu == "¿Y qué no te deja descansar?"
    assert animo.tipo is sueno.tipo is TipoRespuesta.TEXTO_LIBRE
    assert animo.seguimiento and sueno.seguimiento
    assert animo.acuse_usted == sueno.acuse_usted == ACUSE


def test_la_condicion_admite_varios_valores() -> None:
    pregunta = Pregunta(
        Paso.ANIMO_MOTIVO,
        TipoRespuesta.TEXTO_LIBRE,
        "a",
        "b",
        solo_si=("animo_hoy", frozenset({"regular", "mal"})),
    )

    assert pregunta.aplica_tras("animo_hoy", "mal")
    assert pregunta.aplica_tras("animo_hoy", "regular")
    assert not pregunta.aplica_tras("animo_hoy", "bien")
    assert not pregunta.aplica_tras("animo_hoy", None)
    assert not pregunta.aplica_tras("sueno", "mal")


@pytest.mark.parametrize("valor", ["regular", "mal"])
def test_animo_regular_o_mal_hace_una_repregunta_con_acuse(valor: str) -> None:
    turnos = _conversar([valor])

    assert turnos[-1].texto_a_decir == f"{ACUSE} ¿Y eso? ¿Qué le pasa?"
    assert turnos[-1].estado.paso is Paso.ANIMO_MOTIVO
    assert _codigos(turnos) == ["animo_hoy"]


def test_repregunta_de_animo_con_tuteo_y_se_guarda_el_motivo() -> None:
    turnos = _conversar(["regular", "me duele la rodilla"], trato=Trato.TU)

    assert turnos[1].texto_a_decir == f"{ACUSE} ¿Y eso? ¿Qué te pasa?"
    assert turnos[2].texto_a_decir.startswith("¿Y qué tal has dormido")
    assert _obs(turnos, "animo_motivo").value_text == "me duele la rodilla"


def test_regular_con_el_motivo_en_la_misma_frase_no_repregunta() -> None:
    turnos = _conversar(["regular, me duele la rodilla"])

    assert _obs(turnos, "animo_hoy").value_code == "regular"
    assert _obs(turnos, "animo_motivo").value_text == "me duele la rodilla"
    assert turnos[1].estado.paso is Paso.SUENO
    assert turnos[1].texto_a_decir.startswith(f"{ACUSE} ¿Y qué tal ha dormido")


def test_mal_sueno_con_el_motivo_en_la_misma_frase() -> None:
    turnos = _conversar(["bien", "mal, me despierto con dolor"])

    assert _obs(turnos, "sueno").value_code == "mal"
    assert _obs(turnos, "sueno_motivo").value_text == "me despierto con dolor"
    assert turnos[2].estado.paso is Paso.INCIDENTE


def test_sueno_mal_hace_la_repregunta_y_guarda_el_motivo() -> None:
    turnos = _conversar(["bien", "mal", "los ruidos de la calle"])

    assert turnos[2].texto_a_decir == f"{ACUSE} ¿Y qué no le deja descansar?"
    assert _obs(turnos, "sueno_motivo").value_text == "los ruidos de la calle"
    assert turnos[3].estado.paso is Paso.INCIDENTE


def test_todo_bien_no_repregunta_nada() -> None:
    turnos = _conversar(["bien", "he dormido bien", "no", "sí, he comido lentejas"])

    assert len(turnos) == 5
    assert not {"animo_motivo", "sueno_motivo"} & set(_codigos(turnos))
    assert ACUSE not in " ".join(t.texto_a_decir for t in turnos)


def test_todo_mal_cabe_en_ocho_turnos_del_bot() -> None:
    turnos = _conversar(
        [
            "mal",
            "me duele la rodilla",
            "mal",
            "me despierto con dolor",
            "no",
            "sí",
            "un yogur",
        ]
    )

    assert turnos[-1].terminado
    assert len(turnos) <= MAX_TURNOS_TODO_MAL
    assert {"animo_motivo", "sueno_motivo"} <= set(_codigos(turnos))


def test_como_mucho_dos_repreguntas_por_llamada(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(checkin, "_MAX_SEGUIMIENTOS", 1)

    turnos = _conversar(["mal", "me duele la rodilla", "mal", "no"])

    assert "animo_motivo" in _codigos(turnos)
    assert "sueno_motivo" not in _codigos(turnos)
    assert turnos[3].estado.paso is Paso.INCIDENTE
    assert turnos[2].estado.seguimientos == 1


def test_el_detector_de_riesgo_actua_en_la_repregunta() -> None:
    turnos = _conversar(["regular", "me duele el pecho"])

    assert turnos[-1].terminado
    assert "112" in turnos[-1].texto_a_decir
    assert turnos[-1].senal_riesgo is not None
    assert turnos[-1].senal_riesgo.kind is TipoRiesgo.CHEST_PAIN


def test_la_repregunta_de_sueno_tambien_pasa_por_el_detector() -> None:
    turnos = _conversar(["bien", "mal", "me he caído de la cama"])

    assert turnos[-1].terminado
    assert turnos[-1].senal_riesgo is not None
    assert turnos[-1].senal_riesgo.kind is TipoRiesgo.FALL


def test_silencio_en_la_repregunta_repite_una_vez_y_despues_sigue() -> None:
    turnos = _conversar(["regular", "", ""])

    assert turnos[2].texto_a_decir.startswith("Perdone, no le he entendido.")
    assert turnos[3].estado.paso is Paso.SUENO
    assert "animo_motivo" not in _codigos(turnos)


def test_con_soledad_manda_el_acuse_de_soledad() -> None:
    turnos = _conversar(["mal, mis hijos no me han llamado"])

    assert turnos[1].texto_a_decir.startswith("Gracias por contármelo. Siento que")
    assert ACUSE not in turnos[1].texto_a_decir


def test_los_seguimientos_viajan_en_los_atributos() -> None:
    estado = EstadoCheckin(Paso.SUENO, 0, False, 1)

    assert estado.a_atributos()["checkin_seguimientos"] == "1"
    assert EstadoCheckin.desde_atributos(estado.a_atributos()) == estado
    assert "checkin_seguimientos" not in EstadoCheckin(Paso.SUENO).a_atributos()


@pytest.mark.parametrize("valor", ["3", "-1", "", "x", None, 1])
def test_seguimientos_manipulados_son_estado_invalido(valor: object) -> None:
    atributos = {
        **EstadoCheckin(Paso.SUENO).a_atributos(),
        "checkin_seguimientos": valor,
    }

    with pytest.raises(EstadoInvalido):
        EstadoCheckin.desde_atributos(atributos)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("regular, me duele la rodilla", "me duele la rodilla"),
        ("Mal, me despierto con dolor", "me despierto con dolor"),
        ("me encuentro mal porque me duele la rodilla", "me duele la rodilla"),
        ("regular pero tiro para adelante", "tiro para adelante"),
        ("mal, la verdad", None),
        ("regular", None),
        ("", None),
    ],
)
def test_detalle_motivo(texto: str, esperado: str | None) -> None:
    assert detalle_motivo(texto) == esperado
