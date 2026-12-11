from datetime import date
from typing import Any

import pytest

from core.errores import EventoInvalido
from core.evento_extraccion import (
    DIAS_DE_MARGEN,
    TIPO_EVENTO_CONTACT_LENS,
    SolicitudExtraccion,
    solicitudes_de_evento,
)

HOY = date(2026, 11, 30)
ID = "9b1f6c1e-0a54-4d52-8f3a-2f6e7c1d4a10"
CLAVE = f"Analysis/Voice/2026/11/29/{ID}_analysis_2026-11-29T10:00:00Z.json"
CLAVE_URL = CLAVE.replace(":", "%3A")
ARN = (
    "arn:aws:connect:eu-central-1:000000000000:instance/"
    f"12345678-1234-1234-1234-123456789012/contact/{ID}"
)


def _s3(*claves: str) -> dict[str, Any]:
    return {
        "Records": [
            {"eventSource": "aws:s3", "s3": {"object": {"key": c}}} for c in claves
        ]
    }


def test_notificacion_de_s3_decodifica_la_clave() -> None:
    assert solicitudes_de_evento(_s3(CLAVE_URL)) == (
        SolicitudExtraccion(ID, clave=CLAVE),
    )


def test_notificacion_con_mas_marcas_url_como_mas() -> None:
    clave = CLAVE_URL.replace("Analysis/Voice", "Analysis%2FVoice")

    assert solicitudes_de_evento(_s3(clave))[0].clave == CLAVE


def test_evento_object_created_de_eventbridge() -> None:
    evento = {"detail-type": "Object Created", "detail": {"object": {"key": CLAVE}}}

    assert solicitudes_de_evento(evento) == (SolicitudExtraccion(ID, clave=CLAVE),)


def test_regla_de_contact_lens_trae_contacto_y_dia() -> None:
    evento = {
        "source": "aws.connect",
        "detail-type": TIPO_EVENTO_CONTACT_LENS,
        "time": "2026-11-29T10:05:00Z",
        "detail": {"contactArn": ARN, "instanceArn": "arn:x"},
    }

    assert solicitudes_de_evento(evento, hoy=HOY) == (
        SolicitudExtraccion(ID, dia=date(2026, 11, 29)),
    )


def test_la_version_censurada_se_ignora_por_defecto_y_se_elige_por_config() -> None:
    censurada = (
        f"Analysis/Voice/Redacted/2026/11/29/{ID}_analysis_redacted_"
        "2026-11-29T10:00:00Z.json"
    )

    assert solicitudes_de_evento(_s3(censurada)) == ()
    assert solicitudes_de_evento(_s3(censurada), censurada=True)[0].contacto_id == ID
    assert solicitudes_de_evento(_s3(CLAVE), censurada=True) == ()


def test_varios_registros_dan_varias_solicitudes() -> None:
    otra = CLAVE.replace(ID, "11111111-2222-3333-4444-555555555555")

    assert len(solicitudes_de_evento(_s3(CLAVE, otra))) == 2


@pytest.mark.parametrize(
    "evento",
    [
        None,
        "texto",
        {},
        {"Records": [{}]},
        {"Records": [{"s3": {"object": {"key": 5}}}]},
        {"detail-type": "Otra cosa", "detail": {}},
        {"detail-type": "Object Created", "detail": {"object": {}}},
        {"detail-type": TIPO_EVENTO_CONTACT_LENS, "detail": "x"},
        {
            "detail-type": TIPO_EVENTO_CONTACT_LENS,
            "time": "2026-11-29T10:05:00Z",
            "detail": {"contactArn": "arn:malo"},
        },
        {
            "detail-type": TIPO_EVENTO_CONTACT_LENS,
            "detail": {"contactArn": ARN},
        },
        {
            "detail-type": TIPO_EVENTO_CONTACT_LENS,
            "time": "ayer",
            "detail": {"contactArn": ARN},
        },
    ],
)
def test_eventos_mal_formados_lanzan_evento_invalido(evento: object) -> None:
    with pytest.raises(EventoInvalido):
        solicitudes_de_evento(evento, hoy=HOY)


def test_una_clave_ajena_en_un_lote_se_ignora_y_el_resto_sigue(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level("WARNING")

    solicitudes = solicitudes_de_evento(_s3("otra/carpeta/fichero.json", CLAVE))

    assert solicitudes == (SolicitudExtraccion(ID, clave=CLAVE),)
    assert [r.prefijo_esperado for r in caplog.records] == [False]
    assert "fichero.json" not in caplog.text


def _lens(momento: str) -> dict[str, Any]:
    return {
        "detail-type": TIPO_EVENTO_CONTACT_LENS,
        "time": momento,
        "detail": {"contactArn": ARN},
    }


def test_la_fecha_de_contact_lens_admite_el_margen_justo() -> None:
    assert solicitudes_de_evento(_lens("2026-10-31T10:00:00Z"), hoy=HOY)[0].dia == date(
        2026, 10, 31
    )
    assert solicitudes_de_evento(_lens("2026-12-30T10:00:00Z"), hoy=HOY)[0].dia == date(
        2026, 12, 30
    )
    assert DIAS_DE_MARGEN == 30


@pytest.mark.parametrize(
    "momento", ["2026-10-30T10:00:00Z", "2026-12-31T10:00:00Z", "1999-01-01T00:00:00Z"]
)
def test_la_fecha_fuera_del_margen_es_invalida(momento: str) -> None:
    with pytest.raises(EventoInvalido):
        solicitudes_de_evento(_lens(momento), hoy=HOY)


def test_sin_hoy_usa_la_fecha_actual() -> None:
    from datetime import UTC, datetime

    ahora = datetime.now(UTC)

    assert solicitudes_de_evento(_lens(ahora.isoformat()))[0].dia == ahora.date()


def test_notificacion_de_s3_con_clave_ivr_se_acepta() -> None:
    clave = f"Analysis/Voice/ivr/2026/12/11/{ID}_analysis_2026-12-11T10:00:00Z.json"

    assert solicitudes_de_evento(_s3(clave)) == (SolicitudExtraccion(ID, clave=clave),)


def test_clave_ivr_con_uuid_malo_se_ignora() -> None:
    clave = "Analysis/Voice/ivr/2026/12/11/malo_analysis_2026-12-11T10:00:00Z.json"

    assert solicitudes_de_evento(_s3(clave)) == ()
