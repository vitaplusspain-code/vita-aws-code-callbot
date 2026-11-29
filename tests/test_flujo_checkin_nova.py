"""El flujo de Connect con Nova Sonic cumple el contrato y no lleva datos reales."""

import json
import re
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
FLUJO = RAIZ / "connect" / "nova" / "flujo-checkin-nova.json"
ACTUAL = RAIZ / "connect" / "flujo-checkin.json"
GUIA = RAIZ / "connect" / "nova" / "flujo-checkin-nova.md"

IDENTIFICACION = "Hola, soy VITA, la asistente de inteligencia artificial de VitaPlus."
LAMBDAS = {
    "SUSTITUIR_ARN_LAMBDA_NOVA_DATOS_SESION": "vita-dev-callbot-nova-datos-sesion",
    "SUSTITUIR_ARN_LAMBDA_NOVA_HERRAMIENTAS": "vita-dev-callbot-nova-herramientas",
}

Accion = dict[str, object]
Acciones = dict[str, Accion]


@pytest.fixture(scope="module")
def flujo() -> dict[str, object]:
    return json.loads(FLUJO.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def acciones(flujo: dict[str, object]) -> Acciones:
    return {a["Identifier"]: a for a in flujo["Actions"]}


def _destinos(accion: Accion) -> list[str]:
    t = accion["Transitions"]
    destinos = [t["NextAction"]] if "NextAction" in t else []
    destinos += [c["NextAction"] for c in t.get("Conditions", [])]
    destinos += [e["NextAction"] for e in t.get("Errors", [])]
    return destinos


def _de_tipo(acciones: Acciones, tipo: str) -> list[Accion]:
    return [a for a in acciones.values() if a["Type"] == tipo]


def _textos(acciones: Acciones) -> list[str]:
    return [a["Parameters"]["Text"] for a in _de_tipo(acciones, "MessageParticipant")]


def test_json_valido_y_transiciones_existentes(
    flujo: dict[str, object], acciones: Acciones
) -> None:
    assert flujo["Version"] == "2019-10-30"
    assert flujo["StartAction"] in acciones
    assert len(acciones) == len(flujo["Actions"])
    for accion in acciones.values():
        for destino in _destinos(accion):
            assert destino in acciones


def test_todos_los_bloques_son_alcanzables(
    flujo: dict[str, object], acciones: Acciones
) -> None:
    vistas: set[str] = set()
    pendientes = [flujo["StartAction"]]
    while pendientes:
        actual = pendientes.pop()
        if actual not in vistas:
            vistas.add(actual)
            pendientes.extend(_destinos(acciones[actual]))
    assert vistas == set(acciones)


def test_todos_los_bloques_tienen_salida_de_error(acciones: Acciones) -> None:
    for accion in acciones.values():
        if accion["Type"] == "DisconnectParticipant":
            assert accion["Transitions"] == {}
        else:
            assert accion["Transitions"].get("Errors"), accion["Type"]


def test_orden_del_flujo(flujo: dict[str, object], acciones: Acciones) -> None:
    tipos = []
    actual = acciones[flujo["StartAction"]]
    while "NextAction" in actual["Transitions"]:
        tipos.append(actual["Type"])
        actual = acciones[actual["Transitions"]["NextAction"]]
    assert tipos == [
        "UpdateContactTextToSpeechVoice",
        "UpdateContactData",
        "MessageParticipant",
        "CreateWisdomSession",
        "InvokeLambdaFunction",
        "ConnectParticipantWithLexBot",
    ]


def test_voz_lupe_generative_e_idioma(
    flujo: dict[str, object], acciones: Acciones
) -> None:
    voz = acciones[flujo["StartAction"]]["Parameters"]
    assert voz["TextToSpeechVoice"] == "Lupe"
    assert voz["TextToSpeechStyle"] == "Generative"
    (datos,) = _de_tipo(acciones, "UpdateContactData")
    assert datos["Parameters"] == {"LanguageCode": "es-ES"}


def test_aparece_la_identificacion_de_vita(acciones: Acciones) -> None:
    assert IDENTIFICACION in _textos(acciones)


def test_lex_usa_qinconnectintent_y_marcador_de_alias(acciones: Acciones) -> None:
    (lex,) = _de_tipo(acciones, "ConnectParticipantWithLexBot")
    assert lex["Parameters"]["LexV2Bot"] == {"AliasArn": "SUSTITUIR_ARN_ALIAS_BOT_NOVA"}
    operandos = [
        o for c in lex["Transitions"]["Conditions"] for o in c["Condition"]["Operands"]
    ]
    assert operandos == ["AMAZON.QinConnectIntent"]


def test_emergencia_invoca_la_lambda_y_dice_112_y_024(acciones: Acciones) -> None:
    (compare,) = _de_tipo(acciones, "Compare")
    assert compare["Parameters"]["ComparisonValue"] == "$.Lex.SessionAttributes.Tool"
    por_valor = {
        c["Condition"]["Operands"][0]: c["NextAction"]
        for c in compare["Transitions"]["Conditions"]
    }
    assert set(por_valor) == {"emergencia", "Complete"}
    herramienta = acciones[por_valor["emergencia"]]
    atributos = herramienta["Parameters"]["LambdaInvocationAttributes"]
    assert atributos["accion"] == "emergencia"
    mensaje = acciones[herramienta["Transitions"]["NextAction"]]
    texto = mensaje["Parameters"]["Text"]
    assert "112" in texto
    assert "024" in texto
    assert "llame" in texto  # de usted
    siguiente = acciones[mensaje["Transitions"]["NextAction"]]
    assert siguiente["Type"] == "DisconnectParticipant"
    # Si falla la Lambda, el 112 se dice igualmente.
    errores = herramienta["Transitions"]["Errors"]
    assert errores[0]["NextAction"] == mensaje["Identifier"]


def test_complete_y_no_coincide_van_a_la_despedida(acciones: Acciones) -> None:
    (compare,) = _de_tipo(acciones, "Compare")
    errores = {
        e["ErrorType"]: e["NextAction"] for e in compare["Transitions"]["Errors"]
    }
    complete = next(
        c["NextAction"]
        for c in compare["Transitions"]["Conditions"]
        if c["Condition"]["Operands"] == ["Complete"]
    )
    assert errores["NoMatchingCondition"] == complete
    destino = acciones[acciones[complete]["Transitions"]["NextAction"]]
    assert destino["Type"] == "DisconnectParticipant"


def test_el_cierre_de_error_es_el_del_flujo_actual(acciones: Acciones) -> None:
    actual = json.loads(ACTUAL.read_text(encoding="utf-8"))
    (cierre,) = [
        a["Parameters"]["Text"]
        for a in actual["Actions"]
        if a["Type"] == "MessageParticipant"
    ]
    assert cierre in _textos(acciones)


def test_lambdas_del_contrato(acciones: Acciones) -> None:
    usadas = {
        a["Parameters"]["LambdaFunctionARN"]
        for a in _de_tipo(acciones, "InvokeLambdaFunction")
    }
    assert usadas == set(LAMBDAS)
    guia = GUIA.read_text(encoding="utf-8")
    for marcador, nombre in LAMBDAS.items():
        assert marcador in guia
        assert nombre in guia
    assert "vita-dev-callbot-flujo-checkin-nova" in guia


def test_sin_arn_ni_datos_reales_y_con_marcadores() -> None:
    for fichero in (FLUJO, GUIA):
        texto = fichero.read_text(encoding="utf-8")
        assert "arn:" not in texto
        assert not re.search(r"(?<![\w-])\d{12}(?![\w-])", texto)
        assert not re.search(r"\+\d{6,}", texto)
    marcadores = set(
        re.findall(r"SUSTITUIR_[A-Z_]+", FLUJO.read_text(encoding="utf-8"))
    )
    assert marcadores == {
        "SUSTITUIR_ARN_ASISTENTE_WISDOM",
        "SUSTITUIR_ARN_ALIAS_BOT_NOVA",
        *LAMBDAS,
    }
