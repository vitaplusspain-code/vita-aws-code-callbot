from dataclasses import replace

import pytest

from core.checkin_guion import TipoRespuesta
from core.errores import ProtocoloInvalido
from core.protocolos.modelo import Escalado, Nodo, Protocolo, Salida
from core.protocolos.validacion import MAX_PREGUNTAS_POR_CAMINO, validar
from core.riesgo import TipoRiesgo


def _salida(codigo: str, escalado: Escalado = Escalado.NONE) -> Salida:
    urgente = escalado is Escalado.FAMILY_URGENT
    return Salida(
        codigo=codigo,
        escalado=escalado,
        validacion_humana=urgente,
        emergencias_si_procede=urgente,
        cierre_tu="Llama al 112. Hasta luego." if urgente else "Adiós. Hasta luego.",
        cierre_usted="Llame al 112. Hasta luego." if urgente else "Adiós. Hasta luego.",
        codigo_texto_familiar=f"t_{codigo}" if escalado is not Escalado.NONE else None,
    )


def _nodo(id_: str, si: str, no: str, **cambios: object) -> Nodo:
    base = Nodo(
        id=id_,
        indicador=f"ind_{id_}",
        tipo=TipoRespuesta.SI_NO,
        texto_tu="¿Va bien?",
        texto_usted="¿Va bien?",
        transiciones={"si": si, "no": no},
        si_no_entiende="urgente",
    )
    return replace(base, **cambios)


def _protocolo(**cambios: object) -> Protocolo:
    base = Protocolo(
        codigo="PX",
        proposito="protocol_x",
        version="px-v1",
        intro_tu="Hola.",
        intro_usted="Hola.",
        inicial="a",
        nodos=(_nodo("a", "b", "fin_ok"), _nodo("b", "fin_ok", "urgente")),
        salidas=(
            _salida("fin_ok"),
            _salida("urgente", Escalado.FAMILY_URGENT),
        ),
        salida_riesgo="urgente",
        salida_error="urgente",
    )
    return replace(base, **cambios)


def _cadena(longitud: int) -> tuple[Nodo, ...]:
    ids = [f"n{i}" for i in range(longitud)]
    return tuple(
        _nodo(ids[i], ids[i + 1] if i + 1 < longitud else "fin_ok", "urgente")
        for i in range(longitud)
    )


def test_un_protocolo_correcto_se_devuelve_tal_cual() -> None:
    protocolo = _protocolo()

    assert validar(protocolo) is protocolo


def test_el_modelo_expone_nodos_y_salidas_por_id() -> None:
    protocolo = _protocolo()

    assert protocolo.nodo("a").id == "a"
    assert protocolo.salida("fin_ok").codigo == "fin_ok"
    assert protocolo.tiene_nodo("b")
    assert not protocolo.tiene_nodo("zzz")


def test_las_transiciones_no_se_pueden_mutar() -> None:
    nodo = _nodo("a", "b", "fin_ok")

    with pytest.raises(TypeError):
        nodo.transiciones["si"] = "otro"  # type: ignore[index]


def test_destino_inexistente() -> None:
    malo = _nodo("a", "no_existe", "fin_ok")

    with pytest.raises(ProtocoloInvalido, match="destino"):
        validar(_protocolo(nodos=(malo, _nodo("b", "fin_ok", "urgente"))))


def test_si_no_entiende_inexistente() -> None:
    malo = _nodo("a", "b", "fin_ok", si_no_entiende="no_existe")

    with pytest.raises(ProtocoloInvalido, match="destino"):
        validar(_protocolo(nodos=(malo, _nodo("b", "fin_ok", "urgente"))))


def test_ciclo() -> None:
    nodos = (_nodo("a", "b", "fin_ok"), _nodo("b", "a", "urgente"))

    with pytest.raises(ProtocoloInvalido, match="ciclo"):
        validar(_protocolo(nodos=nodos))


def test_nodo_inalcanzable() -> None:
    nodos = (
        _nodo("a", "fin_ok", "urgente"),
        _nodo("b", "fin_ok", "urgente"),
    )

    with pytest.raises(ProtocoloInvalido, match="alcanzable"):
        validar(_protocolo(nodos=nodos))


def test_demasiadas_preguntas_en_un_camino() -> None:
    nodos = _cadena(MAX_PREGUNTAS_POR_CAMINO + 1)

    with pytest.raises(ProtocoloInvalido, match="preguntas"):
        validar(_protocolo(inicial="n0", nodos=nodos))


