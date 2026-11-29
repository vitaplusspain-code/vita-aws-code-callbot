from pathlib import Path

from core.riesgo import TipoRiesgo
from core.riesgo_transcripcion import senales_de_transcripcion
from core.transcripcion import (
    Rol,
    Transcripcion,
    TurnoTranscripcion,
    parsear_contact_lens,
)

FIXTURES = Path(__file__).parent / "fixtures"


def _mayor(*frases: str) -> Transcripcion:
    return Transcripcion(tuple(TurnoTranscripcion(Rol.MAYOR, f) for f in frases))


def test_detecta_el_riesgo_en_la_transcripcion_de_ejemplo() -> None:
    crudo = (FIXTURES / "transcripcion_riesgo.json").read_text(encoding="utf-8")

    senales = senales_de_transcripcion(parsear_contact_lens(crudo))

    assert [s.kind for s in senales] == [TipoRiesgo.CHEST_PAIN]
    assert "pecho" in senales[0].verbatim


def test_sin_riesgo_devuelve_vacio() -> None:
    crudo = (FIXTURES / "transcripcion_normal.json").read_text(encoding="utf-8")

    assert senales_de_transcripcion(parsear_contact_lens(crudo)) == ()


def test_lo_que_dice_la_ia_no_cuenta() -> None:
    transcripcion = Transcripcion(
        (TurnoTranscripcion(Rol.IA, "Si le duele el pecho llame al 112"),)
    )

    assert senales_de_transcripcion(transcripcion) == ()


def test_una_senal_por_tipo_la_primera_gana() -> None:
    transcripcion = _mayor("me duele el pecho", "otra vez me duele el pecho mucho")

    senales = senales_de_transcripcion(transcripcion)

    assert len(senales) == 1
    assert senales[0].verbatim == "me duele el pecho"


def test_varios_tipos_van_por_prioridad() -> None:
    transcripcion = _mayor("me he caído en el baño", "quiero morirme")

    senales = senales_de_transcripcion(transcripcion)

    assert [s.kind for s in senales] == [TipoRiesgo.SELF_HARM, TipoRiesgo.FALL]
