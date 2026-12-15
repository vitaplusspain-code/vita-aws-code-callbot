"""`ServicioPruebas`: los tres carriles de `POST /pruebas`, con dobles."""

import json
from typing import Any

import pytest

from core.avisar import Desenlace, Resultado
from core.destinatario import Destinatario
from core.errores import (
    AvisoInvalido,
    CarrilNoDisponible,
    CompaniaYaHechaHoy,
    DatosInvalidos,
    ErrorBaseDatos,
    ErrorConnect,
    LlamadaEnCurso,
    PersonaNoEncontrada,
    TelefonoNoPermitido,
)
from core.lista_blanca import ListaBlanca
from core.pruebas import (
    VERSION_NOVA_PRUEBA,
    Carril,
    PersonaPrueba,
    ServicioPruebas,
    SolicitudPrueba,
    parsear_solicitud_json,
)
from tests.dobles_lanzador import CanalCheckinFalso
from tests.dobles_pruebas import AvisadorFalso, RepositorioPruebasFalso

PERSONA = "d3e00000-0000-4000-8000-000000000014"
MOVIL = "+447700900001"
MOVIL_FAMILIAR = "+447700900002"
FUERA = "+447700900099"
CALL_ID = "44444444-4444-4444-8444-444444444444"
ALERT_ID = "0b6f1c1e-4a52-4d0e-9d6a-1f2b3c4d5e6f"
FAMILIAR = Destinatario(
    contacto_id="22222222-2222-4222-8222-222222222222",
    nombre="Gabriela",
    telefono=MOVIL_FAMILIAR,
)


def _servicio(
    repo: RepositorioPruebasFalso | None = None,
    avisador: AvisadorFalso | None = None,
    canal: CanalCheckinFalso | None = None,
    permitidos: tuple[str, ...] = (MOVIL, MOVIL_FAMILIAR),
    protocolos: frozenset[str] = frozenset({"P2"}),
) -> ServicioPruebas:
    repo = repo if repo is not None else _repo()
    return ServicioPruebas(
        repositorio=repo,
        canal_nova=canal if canal is not None else CanalCheckinFalso(),
        avisar_alerta=avisador if avisador is not None else _avisador(),
        lista_blanca=ListaBlanca(frozenset(permitidos)),
        protocolos_activos=protocolos,
        nuevo_id=lambda: CALL_ID,
    )


def _repo(**cambios: Any) -> RepositorioPruebasFalso:
    repo = RepositorioPruebasFalso(
        personas={PERSONA: PersonaPrueba(PERSONA, MOVIL)},
        contactos={PERSONA: FAMILIAR},
        id_alerta=ALERT_ID,
    )
    for nombre, valor in cambios.items():
        setattr(repo, nombre, valor)
    return repo


def _avisador(resultado: Resultado = Resultado.LLAMADA) -> AvisadorFalso:
    return AvisadorFalso(Desenlace(resultado, contact_id="c-1"))


def _solicitud(carril: Carril) -> SolicitudPrueba:
    return SolicitudPrueba(persona_id=PERSONA, carril=carril)


# -- Solicitud ---------------------------------------------------------------


def test_los_carriles_son_los_tres_del_contrato() -> None:
    assert [c.value for c in Carril] == ["comprobacion", "emergencia", "compania"]


def test_solicitud_valida_normaliza_el_uuid() -> None:
    solicitud = SolicitudPrueba.model_validate(
        {"persona_id": PERSONA.upper(), "carril": "compania"}
    )

    assert solicitud.persona_id == PERSONA
    assert solicitud.carril is Carril.COMPANIA


@pytest.mark.parametrize(
    "datos",
    [
        {"persona_id": PERSONA},
        {"carril": "compania"},
        {"persona_id": PERSONA, "carril": "otro"},
        {"persona_id": PERSONA, "carril": 1},
        {"persona_id": "no-es-uuid", "carril": "compania"},
        {"persona_id": 5, "carril": "compania"},
        {"persona_id": PERSONA, "carril": "compania", "telefono": MOVIL},
        {"persona_id": None, "carril": None},
    ],
)
def test_solicitud_invalida_se_rechaza(datos: dict[str, Any]) -> None:
    with pytest.raises(ValueError, match="validation error"):
        SolicitudPrueba.model_validate(datos)


def test_parsear_cuerpo_valido() -> None:
    cuerpo = json.dumps({"persona_id": PERSONA, "carril": "emergencia"})

    assert parsear_solicitud_json(cuerpo) == _solicitud(Carril.EMERGENCIA)


@pytest.mark.parametrize(
    "cuerpo",
    [
        None,
        "",
        "no es json",
        "[]",
        "null",
        '{"persona_id": "x", "carril": "compania"}',
        json.dumps({"persona_id": PERSONA, "carril": "compania", "extra": 1}),
        f'{{"carril": "compania", "carril": "emergencia", "persona_id": "{PERSONA}"}}',
        json.dumps({"persona_id": PERSONA, "carril": "compania" + "a" * 2000}),
    ],
)
def test_parsear_cuerpo_invalido_es_aviso_invalido_sin_reflejarlo(
    cuerpo: str | None,
) -> None:
    with pytest.raises(AvisoInvalido) as info:
        parsear_solicitud_json(cuerpo)

    assert PERSONA not in str(info.value)


