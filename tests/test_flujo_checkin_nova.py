"""El flujo de Connect con Nova Sonic cumple el contrato y no lleva datos reales."""

import json
import re
import subprocess
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
FLUJO = RAIZ / "connect" / "nova" / "flujo-checkin-nova.json"
ACTUAL = RAIZ / "connect" / "flujo-checkin.json"
GUIA = RAIZ / "connect" / "nova" / "flujo-checkin-nova.md"

IDENTIFICACION = "Hola, soy VITA, la asistente de inteligencia artificial de VitaPlus."
APERTURA = f"{IDENTIFICACION} ¿Qué tal se encuentra hoy?"
LAMBDAS = {
    "SUSTITUIR_ARN_LAMBDA_NOVA_DATOS_SESION": "vita-dev-callbot-nova-datos-sesion",
    "SUSTITUIR_ARN_LAMBDA_NOVA_HERRAMIENTAS": "vita-dev-callbot-nova-herramientas",
}

INTENT_NOVA = "ConversacionNova"
CIERRE_ERROR = "a1f0c2d4-1b3e-4c55-8a01-00000000000b"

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
        elif accion["Type"] == "UpdateFlowLoggingBehavior":
            # Connect no admite ramas de error en este bloque.
            assert "Errors" not in accion["Transitions"]
        else:
            assert accion["Transitions"].get("Errors"), accion["Type"]


def test_orden_del_flujo(flujo: dict[str, object], acciones: Acciones) -> None:
    tipos = []
    actual = acciones[flujo["StartAction"]]
    while True:
        tipos.append(actual["Type"])
        if actual["Type"] == "ConnectParticipantWithLexBot":
            break
        actual = acciones[actual["Transitions"]["NextAction"]]
    assert tipos == [
        "UpdateFlowLoggingBehavior",
        "UpdateContactRecordingAndAnalyticsBehavior",
        "UpdateContactTextToSpeechVoice",
        "UpdateContactData",
        "CreateWisdomSession",
        "UpdateContactData",
        "InvokeLambdaFunction",
        "ConnectParticipantWithLexBot",
    ]


def test_la_primera_accion_habilita_los_logs_y_encadena_con_la_grabacion(
    flujo: dict[str, object], acciones: Acciones
) -> None:
    primera = acciones[flujo["StartAction"]]
    assert primera["Type"] == "UpdateFlowLoggingBehavior"
    assert primera["Parameters"] == {"FlowLoggingBehavior": "Enabled"}
    assert acciones[primera["Transitions"]["NextAction"]]["Type"] == (
        "UpdateContactRecordingAndAnalyticsBehavior"
    )
    assert primera["Identifier"] in flujo["Metadata"]["ActionMetadata"]


def _grabacion(flujo: dict[str, object], acciones: Acciones) -> Accion:
    primera = acciones[flujo["StartAction"]]
    return acciones[primera["Transitions"]["NextAction"]]


def test_graba_y_analiza_la_parte_automatizada_en_espanol(
    flujo: dict[str, object], acciones: Acciones
) -> None:
    grabacion = _grabacion(flujo, acciones)
    voz = grabacion["Parameters"]["VoiceBehavior"]
    assert voz["VoiceRecordingBehavior"]["IVRRecordingBehavior"] == "Enabled"
    analitica = voz["VoiceAnalyticsBehavior"]
    assert analitica["Enabled"] == "True"
    assert analitica["AnalyticsLanguages"] == ["es-ES"]
    assert analitica["AnalyticsModes"] == ["AutomatedInteraction"]
    assert grabacion["Identifier"] in flujo["Metadata"]["ActionMetadata"]


def test_si_la_grabacion_falla_la_llamada_sigue_con_la_voz(
    flujo: dict[str, object], acciones: Acciones
) -> None:
    grabacion = _grabacion(flujo, acciones)
    destinos = set(_destinos(grabacion))
    assert len(destinos) == 1
    assert acciones[destinos.pop()]["Type"] == "UpdateContactTextToSpeechVoice"
    errores = {e["ErrorType"] for e in grabacion["Transitions"]["Errors"]}
    assert errores == {"NoMatchingError", "ChannelMismatch"}


def _voz(flujo: dict[str, object], acciones: Acciones) -> Accion:
    return acciones[_grabacion(flujo, acciones)["Transitions"]["NextAction"]]


