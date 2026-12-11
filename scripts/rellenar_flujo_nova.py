"""Rellena los marcadores del flujo de Connect con Nova antes de importarlo.

Uso: ver ``--help``. No imprime ARN ni contenido del flujo.
"""

import argparse
import json
import re
import sys
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
FLUJO = RAIZ / "connect" / "nova" / "flujo-checkin-nova.json"
PREFIJO_MARCADOR = "SUSTITUIR_"

_REGION = r"[a-z]{2}(?:-[a-z]+)+-\d"
_CUENTA = r"\d{12}"
_PATRONES: dict[str, re.Pattern[str]] = {
    "asistente": re.compile(
        rf"arn:aws:wisdom:{_REGION}:{_CUENTA}:assistant/"
        r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
        re.ASCII,
    ),
    "lambda": re.compile(
        rf"arn:aws:lambda:{_REGION}:{_CUENTA}:function:[A-Za-z0-9_-]{{1,64}}",
        re.ASCII,
    ),
    "alias-bot": re.compile(
        rf"arn:aws:lex:{_REGION}:{_CUENTA}:bot-alias/[0-9A-Za-z]{{10}}/[0-9A-Za-z]{{10}}",
        re.ASCII,
    ),
}
# Argumento de línea de comandos -> (tipo de patrón, marcador del flujo).
ARGUMENTOS: dict[str, tuple[str, str]] = {
    "asistente": ("asistente", "SUSTITUIR_ARN_ASISTENTE_WISDOM"),
    "lambda-datos-sesion": ("lambda", "SUSTITUIR_ARN_LAMBDA_NOVA_DATOS_SESION"),
    "lambda-herramientas": ("lambda", "SUSTITUIR_ARN_LAMBDA_NOVA_HERRAMIENTAS"),
    "alias-bot": ("alias-bot", "SUSTITUIR_ARN_ALIAS_BOT_NOVA"),
}


class RellenoError(Exception):
    """Error al rellenar el flujo; su mensaje nunca incluye valores sensibles."""


def validar_arn(nombre: str, valor: str) -> str:
    """Devuelve el ARN si casa con el formato del argumento; si no, falla."""
    if nombre not in ARGUMENTOS:
        raise RellenoError(f"argumento desconocido: {nombre}")
    patron = _PATRONES[ARGUMENTOS[nombre][0]]
    if not patron.fullmatch(valor):
        raise RellenoError(f"el ARN de --{nombre} no tiene un formato válido")
    return valor


def rellenar(plantilla: str, arns: Mapping[str, str]) -> str:
    """Sustituye cada marcador por su ARN y devuelve un JSON válido nuevo."""
    resultado = plantilla
    for marcador, arn in arns.items():
        if marcador not in resultado:
            raise RellenoError("falta un marcador esperado en el flujo")
        resultado = resultado.replace(marcador, arn)
    if PREFIJO_MARCADOR in resultado:
        raise RellenoError(f"quedan marcadores {PREFIJO_MARCADOR} sin sustituir")
    try:
        json.loads(resultado)
    except ValueError as error:
        raise RellenoError("el JSON resultante no es válido") from error
    return resultado


def a_ascii(texto: str) -> str:
    """Reserializa el JSON escapando lo no ASCII como \\uXXXX (mismo contenido).

    La AWS CLI en Windows lee ``file://`` con cp1252; en ASCII no se corrompe.
    """
    return json.dumps(json.loads(texto), ensure_ascii=True)


def salida_por_defecto() -> Path:
    """Ruta de salida por defecto, en el directorio temporal del sistema."""
    return Path(tempfile.gettempdir()) / "flujo-checkin-nova-relleno.json"


def comprobar_salida(ruta: Path) -> Path:
    """Resuelve la ruta y rechaza cualquiera dentro del repositorio."""
    resuelta = ruta.resolve()
    if resuelta.is_relative_to(RAIZ):
        raise RellenoError("la salida no puede estar dentro del repositorio")
    return resuelta


def _crear_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    ayudas = {
        "asistente": "ARN del asistente Wisdom / Q Connect",
        "lambda-datos-sesion": "ARN de la Lambda de datos de sesión",
        "lambda-herramientas": "ARN de la Lambda de herramientas",
        "alias-bot": "ARN del alias del bot de Lex v2",
    }
    for nombre, ayuda in ayudas.items():
        parser.add_argument(f"--{nombre}", required=True, help=ayuda)
    parser.add_argument(
        "--salida",
        type=Path,
        default=salida_por_defecto(),
        help="fichero de salida, fuera del repo (por defecto, en el temporal)",
    )
    return parser


def _ejecutar(args: argparse.Namespace) -> Path:
    arns = {
        marcador: validar_arn(nombre, getattr(args, nombre.replace("-", "_")))
        for nombre, (_, marcador) in ARGUMENTOS.items()
    }
    salida = comprobar_salida(args.salida)
    texto = rellenar(FLUJO.read_text(encoding="utf-8"), arns)
    try:
        salida.write_bytes(a_ascii(texto).encode("ascii"))
    except OSError as error:
        raise RellenoError("no se pudo escribir el fichero de salida") from error
    return salida


def main(argv: Sequence[str] | None = None) -> int:
    """Punto de entrada: devuelve 0 si todo va bien y 1 si hay un error."""
    args = _crear_parser().parse_args(argv)
    try:
        salida = _ejecutar(args)
    except RellenoError as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    print(f"{salida}\nOK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
