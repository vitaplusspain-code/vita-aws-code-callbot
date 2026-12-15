import logging
from typing import Any

import pytest

from core.errores import ErrorBaseDatos, ErrorConnect, EscaladoEnCurso
from core.escalado_nova import ServicioEscaladoNova
from core.escalar import ResultadoEscalado
from tests.dobles_nova import CALL_ID, CONTACTO, AvisadorFalso, LlamadasRecientesFalsas

OTRA = "99999999-9999-4999-8999-999999999999"


def _servicio(
    lecturas: list[tuple[str, bool] | None] | None = None,
    resultados: list[ResultadoEscalado] | None = None,
) -> tuple[ServicioEscaladoNova, LlamadasRecientesFalsas, AvisadorFalso]:
    llamadas = (
        LlamadasRecientesFalsas(lecturas) if lecturas else (LlamadasRecientesFalsas())
    )
    avisador = AvisadorFalso(resultados) if resultados else AvisadorFalso()
    return ServicioEscaladoNova(llamadas, avisador), llamadas, avisador


def test_llamada_en_curso_escala_sin_marcar_fin_de_llamada() -> None:
    servicio, llamadas, avisador = _servicio()

    resultado = servicio.procesar(CONTACTO.upper(), "riesgo")

    assert resultado is ResultadoEscalado.LLAMADA
    assert llamadas.consultas == [CONTACTO]
    assert avisador.peticiones == [(CALL_ID, "riesgo", False)]


def test_llamada_ya_terminada_escala_como_fin_de_llamada() -> None:
    servicio, _, avisador = _servicio(lecturas=[(CALL_ID, True)])

    assert servicio.procesar(CONTACTO, "ayuda") is ResultadoEscalado.LLAMADA
    assert avisador.peticiones == [(CALL_ID, "ayuda", True)]


def test_sin_llamada_reciente_no_escala() -> None:
    servicio, llamadas, avisador = _servicio(lecturas=[None])

    assert servicio.procesar(CONTACTO, "ayuda") is ResultadoEscalado.NO_APLICA
    assert avisador.peticiones == []
    assert len(llamadas.consultas) == 1


@pytest.mark.parametrize("malo", [None, "", "no-uuid", 3, {}])
def test_contacto_invalido_no_toca_la_base(malo: Any) -> None:
    servicio, llamadas, avisador = _servicio()

    assert servicio.procesar(malo, "ayuda") is ResultadoEscalado.NO_APLICA
    assert llamadas.consultas == [] and avisador.peticiones == []


def test_carrera_con_el_fin_de_llamada_relee_una_vez_y_repite_como_fin() -> None:
    # E1 rechazada porque DISCONNECTED cerró la llamada entre la lectura y la
    # reclamación: la relectura ve `terminada` y se repite con `True`.
    servicio, llamadas, avisador = _servicio(
        lecturas=[(CALL_ID, False), (CALL_ID, True)],
        resultados=[ResultadoEscalado.YA_ESCALADA, ResultadoEscalado.LLAMADA],
    )

    assert servicio.procesar(CONTACTO, "riesgo") is ResultadoEscalado.LLAMADA
    assert avisador.peticiones == [
        (CALL_ID, "riesgo", False),
        (CALL_ID, "riesgo", True),
    ]
    assert len(llamadas.consultas) == 2


def test_ya_escalada_con_la_llamada_aun_en_curso_no_repite() -> None:
    servicio, llamadas, avisador = _servicio(
        lecturas=[(CALL_ID, False), (CALL_ID, False)],
        resultados=[ResultadoEscalado.YA_ESCALADA],
    )

    assert servicio.procesar(CONTACTO, "riesgo") is ResultadoEscalado.YA_ESCALADA
    assert len(avisador.peticiones) == 1
    assert len(llamadas.consultas) == 2


def test_la_relectura_no_se_fia_de_otra_llamada() -> None:
    servicio, _, avisador = _servicio(
        lecturas=[(CALL_ID, False), (OTRA, True)],
        resultados=[ResultadoEscalado.YA_ESCALADA],
    )

    assert servicio.procesar(CONTACTO, "riesgo") is ResultadoEscalado.YA_ESCALADA
    assert len(avisador.peticiones) == 1


