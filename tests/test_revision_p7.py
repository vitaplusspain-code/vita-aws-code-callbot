"""Fallos de la revisión de P7: cada test lleva la frase exacta."""

import logging
from datetime import UTC, date, datetime

import pytest

from core.checkin import EstadoCheckin, avanzar
from core.checkin_guion import GUION, Paso, TipoRespuesta, Trato
from core.comida import comio_poco
from core.conversar import ServicioConversacion, hoy_madrid
from core.incidente import senal_de_ayuda
from core.interprete import InterpreteReglas
from core.puertos_checkin import DatosConversacion
from core.riesgo import TipoRiesgo
from tests.dobles_checkin import ContextoFijo, RegistroQueLanza

CALL_ID = "0b6c1f0e-1111-4222-8333-444455556666"
CONTACTO = "5f0a9c2e-7777-4888-9999-aaaabbbbcccc"
_SUENO = next(p for p in GUION if p.tipo is TipoRespuesta.SUENO)


def _sueno(texto: str) -> str | None:
    return InterpreteReglas().interpretar(_SUENO, texto, Trato.USTED)


def _en(paso: Paso, texto: str):  # noqa: ANN202
    return avanzar(
        EstadoCheckin(paso), texto, InterpreteReglas(), "Carmen", Trato.USTED
    )


# 1. HIGH: las negaciones del sueño no se invierten.
@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("No muy bien", "mal"),
        ("nada bien", "mal"),
        ("no demasiado bien", "mal"),
        ("poco bien", "mal"),
        ("no, bien", "bien"),
        ("he dormido bien", "bien"),
        ("nada mal", "regular"),
    ],
)
def test_sueno_respeta_las_negaciones(texto: str, esperado: str) -> None:
    assert _sueno(texto) == esperado


# 2. MEDIUM: «mal» gana a «regular»; «ni bien ni mal» es regular.
@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("He dormido muy mal, me despierto a cada rato", "mal"),
        ("fatal, me despierto varias veces", "mal"),
        ("he dormido fatalmente, a ratos", "mal"),
        ("ni bien ni mal", "regular"),
        ("no he dormido mal, me despierto alguna vez", "regular"),
    ],
)
def test_sueno_mal_gana_a_regular(texto: str, esperado: str) -> None:
    assert _sueno(texto) == esperado


# 3. MEDIUM: needs_help también con incidente=no.
def test_incidente_no_con_peticion_de_ayuda_registra_needs_help() -> None:
    texto = "Ninguna caída pero necesito que me traigan las medicinas"

    turno = _en(Paso.INCIDENTE, texto)

    assert [(o.indicator_code, o.value_code) for o in turno.observaciones] == [
        ("incidente", "no")
    ]
    assert turno.senal_riesgo is not None
    assert turno.senal_riesgo.kind is TipoRiesgo.NEEDS_HELP
    assert not turno.terminado
    assert turno.texto_a_decir.startswith("Gracias por contármelo.")


# 6a. LOW: needs_help solo en incidente.
@pytest.mark.parametrize("paso", [Paso.COMIDA, Paso.QUE_COMIDO, Paso.SUENO])
def test_needs_help_no_salta_fuera_del_incidente(paso: Paso) -> None:
    turno = _en(paso, "sí, he comido, no puedo cocinar")

    assert turno.senal_riesgo is None


# 6b. LOW: el verbatim sale del texto original, no del recortado.
def test_el_verbatim_del_riesgo_es_el_texto_original_en_incidente() -> None:
    texto = "no necesito ayuda, me he caído"

    turno = _en(Paso.INCIDENTE, texto)

    assert turno.senal_riesgo is not None
    assert turno.senal_riesgo.verbatim == texto


# 5. Decisión 52 (RGPD flexible en el MVP): soledad y needs_help con frase, 1000.
def test_la_observacion_de_soledad_guarda_la_frase_literal() -> None:
    turno = _en(Paso.ANIMO_HOY, "mal, mi hijo Pedro no me ha llamado")

    soledad = [o for o in turno.observaciones if o.indicator_code == "soledad"]
    assert len(soledad) == 1
    assert soledad[0].value_code == "si"
    assert soledad[0].verbatim == "mal, mi hijo Pedro no me ha llamado"


def test_needs_help_recorta_la_frase_a_1000_caracteres() -> None:
    senal = senal_de_ayuda("me he golpeado " + "x" * 2000)

    assert senal is not None
    assert len(senal.verbatim) == 1000


# 4. MEDIUM: needs_help no dispara la alarma de riesgo no registrado.
def test_needs_help_no_registrado_no_da_la_alarma_de_riesgo(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    nucleo = logging.getLogger("core")
    monkeypatch.setattr(nucleo, "handlers", [])
    monkeypatch.setattr(nucleo, "propagate", True)
    servicio = ServicioConversacion(
        ContextoFijo(DatosConversacion(nombre="Marisol", trato=Trato.USTED)),
        RegistroQueLanza(),
        InterpreteReglas(),
    )
    estado = EstadoCheckin(Paso.INCIDENTE).a_atributos()

    with caplog.at_level(logging.WARNING):
        turno = servicio.responder(
            CALL_ID, CONTACTO, estado, "sí, me he golpeado el brazo con la puerta"
        )

    assert turno.senal_riesgo is not None
    assert turno.senal_riesgo.kind is TipoRiesgo.NEEDS_HELP
    assert "riesgo_no_registrado" not in caplog.text
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR][1:]


# 6c. LOW: la fecha de la actividad, en hora de Madrid.
def test_hoy_madrid_pasa_al_dia_siguiente_tras_la_medianoche_de_madrid() -> None:
    instante = datetime(2026, 11, 27, 23, 30, tzinfo=UTC)

    assert hoy_madrid(instante) == date(2026, 11, 28)
    assert hoy_madrid(datetime(2026, 7, 27, 21, 30, tzinfo=UTC)) == date(2026, 7, 27)
    assert isinstance(hoy_madrid(), date)


# 6d. LOW: «hace poco» no es comida escasa.
@pytest.mark.parametrize(
    "texto",
    ["sí, hace poco", "comí hace poquito", "he comido hace muy poco", "hace un poco"],
)
def test_hace_poco_no_es_comida_escasa(texto: str) -> None:
    assert not comio_poco(texto)


def test_poco_sigue_siendo_comida_escasa() -> None:
    assert comio_poco("sí, pero poco")


def test_hoy_madrid_sin_zona_horaria_se_toma_tal_cual() -> None:
    assert hoy_madrid(datetime(2026, 11, 27, 23, 30)) == date(2026, 11, 27)