def _idioma(acciones: Acciones) -> Accion:
    (idioma,) = [
        a
        for a in _de_tipo(acciones, "UpdateContactData")
        if "LanguageCode" in a["Parameters"]
    ]
    return idioma


def test_voz_lupe_generative_e_idioma(
    flujo: dict[str, object], acciones: Acciones
) -> None:
    voz = _voz(flujo, acciones)["Parameters"]
    assert voz["TextToSpeechVoice"] == "Lupe"
    assert voz["TextToSpeechStyle"] == "Generative"
    assert _idioma(acciones)["Parameters"] == {"LanguageCode": "es-ES"}


def test_la_identificacion_de_vita_va_en_la_apertura_de_lex(
    acciones: Acciones,
) -> None:
    (lex,) = _de_tipo(acciones, "ConnectParticipantWithLexBot")
    assert "asistente de inteligencia artificial" in lex["Parameters"]["Text"]
    assert lex["Parameters"]["Text"].startswith(IDENTIFICACION)


def test_una_sola_locucion_antes_de_lex(
    flujo: dict[str, object], acciones: Acciones
) -> None:
    actual = acciones[flujo["StartAction"]]
    while actual["Type"] != "ConnectParticipantWithLexBot":
        assert actual["Type"] != "MessageParticipant"
        actual = acciones[actual["Transitions"]["NextAction"]]
    for accion in acciones.values():
        for destino in _destinos(accion):
            assert destino in acciones
    assert set(flujo["Metadata"]["ActionMetadata"]) <= set(acciones)


def test_lex_usa_qinconnectintent_y_marcador_de_alias(acciones: Acciones) -> None:
    (lex,) = _de_tipo(acciones, "ConnectParticipantWithLexBot")
    assert lex["Parameters"]["LexV2Bot"] == {"AliasArn": "SUSTITUIR_ARN_ALIAS_BOT_NOVA"}
    operandos = [
        o for c in lex["Transitions"]["Conditions"] for o in c["Condition"]["Operands"]
    ]
    assert operandos == [INTENT_NOVA]


def test_tras_el_asistente_la_sesion_pasa_al_contacto(acciones: Acciones) -> None:
    # Sin esto, Lex responde «needs active session for Q In Connect»: el editor
    # de Connect añade este bloque al guardar el Connect assistant (14/12).
    (asistente,) = _de_tipo(acciones, "CreateWisdomSession")
    sesion = acciones[asistente["Transitions"]["NextAction"]]
    assert sesion["Type"] == "UpdateContactData"
    assert sesion["Parameters"] == {"WisdomSessionArn": "$.Wisdom.SessionArn"}
    assert acciones[sesion["Transitions"]["NextAction"]]["Type"] == (
        "InvokeLambdaFunction"
    )
    assert _destinos(sesion)[1:] == [CIERRE_ERROR]


def test_lex_sin_coincidencia_de_intent_sigue_a_las_herramientas(
    acciones: Acciones,
) -> None:
    # Lex devuelve el NOMBRE del intent; si cambia, Default no debe ir al error.
    (lex,) = _de_tipo(acciones, "ConnectParticipantWithLexBot")
    (condicion,) = lex["Transitions"]["Conditions"]
    assert lex["Transitions"]["NextAction"] == condicion["NextAction"]
    assert acciones[condicion["NextAction"]]["Type"] == "Compare"


def test_lex_abre_la_conversacion_con_una_pregunta(acciones: Acciones) -> None:
    # Connect exige Text, SSML, PromptId, Media o LexInitializationData.
    (lex,) = _de_tipo(acciones, "ConnectParticipantWithLexBot")
    assert lex["Parameters"]["Text"] == APERTURA


def test_los_compare_tienen_salida_por_defecto_y_solo_no_matching_condition(
    acciones: Acciones,
) -> None:
    # Connect rechaza NoMatchingError en Compare y exige Transitions.NextAction.
    for compare in _de_tipo(acciones, "Compare"):
        transiciones = compare["Transitions"]
        (error,) = transiciones["Errors"]
        assert error["ErrorType"] == "NoMatchingCondition"
        assert transiciones["NextAction"] == error["NextAction"]


def _compare(acciones: Acciones, valor: str) -> Accion:
    (compare,) = [
        a
        for a in _de_tipo(acciones, "Compare")
        if a["Parameters"]["ComparisonValue"] == valor
    ]
    return compare


