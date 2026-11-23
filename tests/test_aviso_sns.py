"""Extracción del id de la alerta de un mensaje de SNS (decisión 42)."""

import json
from typing import Any

import pytest

from core.aviso_sns import TAMANO_MAXIMO_MENSAJE, extraer_alert_id
from core.errores import AvisoInvalido

ALERT_ID = "0b6f1c1e-4a52-4d0e-9d6a-1f2b3c4d5e6f"
OTRO_ID = "99999999-4a52-4d0e-9d6a-1f2b3c4d5e6f"
SECRETO = "Calle Inventada 7 / +447700900123"


def _mensaje(datos: object) -> str:
    return json.dumps(datos)


@pytest.mark.parametrize(
    "datos",
    [
        {"id": ALERT_ID},
        {"alert_id": ALERT_ID},
        {"alertId": ALERT_ID},
        {"alert": {"id": ALERT_ID}},
        {"alert": {"alert_id": ALERT_ID}},
        {"detail": {"id": ALERT_ID}},
        {"detail": {"alert_id": ALERT_ID}},
        {"detail": {"alert": {"id": ALERT_ID}}},
        {"data": {"alertId": ALERT_ID}},
        {"data": {"alert": {"id": ALERT_ID}}},
        {"id": ALERT_ID, "rule_id": "sos", "caregivers": [{"id": OTRO_ID}]},
    ],
)
def test_formas_del_id_en_el_cuerpo(datos: dict[str, Any]) -> None:
    assert extraer_alert_id(_mensaje(datos), {}) == ALERT_ID


def test_id_en_mayusculas_se_normaliza() -> None:
    assert extraer_alert_id(_mensaje({"id": ALERT_ID.upper()}), {}) == ALERT_ID


@pytest.mark.parametrize("nombre", ["alert_id", "alertId"])
def test_id_en_atributo_de_mensaje(nombre: str) -> None:
    atributos = {nombre: {"Type": "String", "Value": ALERT_ID}}

    assert extraer_alert_id(_mensaje({"otra": "cosa"}), atributos) == ALERT_ID


def test_atributo_tiene_prioridad_sobre_el_cuerpo() -> None:
    atributos = {"alert_id": {"Type": "String", "Value": ALERT_ID}}

    assert extraer_alert_id(_mensaje({"id": OTRO_ID}), atributos) == ALERT_ID


def test_atributo_invalido_cae_al_cuerpo() -> None:
    atributos = {"alert_id": {"Type": "String", "Value": "no-es-uuid"}}

    assert extraer_alert_id(_mensaje({"id": ALERT_ID}), atributos) == ALERT_ID


def test_alert_id_gana_al_id_generico_del_sobre() -> None:
    datos = {"id": OTRO_ID, "detail": {"alert_id": ALERT_ID}}

    assert extraer_alert_id(_mensaje(datos), {}) == ALERT_ID


def test_id_del_objeto_alerta_gana_al_id_del_sobre() -> None:
    datos = {"id": OTRO_ID, "alert": {"id": ALERT_ID}}

    assert extraer_alert_id(_mensaje(datos), {}) == ALERT_ID


def test_no_busca_dentro_de_listas_ni_mas_hondo() -> None:
    datos = {
        "caregivers": [{"id": OTRO_ID}],
        "a": {"b": {"c": {"id": OTRO_ID}}},
        "detail": {"x": {"y": {"alert_id": OTRO_ID}}},
    }

    with pytest.raises(AvisoInvalido):
        extraer_alert_id(_mensaje(datos), {})


@pytest.mark.parametrize(
    "mensaje",
    [
        "",
        "no es json",
        "[]",
        "null",
        "42",
        '"texto"',
        "{}",
        '{"id": 123}',
        '{"id": null}',
        '{"id": "no-es-uuid"}',
        '{"id": ["' + ALERT_ID + '"]}',
        '{"id": {"x": "y"}}',
        '{"id": "' + ALERT_ID + '", "id": "' + OTRO_ID + '"}',
        None,
        123,
    ],
)
def test_mensaje_invalido_o_sin_id(mensaje: Any) -> None:
    with pytest.raises(AvisoInvalido):
        extraer_alert_id(mensaje, {})


def test_mensaje_demasiado_grande() -> None:
    relleno = "x" * TAMANO_MAXIMO_MENSAJE
    with pytest.raises(AvisoInvalido):
        extraer_alert_id(_mensaje({"id": ALERT_ID, "r": relleno}), {})


@pytest.mark.parametrize("atributos", [None, [], "texto", {"alert_id": "suelto"}])
def test_atributos_raros_se_ignoran(atributos: Any) -> None:
    assert extraer_alert_id(_mensaje({"id": ALERT_ID}), atributos) == ALERT_ID


def test_el_error_no_refleja_el_contenido() -> None:
    datos = {"id": SECRETO, "caregiver": SECRETO}
    with pytest.raises(AvisoInvalido) as info:
        extraer_alert_id(_mensaje(datos), {})

    assert SECRETO not in str(info.value)
    assert "Inventada" not in repr(info.value)
    assert info.value.__cause__ is None
    assert info.value.__suppress_context__


def test_json_anidado_profundo_no_revienta() -> None:
    mensaje = "[" * 5000 + "]" * 5000

    with pytest.raises(AvisoInvalido):
        extraer_alert_id(mensaje, {})
