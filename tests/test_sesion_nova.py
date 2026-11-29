import logging
from typing import Any

import pytest

from core.checkin_guion import Trato
from core.datos_sesion import datos_de_sesion
from core.errores import ErrorBaseDatos, ErrorConnect
from core.escalar import ResultadoEscalado
from core.sesion_nova import (
    LlamadaNova,
    ResultadoHerramienta,
    ResultadoSesion,
    ServicioDatosSesion,
    ServicioHerramientas,
)
from core.tipos import es_uuid
from tests.dobles_nova import (
    CALL_ID,
    CONTACTO,
    AvisadorFalso,
    RepositorioNovaFalso,
    SesionFalsa,
)

AJENO = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"


def _sesion(
    repo: RepositorioNovaFalso | None = None, sesion: SesionFalsa | None = None
) -> tuple[ServicioDatosSesion, RepositorioNovaFalso, SesionFalsa]:
    repo = repo or RepositorioNovaFalso()
    sesion = sesion or SesionFalsa()
    return ServicioDatosSesion(repo, sesion), repo, sesion


def test_datos_de_sesion_con_contacto_lo_normaliza() -> None:
    datos = datos_de_sesion(nombre="Ana", trato="tu", contacto=CONTACTO.upper())

    assert datos["contacto"] == CONTACTO
    assert set(datos) == {"nombre", "trato", "gustos", "rutinas", "contacto"}


def test_datos_de_sesion_sin_contacto_no_lleva_la_clave() -> None:
    assert "contacto" not in datos_de_sesion(nombre="Ana", trato="tu")


@pytest.mark.parametrize("malo", ["", "no-uuid", "{" + CONTACTO + "}"])
def test_datos_de_sesion_rechaza_contacto_mal_formado(malo: str) -> None:
    with pytest.raises(ValueError):
        datos_de_sesion(nombre="Ana", trato="tu", contacto=malo)


@pytest.mark.parametrize("valor", [CONTACTO, CONTACTO.upper()])
def test_es_uuid_acepta_canonicos(valor: str) -> None:
    assert es_uuid(valor)


@pytest.mark.parametrize("valor", [None, 5, "", "x", CONTACTO + "0", [CONTACTO]])
def test_es_uuid_rechaza_lo_demas(valor: object) -> None:
    assert not es_uuid(valor)


def test_preparar_marca_contestada_y_escribe_la_sesion() -> None:
    servicio, repo, sesion = _sesion()

    assert servicio.preparar(CONTACTO) is ResultadoSesion.OK
    assert repo.marcadas == [(CALL_ID, CONTACTO)]
    assert repo.orden.index("marcar_contestada") > repo.orden.index("llamada_en_curso")
    [(contacto, datos)] = sesion.escritas
    assert contacto == CONTACTO
    assert datos == {
        "nombre": "Carmen",
        "trato": "tú",
        "gustos": "la huerta",
        "rutinas": "",
        "contacto": CONTACTO,
    }


def test_preparar_acepta_uuid_en_mayusculas() -> None:
    servicio, _, sesion = _sesion()

    assert servicio.preparar(CONTACTO.upper()) is ResultadoSesion.OK
    assert sesion.escritas[0][0] == CONTACTO


def test_contacto_ajeno_es_sin_llamada_y_no_escribe() -> None:
    servicio, repo, sesion = _sesion()

    assert servicio.preparar(AJENO) is ResultadoSesion.SIN_LLAMADA
    assert repo.marcadas == [] and sesion.escritas == []


def test_llamada_cerrada_es_sin_llamada() -> None:
    servicio, _, sesion = _sesion(RepositorioNovaFalso(llamada=None))

    assert servicio.preparar(CONTACTO) is ResultadoSesion.SIN_LLAMADA
    assert sesion.escritas == []


@pytest.mark.parametrize("malo", [None, "", "x", 7])
def test_contacto_mal_formado_no_toca_la_base(malo: object) -> None:
    servicio, repo, _ = _sesion()

    assert servicio.preparar(malo) is ResultadoSesion.SIN_LLAMADA
    assert repo.orden == []


def test_fallo_de_qconnect_es_error_sin_lanzar(caplog: Any) -> None:
    servicio, _, _ = _sesion(sesion=SesionFalsa(ErrorConnect("Carmen secreto")))

    with caplog.at_level(logging.ERROR):
        assert servicio.preparar(CONTACTO) is ResultadoSesion.ERROR
    assert "Carmen" not in caplog.text and "secreto" not in caplog.text
    assert [r.tipo for r in caplog.records if hasattr(r, "tipo")] == ["ErrorConnect"]


def test_fallo_de_la_base_es_error() -> None:
    repo = RepositorioNovaFalso(errores={"marcar_contestada": ErrorBaseDatos("x")})
    servicio, _, sesion = _sesion(repo)

    assert servicio.preparar(CONTACTO) is ResultadoSesion.ERROR
    assert sesion.escritas == []


def test_nombre_vacio_tras_limpiar_es_error() -> None:
    llamada = LlamadaNova(CALL_ID, "<>", Trato.TU, None, None)
    servicio, _, sesion = _sesion(RepositorioNovaFalso(llamada=llamada))

    assert servicio.preparar(CONTACTO) is ResultadoSesion.ERROR
    assert sesion.escritas == []