# -- Comprobación ------------------------------------------------------------


def test_comprobacion_crea_una_caida_y_avisa() -> None:
    repo, avisador = _repo(), _avisador()

    resultado = _servicio(repo, avisador).lanzar(_solicitud(Carril.COMPROBACION))

    assert repo.alertas == [(PERSONA, "fall")]
    assert avisador.alertas == [ALERT_ID]
    assert resultado.carril is Carril.COMPROBACION
    assert resultado.referencia == ALERT_ID
    assert resultado.resultado == "llamada"


def test_comprobacion_sin_p2_activo_no_esta_disponible_y_no_crea_nada() -> None:
    repo, avisador = _repo(), _avisador()
    servicio = _servicio(repo, avisador, protocolos=frozenset({"P3", "P4"}))

    with pytest.raises(CarrilNoDisponible):
        servicio.lanzar(_solicitud(Carril.COMPROBACION))

    assert repo.alertas == []
    assert avisador.alertas == []


def test_comprobacion_con_el_movil_fuera_de_la_lista_blanca_no_crea_nada() -> None:
    repo, avisador = _repo(), _avisador()
    servicio = _servicio(repo, avisador, permitidos=(MOVIL_FAMILIAR,))

    with pytest.raises(TelefonoNoPermitido):
        servicio.lanzar(_solicitud(Carril.COMPROBACION))

    assert repo.alertas == []
    assert avisador.alertas == []


def test_comprobacion_sin_movil_no_esta_disponible() -> None:
    repo = _repo(personas={PERSONA: PersonaPrueba(PERSONA, None)})

    with pytest.raises(CarrilNoDisponible):
        _servicio(repo).lanzar(_solicitud(Carril.COMPROBACION))

    assert repo.alertas == []


def test_sin_p2_no_se_lee_ni_la_persona() -> None:
    # Con la persona inexistente, gana el 409 del carril: se mira P2 primero.
    servicio = _servicio(_repo(personas={}), protocolos=frozenset())

    with pytest.raises(CarrilNoDisponible):
        servicio.lanzar(_solicitud(Carril.COMPROBACION))


def test_si_el_canal_falla_tras_crear_la_alerta_se_loguea_su_id(
    caplog: pytest.LogCaptureFixture,
) -> None:
    servicio = _servicio(avisador=_avisador(Resultado.FALLO_CANAL))

    with caplog.at_level("ERROR"), pytest.raises(ErrorConnect):
        servicio.lanzar(_solicitud(Carril.EMERGENCIA))

    registro = next(r for r in caplog.records if r.message == "prueba_canal_fallido")
    assert registro.alert_id == ALERT_ID
    assert MOVIL_FAMILIAR not in caplog.text


# -- Emergencia --------------------------------------------------------------


def test_emergencia_crea_un_sos_y_avisa() -> None:
    repo, avisador = _repo(), _avisador(Resultado.LLAMADA_SIN_REGISTRO)

    resultado = _servicio(repo, avisador, protocolos=frozenset()).lanzar(
        _solicitud(Carril.EMERGENCIA)
    )

    assert repo.alertas == [(PERSONA, "sos")]
    assert avisador.alertas == [ALERT_ID]
    assert resultado.carril is Carril.EMERGENCIA
    assert resultado.referencia == ALERT_ID
    assert resultado.resultado == "llamada_sin_registro"


def test_emergencia_mira_la_lista_blanca_del_familiar_no_la_del_mayor() -> None:
    repo, avisador = _repo(), _avisador()
    servicio = _servicio(repo, avisador, permitidos=(MOVIL,))

    with pytest.raises(TelefonoNoPermitido):
        servicio.lanzar(_solicitud(Carril.EMERGENCIA))

    assert repo.alertas == []
    assert avisador.alertas == []


def test_emergencia_sin_contacto_de_prioridad_1_no_esta_disponible() -> None:
    repo = _repo(contactos={})

    with pytest.raises(CarrilNoDisponible):
        _servicio(repo).lanzar(_solicitud(Carril.EMERGENCIA))

    assert repo.alertas == []


def test_el_resultado_del_aviso_se_devuelve_tal_cual() -> None:
    avisador = _avisador(Resultado.SIN_CONSENTIMIENTO)

    resultado = _servicio(avisador=avisador).lanzar(_solicitud(Carril.EMERGENCIA))

    assert resultado.resultado == "sin_consentimiento"