def _por_valor(compare: Accion) -> dict[str, str]:
    return {
        c["Condition"]["Operands"][0]: c["NextAction"]
        for c in compare["Transitions"]["Conditions"]
    }


def _texto_y_siguiente(acciones: Acciones, identificador: str) -> tuple[str, str]:
    accion = acciones[identificador]
    assert accion["Type"] == "MessageParticipant"
    return accion["Parameters"]["Text"], accion["Transitions"]["NextAction"]


def test_emergencia_invoca_la_lambda_y_decide_si_avisa_a_la_familia(
    acciones: Acciones,
) -> None:
    compare = _compare(acciones, "$.Lex.SessionAttributes.Tool")
    por_valor = _por_valor(compare)
    herramienta = acciones[por_valor["emergencia"]]
    atributos = herramienta["Parameters"]["LambdaInvocationAttributes"]
    assert atributos == {"accion": "emergencia"}

    avisado = _compare(acciones, "$.External.resultado")
    assert herramienta["Transitions"]["NextAction"] == avisado["Identifier"]
    assert set(_por_valor(avisado)) == {"en_curso", "avisado"}
    # `avisado` ya no se devuelve, pero el flujo lo sigue aceptando.
    assert len(set(_por_valor(avisado).values())) == 1

    con_familia, fin = _texto_y_siguiente(acciones, _por_valor(avisado)["en_curso"])
    assert con_familia == (
        "Estamos avisando a su familia. Llame ahora al 112. "
        "Si piensa en hacerse daño, llame al 024. Hasta luego."
    )
    assert "Avisamos" not in con_familia
    assert acciones[fin]["Type"] == "DisconnectParticipant"

    # Cualquier otro resultado y los errores: solo el 112 y el 024.
    destinos = {e["NextAction"] for e in avisado["Transitions"]["Errors"]}
    destinos |= {e["NextAction"] for e in herramienta["Transitions"]["Errors"]}
    assert len(destinos) == 1
    sin_familia, fin = _texto_y_siguiente(acciones, destinos.pop())
    assert "familia" not in sin_familia
    assert acciones[fin]["Type"] == "DisconnectParticipant"
    for texto in (con_familia, sin_familia):
        assert "112" in texto
        assert "024" in texto
        assert "llame" in texto  # de usted


def test_sin_resultado_conocido_la_salida_por_defecto_acaba_en_el_112(
    acciones: Acciones,
) -> None:
    compare = _compare(acciones, "$.External.resultado")
    por_defecto = compare["Transitions"]["NextAction"]
    sin_coincidencia = compare["Transitions"]["Errors"][0]["NextAction"]

    assert por_defecto == sin_coincidencia
    assert por_defecto not in _por_valor(compare).values()
    texto, _ = _texto_y_siguiente(acciones, por_defecto)
    assert "112" in texto and "familia" not in texto


def test_complete_va_a_la_despedida_con_el_112(acciones: Acciones) -> None:
    compare = _compare(acciones, "$.Lex.SessionAttributes.Tool")
    assert set(_por_valor(compare)) == {"emergencia", "Complete"}

    texto, fin = _texto_y_siguiente(acciones, _por_valor(compare)["Complete"])
    assert "Si necesita ayuda urgente, llame al 112." in texto
    assert acciones[fin]["Type"] == "DisconnectParticipant"


def test_tool_desconocido_o_sin_coincidencia_falla_cerrado(
    acciones: Acciones,
) -> None:
    compare = _compare(acciones, "$.Lex.SessionAttributes.Tool")
    errores = {
        e["ErrorType"]: e["NextAction"] for e in compare["Transitions"]["Errors"]
    }
    assert set(errores) == {"NoMatchingCondition"}
    assert compare["Transitions"]["NextAction"] == errores["NoMatchingCondition"]
    texto, _ = _texto_y_siguiente(acciones, errores["NoMatchingCondition"])
    assert texto in _textos_de_error_actual()
    assert "112" in texto
    assert "024" in texto


def test_errores_de_voz_e_idioma_van_al_cierre_de_error(
    flujo: dict[str, object], acciones: Acciones
) -> None:
    voz = _voz(flujo, acciones)
    for accion in (voz, _idioma(acciones)):
        (error,) = accion["Transitions"]["Errors"]
        texto, _ = _texto_y_siguiente(acciones, error["NextAction"])
        assert texto in _textos_de_error_actual()