def test_relectura_sin_llamada_devuelve_el_primer_resultado() -> None:
    servicio, _, avisador = _servicio(
        lecturas=[(CALL_ID, False), None],
        resultados=[ResultadoEscalado.YA_ESCALADA],
    )

    assert servicio.procesar(CONTACTO, "riesgo") is ResultadoEscalado.YA_ESCALADA
    assert len(avisador.peticiones) == 1


@pytest.mark.parametrize("terminada", [True, False])
def test_nunca_mas_de_dos_llamadas_a_escalar_checkin(terminada: bool) -> None:
    servicio, _, avisador = _servicio(
        lecturas=[(CALL_ID, terminada), (CALL_ID, True)],
        resultados=[ResultadoEscalado.YA_ESCALADA] * 5,
    )

    servicio.procesar(CONTACTO, "riesgo")

    assert len(avisador.peticiones) <= 2


def test_ya_escalada_con_la_llamada_terminada_no_relee() -> None:
    servicio, llamadas, avisador = _servicio(
        lecturas=[(CALL_ID, True)], resultados=[ResultadoEscalado.YA_ESCALADA]
    )

    assert servicio.procesar(CONTACTO, "riesgo") is ResultadoEscalado.YA_ESCALADA
    assert len(avisador.peticiones) == 1 and len(llamadas.consultas) == 1


def test_manda_la_base_no_la_pista() -> None:
    # El servicio ni conoce la pista del evento: usa el `call_id` de la base.
    servicio, _, avisador = _servicio(lecturas=[(OTRA, False)])

    servicio.procesar(CONTACTO, "ayuda")

    assert avisador.peticiones[0][0] == OTRA


def test_motivo_no_valido_se_devuelve_tal_cual() -> None:
    servicio, _, _ = _servicio(resultados=[ResultadoEscalado.MOTIVO_NO_VALIDO])

    assert servicio.procesar(CONTACTO, "x") is ResultadoEscalado.MOTIVO_NO_VALIDO


@pytest.mark.parametrize(
    "error", [ErrorBaseDatos("x"), EscaladoEnCurso("x"), ErrorConnect("x")]
)
def test_los_fallos_del_avisador_se_relanzan(error: Exception) -> None:
    servicio = ServicioEscaladoNova(
        LlamadasRecientesFalsas(), AvisadorFalso(error=error)
    )

    with pytest.raises(type(error)):
        servicio.procesar(CONTACTO, "riesgo")


def test_un_fallo_de_la_base_al_leer_se_relanza() -> None:
    llamadas = LlamadasRecientesFalsas(error=ErrorBaseDatos("x"))

    with pytest.raises(ErrorBaseDatos):
        ServicioEscaladoNova(llamadas, AvisadorFalso()).procesar(CONTACTO, "riesgo")


def test_una_carrera_con_fallo_en_la_repeticion_se_relanza() -> None:
    llamadas = LlamadasRecientesFalsas([(CALL_ID, False), (CALL_ID, True)])

    class Avisador(AvisadorFalso):
        def escalar_checkin(
            self, call_id: str, motivo: object, *, desde_fin_llamada: bool = False
        ) -> ResultadoEscalado:
            if desde_fin_llamada:
                raise EscaladoEnCurso("sigue")
            return ResultadoEscalado.YA_ESCALADA

    with pytest.raises(EscaladoEnCurso):
        ServicioEscaladoNova(llamadas, Avisador()).procesar(CONTACTO, "riesgo")


def test_los_logs_no_llevan_contacto_ni_call_id(caplog: Any) -> None:
    servicio, _, _ = _servicio(
        lecturas=[(CALL_ID, False), (CALL_ID, True)],
        resultados=[ResultadoEscalado.YA_ESCALADA, ResultadoEscalado.LLAMADA],
    )

    with caplog.at_level(logging.DEBUG):
        servicio.procesar(CONTACTO, "riesgo")

    assert CONTACTO not in caplog.text and CALL_ID not in caplog.text
