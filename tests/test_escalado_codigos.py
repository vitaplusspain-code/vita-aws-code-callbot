"""El código de salida llega al escalador y elige la frase exacta (sin genérico)."""

import pytest

from core.conversar_protocolo import escalada_de_salida
from core.escalar import ServicioEscalado
from core.fin_llamada import (
    CODIGO_SIN_RESPUESTA,
    Escalada,
    NivelEscalado,
    Resultado,
)
from core.lista_blanca import ListaBlanca
from core.motivos import FRASES_ESCALADO, texto_detalle_escalado
from core.protocolos.catalogo import PROTOCOLOS
from core.protocolos.modelo import Escalado
from core.puertos_checkin import DatosConversacion
from tests.dobles import CanalFalso
from tests.dobles_escalado import (
    CALL_ID,
    PERSONA,
    TELEFONO,
    RepositorioEscaladoFalso,
)

SALIDAS_QUE_ESCALAN = [
    (p, s)
    for p in PROTOCOLOS.values()
    for s in p.salidas
    if s.escalado is not Escalado.NONE
]


def _servicio() -> tuple[ServicioEscalado, RepositorioEscaladoFalso, CanalFalso]:
    repo = RepositorioEscaladoFalso()
    canal = CanalFalso()
    servicio = ServicioEscalado(
        repositorio=repo,
        canal=canal,
        lista_blanca=ListaBlanca(frozenset({TELEFONO})),
        nuevo_id=lambda: "99999999-9999-9999-9999-999999999999",
    )
    return servicio, repo, canal


def _detalle(canal: CanalFalso) -> str:
    ((_, mensaje),) = canal.llamadas
    return mensaje.detalle


@pytest.mark.parametrize(
    ("protocolo", "salida"),
    SALIDAS_QUE_ESCALAN,
    ids=[f"{p.codigo}-{s.codigo}" for p, s in SALIDAS_QUE_ESCALAN],
)
def test_cada_salida_que_escala_elige_su_frase(protocolo, salida) -> None:
    servicio, _, canal = _servicio()
    datos = DatosConversacion("Carmen", None, protocolo.proposito)  # type: ignore[arg-type]

    escalada = escalada_de_salida(datos, CALL_ID, salida)
    servicio.escalar(escalada)

    assert escalada.codigo_salida == salida.codigo
    assert escalada.codigo_texto_familiar == salida.codigo_texto_familiar
    urgente = escalada.nivel is NivelEscalado.FAMILY_URGENT
    esperado = texto_detalle_escalado(
        salida.codigo_texto_familiar, PERSONA, urgente=urgente
    )
    generico = texto_detalle_escalado(None, PERSONA, urgente=urgente)
    assert esperado != generico
    # El SSML del detalle lleva exactamente esa frase, no la genérica.
    assert _detalle(canal) == _ssml(esperado)


def _ssml(texto: str) -> str:
    from core.mensaje import construir_ssml

    return construir_ssml(texto)


@pytest.mark.parametrize("protocolo", list(PROTOCOLOS.values()), ids=lambda p: p.codigo)
def test_no_responde_sigue_eligiendo_p_no_response(protocolo) -> None:
    servicio, _, canal = _servicio()
    escalada = Escalada(
        CALL_ID,
        protocolo.proposito,
        Resultado.NO_ANSWER,
        True,
        nivel=NivelEscalado.FAMILY_URGENT,
        codigo_salida=CODIGO_SIN_RESPUESTA,
    )

    servicio.escalar(escalada)

    clave = f"{protocolo.codigo.lower()}_no_response"
    assert clave in FRASES_ESCALADO
    assert _detalle(canal) == _ssml(
        texto_detalle_escalado(clave, PERSONA, urgente=True)
    )