def test_las_lambdas_no_reciben_call_id(acciones: Acciones) -> None:
    for accion in _de_tipo(acciones, "InvokeLambdaFunction"):
        assert "call_id" not in accion["Parameters"]["LambdaInvocationAttributes"]


def test_la_copia_local_de_la_ruta_nova_queda_ignorada() -> None:
    resultado = subprocess.run(
        ["git", "check-ignore", "-q", "connect/nova/flujo-checkin-nova.local.json"],
        cwd=RAIZ,
        check=False,
    )
    assert resultado.returncode == 0


def _textos_de_error_actual() -> list[str]:
    actual = json.loads(ACTUAL.read_text(encoding="utf-8"))
    return [
        a["Parameters"]["Text"]
        for a in actual["Actions"]
        if a["Type"] == "MessageParticipant"
    ]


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


def _lambda(acciones: Acciones, marcador: str) -> Accion:
    return next(
        a
        for a in _de_tipo(acciones, "InvokeLambdaFunction")
        if a["Parameters"]["LambdaFunctionARN"] == marcador
    )


def test_los_datos_de_sesion_esperan_como_mucho_3_segundos(
    acciones: Acciones,
) -> None:
    # Más silencio al descolgar es peor que un saludo sin el nombre.
    datos = _lambda(acciones, "SUSTITUIR_ARN_LAMBDA_NOVA_DATOS_SESION")
    assert datos["Parameters"]["InvocationTimeLimitSeconds"] == "3"


def test_la_emergencia_sigue_esperando_8_segundos(acciones: Acciones) -> None:
    # El aviso a la familia necesita su respuesta: no se recorta.
    herramientas = _lambda(acciones, "SUSTITUIR_ARN_LAMBDA_NOVA_HERRAMIENTAS")
    assert herramientas["Parameters"]["InvocationTimeLimitSeconds"] == "8"


FRASE_AVISANDO = "Estamos avisando a su familia"


def _ramas(compare: Accion) -> dict[str, str]:
    """Rama (valor, `defecto` o tipo de error) -> identificador de destino."""
    transiciones = compare["Transitions"]
    destinos = {"defecto": transiciones["NextAction"]}
    destinos.update(_por_valor(compare))
    for error in transiciones["Errors"]:
        destinos[error["ErrorType"]] = error["NextAction"]
    return destinos


def test_solo_en_curso_y_avisado_dicen_que_se_esta_avisando(
    acciones: Acciones,
) -> None:
    herramienta = _compare(acciones, "$.External.resultado")
    tool = _compare(acciones, "$.Lex.SessionAttributes.Tool")
    lambda_herramientas = acciones[_por_valor(tool)["emergencia"]]
    destinos = _ramas(herramienta)
    # La Lambda que falla (error, timeout) tambien cuenta como rama.
    for error in lambda_herramientas["Transitions"]["Errors"]:
        destinos["lambda_" + error["ErrorType"]] = error["NextAction"]

    for rama, destino in destinos.items():
        texto, _ = _texto_y_siguiente(acciones, destino)
        if rama in ("en_curso", "avisado"):
            assert texto.startswith(FRASE_AVISANDO), rama
        else:
            assert FRASE_AVISANDO not in texto and "familia" not in texto, rama
            # Sin condiciones: no «si es grave», ni «si necesita».
            assert texto.startswith("Por favor, cuelgue y llame ahora al 112."), rama
            assert "024" in texto, rama
    # Los valores `error` y `no_aplica` no tienen rama propia: caen al defecto.
    assert not {"error", "no_aplica"} & set(destinos)


def test_ninguna_rama_de_tool_dice_que_se_esta_avisando(acciones: Acciones) -> None:
    tool = _compare(acciones, "$.Lex.SessionAttributes.Tool")

    for rama, destino in _ramas(tool).items():
        if rama == "emergencia":
            continue  # va a la Lambda, no a una locucion
        texto, _ = _texto_y_siguiente(acciones, destino)
        assert FRASE_AVISANDO not in texto, rama
        assert "112" in texto, rama


def test_el_md_usa_los_identificadores_del_json(acciones: Acciones) -> None:
    guia = GUIA.read_text(encoding="utf-8")

    sufijos = {identificador[-2:] for identificador in acciones}
    for sufijo in sufijos:
        assert f"| {sufijo} |" in guia, sufijo
