"""El script que rellena el flujo de Nova valida los ARN y no filtra valores."""

import json
from pathlib import Path

import pytest

from scripts import rellenar_flujo_nova as rf

ASISTENTE = "arn:aws:wisdom:eu-central-1:123456789012:assistant/" + (
    "0a1b2c3d-4e5f-6789-abcd-ef0123456789"
)
LAMBDA_DATOS = "arn:aws:lambda:eu-central-1:123456789012:function:vita-datos"
LAMBDA_HERR = "arn:aws:lambda:eu-central-1:123456789012:function:vita-herr"
ALIAS = "arn:aws:lex:eu-central-1:123456789012:bot-alias/ABCDEFGHIJ/KLMNOPQRST"
ARNS = {
    "SUSTITUIR_ARN_ASISTENTE_WISDOM": ASISTENTE,
    "SUSTITUIR_ARN_LAMBDA_NOVA_DATOS_SESION": LAMBDA_DATOS,
    "SUSTITUIR_ARN_LAMBDA_NOVA_HERRAMIENTAS": LAMBDA_HERR,
    "SUSTITUIR_ARN_ALIAS_BOT_NOVA": ALIAS,
}
PLANTILLA = rf.FLUJO.read_text(encoding="utf-8")


def _args(salida: Path) -> list[str]:
    return [
        "--asistente", ASISTENTE,
        "--lambda-datos-sesion", LAMBDA_DATOS,
        "--lambda-herramientas", LAMBDA_HERR,
        "--alias-bot", ALIAS,
        "--salida", str(salida),
    ]  # fmt: skip


def test_rellenar_sustituye_los_cuatro_marcadores() -> None:
    resultado = rf.rellenar(PLANTILLA, ARNS)

    assert "SUSTITUIR_" not in resultado
    for arn in ARNS.values():
        assert arn in resultado
    json.loads(resultado)


def test_rellenar_no_muta_la_plantilla_ni_los_arn() -> None:
    copia = dict(ARNS)

    rf.rellenar(PLANTILLA, ARNS)

    assert ARNS == copia
    assert "SUSTITUIR_ARN_ALIAS_BOT_NOVA" in PLANTILLA


def test_rellenar_falla_si_queda_un_marcador_desconocido() -> None:
    texto = PLANTILLA.replace('"SUSTITUIR_ARN_ALIAS_BOT_NOVA"', '"SUSTITUIR_OTRO"')
    arns = {k: v for k, v in ARNS.items() if k != "SUSTITUIR_ARN_ALIAS_BOT_NOVA"}

    with pytest.raises(rf.RellenoError, match="SUSTITUIR_"):
        rf.rellenar(texto, arns)


def test_rellenar_falla_si_falta_un_marcador_esperado() -> None:
    texto = PLANTILLA.replace("SUSTITUIR_ARN_ALIAS_BOT_NOVA", "ARN_FIJO")

    with pytest.raises(rf.RellenoError, match="marcador"):
        rf.rellenar(texto, ARNS)


def test_rellenar_falla_si_el_json_resultante_no_es_valido() -> None:
    with pytest.raises(rf.RellenoError, match="JSON"):
        rf.rellenar('{"a": 1', {})


@pytest.mark.parametrize(
    ("nombre", "valor"),
    [
        ("asistente", ASISTENTE),
        ("lambda-datos-sesion", LAMBDA_DATOS),
        ("alias-bot", ALIAS),
        ("lambda-herramientas", "arn:aws:lambda:us-east-1:000000000000:function:f_1-x"),
    ],
)
def test_validar_acepta_arn_correctos(nombre: str, valor: str) -> None:
    assert rf.validar_arn(nombre, valor) == valor


