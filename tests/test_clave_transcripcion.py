from datetime import date

import pytest

from core.clave_transcripcion import (
    contacto_de_arn,
    contacto_de_clave,
    prefijo_de_busqueda,
)

ID = "9b1f6c1e-0a54-4d52-8f3a-2f6e7c1d4a10"
NORMAL = f"Analysis/Voice/2026/11/29/{ID}_analysis_2026-11-29T10:00:00Z.json"
IVR = f"Analysis/Voice/ivr/2026/12/11/{ID}_analysis_2026-12-11T10:00:00Z.json"
CENSURADA = (
    f"Analysis/Voice/Redacted/2026/11/29/{ID}_analysis_redacted_"
    "2026-11-29T10:00:00Z.json"
)


def test_saca_el_contacto_de_la_clave_normal() -> None:
    assert contacto_de_clave(NORMAL) == ID


def test_la_censurada_se_ignora_salvo_que_se_pida() -> None:
    assert contacto_de_clave(CENSURADA) is None
    assert contacto_de_clave(CENSURADA, censurada=True) == ID
    assert contacto_de_clave(NORMAL, censurada=True) is None


def test_el_contacto_sale_en_minusculas() -> None:
    clave = NORMAL.replace(ID, ID.upper())

    assert contacto_de_clave(clave) == ID


@pytest.mark.parametrize(
    "clave",
    [
        "",
        "Analysis/Voice/2026/11/29/no-es-uuid_analysis_2026-11-29T10:00:00Z.json",
        f"Analysis/Voice/2026/11/29/{ID}_analysis_x.json",
        f"../Analysis/Voice/2026/11/29/{ID}_analysis_2026-11-29T10:00:00Z.json",
        f"Analysis/Voice/2026/11/29/{ID}_analysis_2026-11-29T10:00:00Z.json.bak",
        f"Analysis/Chat/2026/11/29/{ID}_analysis_2026-11-29T10:00:00Z.json",
        f"Analysis/Voice/2026/11/29/x/{ID}_analysis_2026-11-29T10:00:00Z.json",
    ],
)
def test_claves_que_no_son_del_analisis_se_rechazan(clave: str) -> None:
    assert contacto_de_clave(clave) is None


def test_saca_el_contacto_del_arn() -> None:
    arn = (
        "arn:aws:connect:eu-central-1:000000000000:instance/"
        f"12345678-1234-1234-1234-123456789012/contact/{ID}"
    )

    assert contacto_de_arn(arn) == ID


@pytest.mark.parametrize(
    "arn",
    [
        "",
        "arn:aws:connect:eu-central-1:000000000000:instance/x/contact/y",
        f"arn:aws:s3:::{ID}",
        (
            "arn:aws:connect:eu-central-1:000000000000:instance/"
            f"12345678-1234-1234-1234-123456789012/contact/{ID}/otro"
        ),
    ],
)
def test_arn_invalido_devuelve_none(arn: str) -> None:
    assert contacto_de_arn(arn) is None


def test_prefijo_de_busqueda_normal_y_censurado() -> None:
    dia = date(2026, 11, 29)

    assert prefijo_de_busqueda(ID, dia) == f"Analysis/Voice/2026/11/29/{ID}_analysis_"
    assert prefijo_de_busqueda(ID, dia, censurada=True) == (
        f"Analysis/Voice/Redacted/2026/11/29/{ID}_analysis_redacted_"
    )


def test_acepta_la_clave_de_la_ruta_ivr() -> None:
    assert contacto_de_clave(IVR) == ID


@pytest.mark.parametrize(
    "clave",
    [
        "Analysis/Voice/ivr/2026/12/11/malo_analysis_2026-12-11T10:00:00Z.json",
        f"Analysis/Voice/ivr/Redacted/2026/12/11/{ID}_analysis_redacted_"
        "2026-12-11T10:00:00Z.json",
        f"Analysis/Voice/ivr/ivr/2026/12/11/{ID}_analysis_2026-12-11T10:00:00Z.json",
        f"Analysis/Voice/ivr/2026/12/11/{ID}_analysis_x.json",
    ],
)
def test_claves_ivr_invalidas_se_rechazan(clave: str) -> None:
    assert contacto_de_clave(clave) is None
    assert contacto_de_clave(clave, censurada=True) is None


def test_la_ivr_no_vale_como_censurada() -> None:
    assert contacto_de_clave(IVR, censurada=True) is None


def test_prefijo_de_busqueda_ivr() -> None:
    dia = date(2026, 12, 11)

    assert prefijo_de_busqueda(ID, dia, ivr=True) == (
        f"Analysis/Voice/ivr/2026/12/11/{ID}_analysis_"
    )


def test_prefijo_censurada_e_ivr_a_la_vez_no_se_inventa() -> None:
    with pytest.raises(ValueError):
        prefijo_de_busqueda(ID, date(2026, 12, 11), censurada=True, ivr=True)