@pytest.mark.parametrize(
    "fallo", [Resultado.FALLO_CANAL, Resultado.FALLO_CANAL_SIN_REGISTRO]
)
def test_si_el_canal_falla_es_error_connect(fallo: Resultado) -> None:
    with pytest.raises(ErrorConnect):
        _servicio(avisador=_avisador(fallo)).lanzar(_solicitud(Carril.EMERGENCIA))


def test_datos_mal_formados_de_la_alerta_son_datos_invalidos() -> None:
    avisador = AvisadorFalso(desenlace=None)

    with pytest.raises(DatosInvalidos):
        _servicio(avisador=avisador).lanzar(_solicitud(Carril.COMPROBACION))


# -- Compañía ----------------------------------------------------------------


def test_compania_reserva_y_llama_con_el_flujo_nova() -> None:
    repo, canal = _repo(), CanalCheckinFalso()

    resultado = _servicio(repo, canal=canal).lanzar(_solicitud(Carril.COMPANIA))

    assert repo.reservas == [(CALL_ID, PERSONA, MOVIL)]
    assert canal.llamadas == [(MOVIL, CALL_ID)]
    assert repo.contactos_registrados == [(CALL_ID, "contacto-1")]
    assert resultado.carril is Carril.COMPANIA
    assert resultado.referencia == CALL_ID
    assert resultado.resultado == "llamada"


def test_compania_no_necesita_p2_ni_protocolos() -> None:
    resultado = _servicio(protocolos=frozenset()).lanzar(_solicitud(Carril.COMPANIA))

    assert resultado.resultado == "llamada"


def test_la_version_de_la_reserva_de_prueba_es_nova_v1_prueba() -> None:
    assert VERSION_NOVA_PRUEBA == "nova-v1-prueba"


def test_compania_con_el_movil_fuera_de_la_lista_blanca_no_reserva() -> None:
    repo, canal = _repo(), CanalCheckinFalso()

    with pytest.raises(TelefonoNoPermitido):
        _servicio(repo, canal=canal, permitidos=(MOVIL_FAMILIAR,)).lanzar(
            _solicitud(Carril.COMPANIA)
        )

    assert repo.reservas == []
    assert canal.llamadas == []


def test_compania_repetida_hoy_es_409() -> None:
    repo, canal = _repo(companias_hoy={PERSONA}), CanalCheckinFalso()

    with pytest.raises(CompaniaYaHechaHoy):
        _servicio(repo, canal=canal).lanzar(_solicitud(Carril.COMPANIA))

    assert canal.llamadas == []


def test_compania_sin_reserva_posible_no_llama() -> None:
    repo, canal = _repo(reserva_posible=False), CanalCheckinFalso()

    with pytest.raises(CarrilNoDisponible):
        _servicio(repo, canal=canal).lanzar(_solicitud(Carril.COMPANIA))

    assert canal.llamadas == []


def test_compania_con_fallo_del_canal_marca_la_fila_y_es_error_connect() -> None:
    repo = _repo()
    canal = CanalCheckinFalso(error=ErrorConnect("x"))

    with pytest.raises(ErrorConnect):
        _servicio(repo, canal=canal).lanzar(_solicitud(Carril.COMPANIA))

    assert repo.fallos == [(CALL_ID, ErrorConnect.codigo)]


def test_compania_sin_poder_guardar_el_contacto_avisa_de_ello() -> None:
    class _Repo(RepositorioPruebasFalso):
        def registrar_contacto(self, call_id: str, contact_id: str) -> None:
            raise ErrorBaseDatos("x")

    repo = _Repo(
        personas={PERSONA: PersonaPrueba(PERSONA, MOVIL)}, contactos={PERSONA: FAMILIAR}
    )

    resultado = _servicio(repo).lanzar(_solicitud(Carril.COMPANIA))

    assert resultado.resultado == "llamada_sin_registro"


# -- Comunes -----------------------------------------------------------------


@pytest.mark.parametrize("carril", list(Carril))
def test_persona_desconocida_es_persona_no_encontrada(carril: Carril) -> None:
    with pytest.raises(PersonaNoEncontrada):
        _servicio(_repo(personas={})).lanzar(_solicitud(carril))


@pytest.mark.parametrize("carril", list(Carril))
def test_con_una_llamada_en_curso_no_se_lanza_otra(carril: Carril) -> None:
    repo, avisador, canal = (
        _repo(en_curso={PERSONA}),
        _avisador(),
        CanalCheckinFalso(),
    )

    with pytest.raises(LlamadaEnCurso):
        _servicio(repo, avisador, canal).lanzar(_solicitud(carril))

    assert repo.alertas == []
    assert repo.reservas == []
    assert avisador.alertas == []
    assert canal.llamadas == []


@pytest.mark.parametrize("carril", list(Carril))
def test_la_lista_blanca_vacia_no_permite_nada(carril: Carril) -> None:
    repo = _repo()

    with pytest.raises(TelefonoNoPermitido):
        _servicio(repo, permitidos=()).lanzar(_solicitud(carril))

    assert repo.alertas == []
    assert repo.reservas == []
