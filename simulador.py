"""Simulador en texto de la conversación: `python -m simulador`.

Con `--protocolo P2` (o `P3`, `P4`) simula la llamada de ese protocolo.

Solo para probar el guion en local: no usa AWS ni red.
"""

import argparse
import sys
from collections.abc import Sequence

from core.checkin import Observacion, Turno, avanzar, iniciar
from core.checkin_guion import Trato
from core.conversar import hoy_madrid
from core.errores import NombreInvalido
from core.interprete import InterpreteReglas
from core.protocolos.catalogo import PROTOCOLOS
from core.protocolos.motor import TurnoProtocolo
from core.protocolos.motor import avanzar as avanzar_protocolo
from core.protocolos.motor import iniciar as iniciar_protocolo

__all__ = ["main"]

_PROTOCOLOS_POR_CODIGO = {p.codigo: p for p in PROTOCOLOS.values()}


def _argumentos(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="simulador", description=__doc__)
    parser.add_argument("--nombre", default="Carmen")
    parser.add_argument(
        "--protocolo",
        choices=sorted(_PROTOCOLOS_POR_CODIGO),
        help="simula la llamada de un protocolo en vez del check-in",
    )
    parser.add_argument(
        "--trato", choices=[t.value for t in Trato], default=Trato.USTED.value
    )
    return parser.parse_args(argv)


def _resumen(observaciones: list[Observacion], turno: Turno) -> None:
    print("\n--- Resumen ---")
    if not observaciones:
        print("Observaciones: ninguna")
    for obs in observaciones:
        valor = obs.value_code if obs.value_code is not None else repr(obs.value_text)
        print(f"  {obs.indicator_code}={valor} (verbatim: {obs.verbatim!r})")
    if turno.senal_riesgo is None:
        print("Sin señal de riesgo")
    else:
        senal = turno.senal_riesgo
        print(f"Señal de riesgo: {senal.kind.value} (verbatim: {senal.verbatim!r})")


def _resumen_protocolo(observaciones: list[Observacion], turno: TurnoProtocolo) -> None:
    _resumen(observaciones, turno)
    salida = turno.salida
    if salida is None:
        print("Salida: ninguna")
        return
    print(f"Salida: {salida.codigo}")
    print(f"Escalado: {salida.escalado.value}")
    print(f"Validación humana: {'sí' if salida.validacion_humana else 'no'}")
    print(f"Emergencias si procede: {'sí' if salida.emergencias_si_procede else 'no'}")


def _simular_protocolo(codigo: str, nombre: str, trato: Trato) -> int:
    """Recorre un protocolo; la primera frase contesta al «¿Me oyes bien?»."""
    protocolo = _PROTOCOLOS_POR_CODIGO[codigo]
    interprete = InterpreteReglas()
    observaciones: list[Observacion] = []
    print(
        "Callbot: Hola, soy VITA, la asistente de inteligencia artificial de VitaPlus."
    )
    print("Callbot: ¿Me oyes bien?")
    try:
        turno = iniciar_protocolo(protocolo, nombre, trato, input("Tú: "))
        observaciones.extend(turno.observaciones)
        print(f"Callbot: {turno.texto_a_decir}")
        while not turno.terminado:
            turno = avanzar_protocolo(
                protocolo, turno.estado, input("Tú: "), interprete, nombre, trato
            )
            observaciones.extend(turno.observaciones)
            print(f"Callbot: {turno.texto_a_decir}")
    except (EOFError, KeyboardInterrupt):
        print("\nConversación interrumpida.")
        return 0
    _resumen_protocolo(observaciones, turno)
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """Ejecuta la conversación por consola; devuelve el código de salida."""
    args = _argumentos(argv)
    trato = Trato(args.trato)
    if args.protocolo:
        return _simular_protocolo(args.protocolo, args.nombre, trato)
    interprete = InterpreteReglas()
    try:
        turno = iniciar(args.nombre, trato)
    except NombreInvalido:
        print("El nombre no es válido.", file=sys.stderr)
        return 2
    observaciones: list[Observacion] = []
    print(f"Callbot: {turno.texto_a_decir}")
    try:
        while not turno.terminado:
            respuesta = input("Tú: ")
            turno = avanzar(
                turno.estado, respuesta, interprete, args.nombre, trato, hoy_madrid()
            )
            observaciones.extend(turno.observaciones)
            print(f"Callbot: {turno.texto_a_decir}")
    except (EOFError, KeyboardInterrupt):
        print("\nConversación interrumpida.")
        return 0
    _resumen(observaciones, turno)
    return 0


if __name__ == "__main__":
    sys.exit(main())
