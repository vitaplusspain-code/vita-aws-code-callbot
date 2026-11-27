import runpy

import pytest

from simulador import main


def _entradas(monkeypatch: pytest.MonkeyPatch, respuestas: list[str]) -> None:
    iterador = iter(respuestas)
    monkeypatch.setattr("builtins.input", lambda _="": next(iterador))


def test_recorrido_completo(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _entradas(monkeypatch, ["bien", "bien", "no", "sí", "lentejas"])

    codigo = main([])

    salida = capsys.readouterr().out
    assert codigo == 0
    assert "Qué bien oírle, Carmen. Le llamo para saber" in salida
    assert "Hasta mañana." in salida
    assert "animo_hoy=bien" in salida
    assert "sueno=bien" in salida
    assert "incidente=no" in salida
    assert "comida_tomada=si" in salida
    assert "que_ha_comido='lentejas'" in salida
    assert "Sin señal de riesgo" in salida


def test_recorrido_con_riesgo_y_tuteo(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _entradas(monkeypatch, ["me he caído"])

    codigo = main(["--nombre", "Luis", "--trato", "tu"])

    salida = capsys.readouterr().out
    assert codigo == 0
    assert "Qué bien oírte, Luis. Te llamo" in salida
    assert "Si es una urgencia, cuelga y llama al 112" in salida
    assert "Señal de riesgo: fall" in salida
    assert "me he caído" in salida
    assert "Observaciones: ninguna" in salida


@pytest.mark.parametrize("error", [EOFError, KeyboardInterrupt])
def test_salida_limpia_con_eof_o_ctrl_c(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    error: type[BaseException],
) -> None:
    def _input(_: str = "") -> str:
        raise error

    monkeypatch.setattr("builtins.input", _input)

    codigo = main([])

    assert codigo == 0
    assert "Conversación interrumpida" in capsys.readouterr().out


def test_nombre_invalido_da_error(
    capsys: pytest.CaptureFixture[str],
) -> None:
    codigo = main(["--nombre", "Ana2"])

    assert codigo == 2
    assert "nombre" in capsys.readouterr().err.lower()


def test_trato_desconocido_lo_rechaza_argparse() -> None:
    with pytest.raises(SystemExit):
        main(["--trato", "vos"])


def test_se_puede_ejecutar_como_modulo(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _entradas(monkeypatch, ["socorro"])
    monkeypatch.setattr("sys.argv", ["simulador"])

    with pytest.raises(SystemExit) as salida:
        runpy.run_module("simulador", run_name="__main__")

    assert salida.value.code == 0
    assert "Señal de riesgo: other" in capsys.readouterr().out


def test_estoy_en_el_suelo_da_caida(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _entradas(monkeypatch, ["estoy en el suelo"])

    main([])

    salida = capsys.readouterr().out
    assert "Señal de riesgo: fall" in salida
    assert "buen día" not in salida


def test_me_quiero_morir_da_autolesion_y_024(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _entradas(monkeypatch, ["me quiero morir"])

    main([])

    salida = capsys.readouterr().out
    assert "Señal de riesgo: self_harm" in salida
    assert "024" in salida


def test_regular_con_motivo_guarda_animo_motivo(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _entradas(monkeypatch, ["regular, me duele la rodilla", "bien", "no", "no"])

    main([])

    salida = capsys.readouterr().out
    assert "animo_hoy=regular" in salida
    assert "animo_motivo='me duele la rodilla'" in salida
    assert "Vaya, siento oír eso." in salida


def test_mal_sueno_con_motivo_guarda_sueno_motivo(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _entradas(monkeypatch, ["bien", "mal, me despierto con dolor", "no", "no"])

    main([])

    salida = capsys.readouterr().out
    assert "sueno=mal" in salida
    assert "sueno_motivo='me despierto con dolor'" in salida


def test_con_repregunta_el_simulador_pregunta_una_vez(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _entradas(monkeypatch, ["mal", "me duele la rodilla", "bien", "no", "no"])

    main([])

    salida = capsys.readouterr().out
    assert salida.count("¿Y eso? ¿Qué le pasa?") == 1
    assert "animo_motivo='me duele la rodilla'" in salida


def test_todo_bien_en_el_simulador_no_repregunta(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _entradas(monkeypatch, ["bien", "bien", "no", "no"])

    main([])

    salida = capsys.readouterr().out
    assert "¿Y eso?" not in salida
    assert "no le deja descansar" not in salida


# --- --protocolo ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("protocolo", "respuestas", "salida", "escalado"),
    [
        ("P2", ["sí", "no me he caído"], "no_fall", "none"),
        (
            "P2",
            ["sí, me he caído", "no puedo levantarme"],
            "fall_cannot_get_up",
            "family_urgent",
        ),
        (
            "P3",
            ["sí", "estoy bien", "puedo moverme", "no necesito ayuda"],
            "ok",
            "none",
        ),
        (
            "P3",
            ["sí", "estoy bien", "no puedo moverme"],
            "cannot_move",
            "family_urgent",
        ),
        (
            "P4",
            ["sí", "todo bien", "sé dónde estoy", "no necesito ayuda"],
            "expected_ok",
            "none",
        ),
        (
            "P4",
            ["sí", "todo bien", "no sé dónde estoy"],
            "disoriented",
            "family_urgent",
        ),
    ],
)
def test_protocolo_recorrido_y_resumen(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    protocolo: str,
    respuestas: list[str],
    salida: str,
    escalado: str,
) -> None:
    _entradas(monkeypatch, respuestas)

    codigo = main(["--protocolo", protocolo, "--trato", "tu"])

    texto = capsys.readouterr().out
    assert codigo == 0
    assert "¿Me oyes bien?" in texto
    assert f"Salida: {salida}" in texto
    assert f"Escalado: {escalado}" in texto
    assert "Hasta luego." in texto


def test_protocolo_con_validacion_humana_lo_dice(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _entradas(monkeypatch, ["sí", "mmm", "mmm"])

    main(["--protocolo", "P2"])

    texto = capsys.readouterr().out
    assert "Salida: no_response" in texto
    assert "Validación humana: sí" in texto
    assert "Emergencias si procede: sí" in texto


def test_protocolo_con_riesgo_grave_cierra_con_el_112(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _entradas(monkeypatch, ["me duele el pecho"])

    main(["--protocolo", "P4"])

    texto = capsys.readouterr().out
    assert "112" in texto
    assert "Señal de riesgo: chest_pain" in texto
    assert "Salida: risk" in texto


def test_protocolo_inexistente_lo_rechaza_argparse() -> None:
    with pytest.raises(SystemExit):
        main(["--protocolo", "P9"])


@pytest.mark.parametrize("error", [EOFError, KeyboardInterrupt])
def test_protocolo_salida_limpia_con_eof_o_ctrl_c(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    error: type[BaseException],
) -> None:
    def _input(_: str = "") -> str:
        raise error

    monkeypatch.setattr("builtins.input", _input)

    assert main(["--protocolo", "P2"]) == 0
    assert "Conversación interrumpida." in capsys.readouterr().out