def test_el_maximo_de_preguntas_es_valido() -> None:
    nodos = _cadena(MAX_PREGUNTAS_POR_CAMINO)

    validar(_protocolo(inicial="n0", nodos=nodos))


def test_nodo_inicial_inexistente() -> None:
    with pytest.raises(ProtocoloInvalido, match="inicial"):
        validar(_protocolo(inicial="zzz"))


def test_transiciones_incompletas_para_si_no() -> None:
    incompleto = _nodo("a", "b", "fin_ok", transiciones={"si": "b"})

    with pytest.raises(ProtocoloInvalido, match="transiciones"):
        validar(_protocolo(nodos=(incompleto, _nodo("b", "fin_ok", "urgente"))))


def test_tipo_de_respuesta_no_admitido() -> None:
    libre = _nodo("a", "b", "fin_ok", tipo=TipoRespuesta.TEXTO_LIBRE)

    with pytest.raises(ProtocoloInvalido, match="tipo"):
        validar(_protocolo(nodos=(libre, _nodo("b", "fin_ok", "urgente"))))


def test_id_repetido_o_igual_a_un_codigo_de_salida() -> None:
    repetido = (_nodo("a", "fin_ok", "urgente"), _nodo("a", "fin_ok", "urgente"))
    chocan = (_nodo("fin_ok", "urgente", "urgente"),)

    with pytest.raises(ProtocoloInvalido, match="repetido"):
        validar(_protocolo(nodos=repetido))
    with pytest.raises(ProtocoloInvalido, match="repetido"):
        validar(_protocolo(inicial="fin_ok", nodos=chocan))


@pytest.mark.parametrize(
    "riesgo", [TipoRiesgo.CHEST_PAIN, TipoRiesgo.BREATHING, TipoRiesgo.SELF_HARM]
)
def test_nunca_se_absorben_los_riesgos_graves(riesgo: TipoRiesgo) -> None:
    malo = _nodo("a", "b", "fin_ok", riesgos_absorbidos=frozenset({riesgo}))

    with pytest.raises(ProtocoloInvalido, match="absorb"):
        validar(_protocolo(nodos=(malo, _nodo("b", "fin_ok", "urgente"))))


def test_salida_de_riesgo_o_error_inexistente_o_no_urgente() -> None:
    with pytest.raises(ProtocoloInvalido, match="riesgo"):
        validar(_protocolo(salida_riesgo="zzz"))
    with pytest.raises(ProtocoloInvalido, match="error"):
        validar(_protocolo(salida_error="fin_ok"))


def test_escalado_sin_texto_para_el_familiar() -> None:
    sin_texto = replace(
        _salida("urgente", Escalado.FAMILY_URGENT), codigo_texto_familiar=None
    )

    with pytest.raises(ProtocoloInvalido, match="familiar"):
        validar(_protocolo(salidas=(_salida("fin_ok"), sin_texto)))


def test_salida_urgente_sin_112() -> None:
    sin_112 = replace(
        _salida("urgente", Escalado.FAMILY_URGENT), cierre_tu="Adiós. Hasta luego."
    )

    with pytest.raises(ProtocoloInvalido, match="112"):
        validar(_protocolo(salidas=(_salida("fin_ok"), sin_112)))


def test_salida_con_cierre_vacio_o_codigo_repetido() -> None:
    vacia = replace(_salida("fin_ok"), cierre_usted=" ")
    urgente = _salida("urgente", Escalado.FAMILY_URGENT)

    with pytest.raises(ProtocoloInvalido, match="cierre"):
        validar(_protocolo(salidas=(vacia, urgente)))
    with pytest.raises(ProtocoloInvalido, match="repetido"):
        validar(_protocolo(salidas=(urgente, urgente)))


def test_nodo_sin_texto() -> None:
    mudo = _nodo("a", "b", "fin_ok", texto_tu="")

    with pytest.raises(ProtocoloInvalido, match="texto"):
        validar(_protocolo(nodos=(mudo, _nodo("b", "fin_ok", "urgente"))))


def test_la_salida_de_riesgo_exige_validacion_humana_y_emergencias() -> None:
    sin_validacion = replace(
        _salida("urgente", Escalado.FAMILY_URGENT),
        validacion_humana=False,
        emergencias_si_procede=False,
    )

    with pytest.raises(ProtocoloInvalido, match="riesgo"):
        validar(_protocolo(salidas=(_salida("fin_ok"), sin_validacion)))