def test_llamada_nova_no_muestra_datos_en_repr() -> None:
    assert "Carmen" not in repr(RepositorioNovaFalso().llamada)


def _herramientas(
    avisador: AvisadorFalso | None = None, repo: RepositorioNovaFalso | None = None
) -> tuple[ServicioHerramientas, AvisadorFalso, RepositorioNovaFalso]:
    avisador = avisador or AvisadorFalso()
    repo = repo or RepositorioNovaFalso()
    return ServicioHerramientas(repo, avisador), avisador, repo


@pytest.mark.parametrize(
    ("escalado", "esperado"),
    [
        (ResultadoEscalado.LLAMADA, ResultadoHerramienta.AVISADO),
        (ResultadoEscalado.LLAMADA_SIN_REGISTRO, ResultadoHerramienta.AVISADO),
        (ResultadoEscalado.YA_ESCALADA, ResultadoHerramienta.AVISADO),
        (ResultadoEscalado.YA_AVISADA, ResultadoHerramienta.AVISADO),
        (ResultadoEscalado.NO_APLICA, ResultadoHerramienta.NO_APLICA),
        (ResultadoEscalado.MOTIVO_NO_VALIDO, ResultadoHerramienta.NO_APLICA),
        (ResultadoEscalado.SIN_CONTACTO, ResultadoHerramienta.NO_APLICA),
        (ResultadoEscalado.FUERA_LISTA_BLANCA, ResultadoHerramienta.NO_APLICA),
        (ResultadoEscalado.INTENTOS_AGOTADOS, ResultadoHerramienta.NO_APLICA),
    ],
)
def test_escalar_traduce_el_resultado(
    escalado: ResultadoEscalado, esperado: ResultadoHerramienta
) -> None:
    servicio, avisador, _ = _herramientas(AvisadorFalso(escalado))

    assert servicio.escalar(CONTACTO, "ayuda") is esperado
    assert avisador.peticiones == [(CALL_ID, "ayuda")]


def test_escalar_pasa_el_motivo_tal_cual_y_el_core_decide() -> None:
    servicio, avisador, _ = _herramientas(
        AvisadorFalso(ResultadoEscalado.MOTIVO_NO_VALIDO)
    )

    assert servicio.escalar(CONTACTO, "inventado") is ResultadoHerramienta.NO_APLICA
    assert avisador.peticiones == [(CALL_ID, "inventado")]


def test_escalar_contacto_ajeno_no_escala() -> None:
    servicio, avisador, _ = _herramientas()

    assert servicio.escalar(AJENO, "ayuda") is ResultadoHerramienta.NO_APLICA
    assert avisador.peticiones == []


def test_escalar_llamada_cerrada_no_escala() -> None:
    servicio, avisador, _ = _herramientas(repo=RepositorioNovaFalso(llamada=None))

    assert servicio.escalar(CONTACTO, "ayuda") is ResultadoHerramienta.NO_APLICA
    assert avisador.peticiones == []


@pytest.mark.parametrize("malo", [None, "", "no-es-uuid", CONTACTO + "x", 3, {}])
def test_escalar_uuid_mal_formado_no_toca_la_base(malo: object) -> None:
    servicio, avisador, repo = _herramientas()

    assert servicio.escalar(malo, "ayuda") is ResultadoHerramienta.NO_APLICA
    assert repo.orden == [] and avisador.peticiones == []


@pytest.mark.parametrize("origen", ["avisador", "base"])
def test_escalar_fallo_es_error_sin_datos(origen: str, caplog: Any) -> None:
    if origen == "avisador":
        servicio, _, _ = _herramientas(AvisadorFalso(error=ErrorConnect("Carmen")))
    else:
        repo = RepositorioNovaFalso(errores={"call_id_en_curso": ErrorBaseDatos("x")})
        servicio, _, _ = _herramientas(repo=repo)

    with caplog.at_level(logging.ERROR):
        assert servicio.escalar(CONTACTO, "ayuda") is ResultadoHerramienta.ERROR
    assert "Carmen" not in caplog.text


def test_sin_tiempo_suficiente_no_hace_la_siguiente_llamada() -> None:
    repo, sesion = RepositorioNovaFalso(), SesionFalsa()
    restantes = iter([8000, 6000, 1000])  # tras marcar contestada quedan 1 s
    servicio = ServicioDatosSesion(repo, sesion)

    resultado = servicio.preparar(CONTACTO, lambda: next(restantes))

    assert resultado is ResultadoSesion.ERROR
    assert repo.orden == ["llamada_en_curso", "marcar_contestada"]
    assert sesion.escritas == []


def test_sin_tiempo_para_la_primera_llamada_no_toca_nada() -> None:
    repo, sesion = RepositorioNovaFalso(), SesionFalsa()

    resultado = ServicioDatosSesion(repo, sesion).preparar(CONTACTO, lambda: 1499)

    assert resultado is ResultadoSesion.ERROR
    assert repo.orden == [] and sesion.escritas == []


def test_con_tiempo_de_sobra_sigue_igual() -> None:
    servicio, _, sesion = _sesion()

    assert servicio.preparar(CONTACTO, lambda: 8000) is ResultadoSesion.OK
    assert len(sesion.escritas) == 1