@pytest.mark.parametrize(
    ("nombre", "valor"),
    [
        ("asistente", ASISTENTE + "\n"),
        ("asistente", ASISTENTE.replace("assistant", "assistants")),
        ("asistente", ASISTENTE.replace("123456789012", "12345")),
        ("asistente", ""),
        ("lambda-datos-sesion", LAMBDA_DATOS + ":1"),
        ("lambda-datos-sesion", LAMBDA_DATOS.replace(":function:", ":layer:")),
        ("lambda-herramientas", LAMBDA_HERR + '"x'),
        ("alias-bot", ALIAS.replace("bot-alias", "bot")),
        ("alias-bot", ALIAS + "/extra"),
        ("alias-bot", "SUSTITUIR_ARN_ALIAS_BOT_NOVA"),
    ],
)
def test_validar_rechaza_sin_citar_el_valor(nombre: str, valor: str) -> None:
    with pytest.raises(rf.RellenoError) as error:
        rf.validar_arn(nombre, valor)

    assert nombre in str(error.value)
    if valor.strip():
        assert valor.strip() not in str(error.value)


def test_validar_rechaza_argumento_desconocido() -> None:
    with pytest.raises(rf.RellenoError):
        rf.validar_arn("inexistente", ASISTENTE)


def test_salida_dentro_del_repo_se_rechaza() -> None:
    with pytest.raises(rf.RellenoError, match="repositorio"):
        rf.comprobar_salida(rf.RAIZ / "connect" / "x.json")


def test_salida_fuera_del_repo_se_acepta(tmp_path: Path) -> None:
    destino = tmp_path / "flujo.json"

    assert rf.comprobar_salida(destino) == destino.resolve()


def test_salida_por_defecto_esta_en_el_directorio_temporal() -> None:
    import tempfile

    por_defecto = rf.salida_por_defecto()

    assert por_defecto.parent == Path(tempfile.gettempdir())
    assert not por_defecto.resolve().is_relative_to(rf.RAIZ)


def test_main_escribe_utf8_sin_bom_e_imprime_solo_ruta_y_ok(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    salida = tmp_path / "relleno.json"

    codigo = rf.main(_args(salida))

    consola = capsys.readouterr()
    crudo = salida.read_bytes()
    assert codigo == 0
    assert not crudo.startswith(b"\xef\xbb\xbf")
    assert b"SUSTITUIR_" not in crudo
    json.loads(crudo.decode("utf-8"))
    assert str(salida) in consola.out
    assert "OK" in consola.out
    for arn in ARNS.values():
        assert arn not in consola.out + consola.err


def test_main_con_arn_invalido_falla_sin_escribir_ni_filtrar(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    salida = tmp_path / "relleno.json"
    args = _args(salida)
    args[args.index("--alias-bot") + 1] = "arn:malo-secreto"

    codigo = rf.main(args)

    consola = capsys.readouterr()
    assert codigo != 0
    assert not salida.exists()
    assert "alias-bot" in consola.err
    assert "malo-secreto" not in consola.out + consola.err


def test_main_rechaza_salida_dentro_del_repo(
    capsys: pytest.CaptureFixture[str],
) -> None:
    destino = rf.RAIZ / "salida-prueba.json"

    codigo = rf.main(_args(destino))

    assert codigo != 0
    assert not destino.exists()
    assert "repositorio" in capsys.readouterr().err


def test_main_falla_si_no_se_puede_escribir(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    codigo = rf.main(_args(tmp_path / "no_existe" / "x.json"))

    assert codigo != 0
    assert "escribir" in capsys.readouterr().err


def test_main_sin_argumentos_obligatorios_sale_con_error() -> None:
    with pytest.raises(SystemExit) as salida:
        rf.main([])

    assert salida.value.code != 0


def test_main_escribe_json_ascii_puro_con_el_mismo_contenido(
    tmp_path: Path,
) -> None:
    salida = tmp_path / "relleno.json"

    codigo = rf.main(_args(salida))

    crudo = salida.read_bytes()
    assert codigo == 0
    assert crudo.isascii()
    texto = crudo.decode("ascii")
    assert "daño" not in texto
    datos = json.loads(texto)
    decodificado = json.dumps(datos, ensure_ascii=False)
    assert "daño" in decodificado
    assert "¿Qué tal se encuentra hoy?" in decodificado
    assert datos == json.loads(rf.rellenar(PLANTILLA, ARNS))


def test_escribir_ascii_sobrevive_a_cp1252_sin_corromperse() -> None:
    texto = rf.a_ascii('{"a": "daño ¿Qué?"}')

    assert texto.isascii()
    assert json.loads(texto.encode("cp1252").decode("cp1252")) == {"a": "daño ¿Qué?"}
