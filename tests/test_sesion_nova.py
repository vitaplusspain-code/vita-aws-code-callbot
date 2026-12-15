import logging
from typing import Any

import pytest

from core.checkin_guion import Trato
from core.datos_sesion import datos_de_sesion
from core.errores import ErrorBaseDatos, ErrorConnect
from core.sesion_nova import (
    MARGEN_DESPERTAR_MS,
    MARGEN_MS,
    LlamadaNova,
    OrigenEscalado,
    ResultadoHerramienta,
    ResultadoSesion,
    ServicioDatosSesion,
    ServicioHerramientas,
)
from core.tipos import es_uuid
from tests.dobles_nova import (
    CALL_ID,
    CONTACTO,
    ColaFalsa,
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
    cola: ColaFalsa | None = None,
) -> tuple[ServicioHerramientas, ColaFalsa]:
    cola = cola or ColaFalsa()
    return ServicioHerramientas(cola), cola


@pytest.mark.parametrize("motivo", ["riesgo", "ayuda", "caida", "malestar"])
def test_escalar_encola_y_responde_en_curso(motivo: str) -> None:
    servicio, cola = _herramientas()

    resultado = servicio.escalar(CONTACTO.upper(), motivo)

    assert resultado is ResultadoHerramienta.EN_CURSO
    assert cola.encoladas == [(CONTACTO, motivo, None, "flujo")]


def test_escalar_lleva_el_origen_y_la_pista_del_call_id() -> None:
    servicio, cola = _herramientas()

    servicio.escalar(CONTACTO, "ayuda", OrigenEscalado.MCP, CALL_ID.upper())

    assert cola.encoladas == [(CONTACTO, "ayuda", CALL_ID, "mcp")]


@pytest.mark.parametrize("pista", ["no-uuid", "", 5, {}, None])
def test_escalar_descarta_una_pista_invalida(pista: object) -> None:
    servicio, cola = _herramientas()

    assert servicio.escalar(CONTACTO, "ayuda", call_id=pista) is (
        ResultadoHerramienta.EN_CURSO
    )
    assert cola.encoladas[0][2] is None


@pytest.mark.parametrize("motivo", ["inventado", "", "RIESGO", None, 3, "ayuda "])
def test_escalar_motivo_invalido_no_encola(motivo: object) -> None:
    servicio, cola = _herramientas()

    assert servicio.escalar(CONTACTO, motivo) is ResultadoHerramienta.NO_APLICA
    assert cola.encoladas == []


@pytest.mark.parametrize("malo", [None, "", "no-es-uuid", CONTACTO + "x", 3, {}])
def test_escalar_uuid_mal_formado_no_encola(malo: object) -> None:
    servicio, cola = _herramientas()

    assert servicio.escalar(malo, "ayuda") is ResultadoHerramienta.NO_APLICA
    assert cola.encoladas == []


def test_escalar_si_falla_el_encolado_es_error_sin_datos(caplog: Any) -> None:
    servicio, _ = _herramientas(ColaFalsa(error_encolar=ErrorConnect("Carmen")))

    with caplog.at_level(logging.ERROR):
        assert servicio.escalar(CONTACTO, "ayuda") is ResultadoHerramienta.ERROR
    assert "Carmen" not in caplog.text and CONTACTO not in caplog.text
    assert [r.tipo for r in caplog.records if hasattr(r, "tipo")] == ["ErrorConnect"]


def test_en_curso_es_un_resultado_cerrado_y_avisado_se_conserva() -> None:
    assert ResultadoHerramienta.EN_CURSO.value == "en_curso"
    assert {r.value for r in ResultadoHerramienta} == {
        "en_curso",
        "avisado",
        "no_aplica",
        "error",
    }


def test_preparar_despierta_antes_de_leer_la_base() -> None:
    cola, repo = ColaFalsa(), RepositorioNovaFalso()
    servicio = ServicioDatosSesion(repo, SesionFalsa(), cola)

    assert servicio.preparar(CONTACTO.upper()) is ResultadoSesion.OK
    assert cola.despertadas == [CONTACTO]


def test_preparar_no_despierta_con_un_contacto_invalido() -> None:
    cola = ColaFalsa()
    servicio = ServicioDatosSesion(RepositorioNovaFalso(), SesionFalsa(), cola)

    assert servicio.preparar("x") is ResultadoSesion.SIN_LLAMADA
    assert cola.despertadas == []


def test_un_fallo_al_despertar_no_cambia_el_resultado(caplog: Any) -> None:
    cola = ColaFalsa(error_despertar=ErrorConnect("Carmen"))
    servicio = ServicioDatosSesion(RepositorioNovaFalso(), SesionFalsa(), cola)

    with caplog.at_level(logging.WARNING):
        assert servicio.preparar(CONTACTO) is ResultadoSesion.OK
    assert "Carmen" not in caplog.text


def test_sin_cola_preparar_sigue_funcionando() -> None:
    servicio, _, _ = _sesion()

    assert servicio.preparar(CONTACTO) is ResultadoSesion.OK


def test_sin_tiempo_no_despierta() -> None:
    cola = ColaFalsa()
    servicio = ServicioDatosSesion(RepositorioNovaFalso(), SesionFalsa(), cola)

    assert servicio.preparar(CONTACTO, lambda: 100) is ResultadoSesion.ERROR
    assert cola.despertadas == []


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


def test_despierta_solo_si_queda_margen_para_el_despertar_y_el_resto() -> None:
    for restante, despierta in (
        (8000, True),
        (MARGEN_DESPERTAR_MS, True),
        (2400, False),
    ):
        cola, repo = ColaFalsa(), RepositorioNovaFalso()
        servicio = ServicioDatosSesion(repo, SesionFalsa(), cola)

        servicio.preparar(CONTACTO, lambda restante=restante: restante)  # type: ignore[misc]

        assert bool(cola.despertadas) is despierta, restante


def test_sin_margen_para_despertar_se_sigue_con_la_sesion() -> None:
    # Cada comprobacion ve menos tiempo: 2400 ms al empezar no alcanza para
    # despertar (1 s) y todavia dejar margen, pero la sesion se escribe igual.
    restantes = iter([2400, 2300, 2200])
    cola, repo, sesion = ColaFalsa(), RepositorioNovaFalso(), SesionFalsa()

    resultado = ServicioDatosSesion(repo, sesion, cola).preparar(
        CONTACTO, lambda: next(restantes)
    )

    assert resultado is ResultadoSesion.OK
    assert cola.despertadas == [] and len(sesion.escritas) == 1


def test_el_margen_del_despertar_reserva_el_peor_caso_del_despertar() -> None:
    assert MARGEN_DESPERTAR_MS >= MARGEN_MS + 1000
