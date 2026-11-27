"""Motor de protocolos: turnos, riesgo, estado y errores (con P2 real)."""

from dataclasses import replace

import pytest

from core.checkin_guion import TipoRespuesta, Trato
from core.errores import EstadoInvalido
from core.interprete import InterpreteReglas
from core.protocolos.catalogo import PROTOCOLOS, protocolo_de_atributos
from core.protocolos.modelo import Escalado
from core.protocolos.motor import (
    FIN,
    MAX_FALLOS,
    EstadoProtocolo,
    TurnoProtocolo,
    avanzar,
    hay_estado,
    iniciar,
)
from core.protocolos.p2_caida import P2_CAIDA
from core.protocolos.p3_inactividad import P3_INACTIVIDAD
from core.riesgo import TipoRiesgo

_TODOS = tuple(PROTOCOLOS.values())
_REGLAS = InterpreteReglas()


class _Roto:
    def interpretar_tipo(self, *_: object, **__: object) -> str | None:
        raise RuntimeError("fallo del intérprete")


class _Inventa:
    def interpretar_tipo(self, *_: object, **__: object) -> str | None:
        return "peor"


def _conversar(
    protocolo=P2_CAIDA, frases=(), *, trato=Trato.TU, interprete=_REGLAS
) -> list[TurnoProtocolo]:
    """Primer texto a `iniciar`; el resto a `avanzar`."""
    turnos = [iniciar(protocolo, "Ana", trato, frases[0] if frases else "")]
    for frase in frases[1:]:
        turnos.append(
            avanzar(protocolo, turnos[-1].estado, frase, interprete, "Ana", trato)
        )
    return turnos


# ---- Tabla frase -> salida de P2 ------------------------------------------

_TABLA_P2 = [
    pytest.param(("sí", "no me he caído"), "no_fall", id="S1-no-me-he-caido"),
    pytest.param(("sí", "no"), "no_fall", id="S1-no"),
    pytest.param(
        ("sí", "sí, me he caído", "sí puedo levantarme", "bien", "no"),
        "fall_ok",
        id="S2-bien-sin-ayuda",
    ),
    pytest.param(
        (
            "sí",
            "me caí en el baño",
            "ya me he levantado",
            "regular",
            "no necesito ayuda",
        ),
        "fall_ok",
        id="S2-regular-sin-ayuda",
    ),
    pytest.param(
        ("sí", "sí", "puedo levantarme", "bien", "sí necesito ayuda"),
        "fall_help",
        id="S3-necesita-ayuda",
    ),
    pytest.param(
        ("sí", "me he caído", "me puedo levantar", "regular", "sí"),
        "fall_help",
        id="S3-regular-con-ayuda",
    ),
    pytest.param(
        ("sí", "sí me he caído", "no puedo levantarme"),
        "fall_cannot_get_up",
        id="S4-no-puede-levantarse",
    ),
    pytest.param(
        ("sí", "me he caído", "estoy en el suelo"),
        "fall_cannot_get_up",
        id="S4-en-el-suelo",
    ),
    pytest.param(
        ("sí", "sí", "no"),
        "fall_cannot_get_up",
        id="S4-no-sin-mas",
    ),
    pytest.param(
        ("sí", "sí, me he caído", "sí puedo", "mal"),
        "fall_unwell",
        id="S5-mal",
    ),
    pytest.param(
        ("sí", "sí", "sí", "me encuentro muy mal"),
        "fall_unwell",
        id="S5-muy-mal-es-riesgo",
    ),
    pytest.param(("sí", "", ""), "no_response", id="S6-silencio-en-caido"),
    pytest.param(
        ("sí", "bla bla", "ñam ñam"), "no_response", id="S6-no-entiende-en-caido"
    ),
    pytest.param(
        ("sí", "sí", "sí", "bien", "", ""), "no_response", id="S6-silencio-en-ayuda"
    ),
]


@pytest.mark.parametrize(("frases", "salida"), _TABLA_P2)
def test_las_seis_salidas_de_p2_con_frases_reales(
    frases: tuple[str, ...], salida: str
) -> None:
    turnos = _conversar(P2_CAIDA, frases)

    assert turnos[-1].salida is not None
    assert turnos[-1].salida.codigo == salida
    assert turnos[-1].terminado
    assert all(not t.terminado for t in turnos[:-1])


def test_levantarse_sin_entender_va_a_la_salida_cuatro() -> None:
    turnos = _conversar(P2_CAIDA, ("sí", "sí", "", ""))

    assert turnos[-1].salida.codigo == "fall_cannot_get_up"


def test_como_sin_entender_pasa_a_preguntar_por_la_ayuda() -> None:
    turnos = _conversar(P2_CAIDA, ("sí", "sí", "sí", "", ""))

    assert not turnos[-1].terminado
    assert turnos[-1].estado.nodo == "p2_ayuda"
    assert "ayuda" in turnos[-1].texto_a_decir


def test_el_escalado_de_cada_salida_de_p2() -> None:
    esperado = {
        "no_fall": (Escalado.NONE, False),
        "fall_ok": (Escalado.NONE, False),
        "fall_help": (Escalado.FAMILY, False),
        "fall_cannot_get_up": (Escalado.FAMILY_URGENT, False),
        "fall_unwell": (Escalado.FAMILY_URGENT, True),
        "no_response": (Escalado.FAMILY_URGENT, True),
    }

    real = {s.codigo: (s.escalado, s.validacion_humana) for s in P2_CAIDA.salidas}

    assert real == esperado
    assert all(
        s.emergencias_si_procede == s.validacion_humana for s in P2_CAIDA.salidas
    )


# ---- Primer turno -----------------------------------------------------------


def test_primer_turno_normal_presenta_el_caso_y_pregunta_si_se_ha_caido() -> None:
    turno = iniciar(P2_CAIDA, "Ana", Trato.TU, "sí, te oigo")

    assert turno.texto_a_decir == (
        "Gracias, Ana. Hemos detectado una posible caída. ¿Te has caído?"
    )
    assert turno.estado == EstadoProtocolo(P2_CAIDA.version, "p2_caido")
    assert turno.salida is None
    assert turno.observaciones == ()


def test_primer_turno_con_usted() -> None:
    turno = iniciar(P2_CAIDA, "Ana", Trato.USTED, "sí")

    assert turno.texto_a_decir.endswith("¿Se ha caído?")


def test_primer_turno_si_me_he_caido_salta_a_levantarse() -> None:
    turno = iniciar(P2_CAIDA, "Ana", Trato.TU, "sí, me he caído")

    assert turno.estado.nodo == "p2_levantarse"
    assert turno.texto_a_decir.endswith("¿Puedes levantarte?")
    assert [(o.indicator_code, o.value_code) for o in turno.observaciones] == [
        ("caida_confirmada", "si")
    ]
    assert turno.riesgo_absorbido
    assert turno.senal_riesgo.kind is TipoRiesgo.FALL


def test_primer_turno_no_me_he_caido_cierra_con_la_salida_uno() -> None:
    turno = iniciar(P2_CAIDA, "Ana", Trato.TU, "no me he caído")

    assert turno.salida.codigo == "no_fall"
    assert turno.terminado


def test_un_si_suelto_en_el_primer_turno_no_cuenta_como_caida() -> None:
    turno = iniciar(P2_CAIDA, "Ana", Trato.TU, "sí")

    assert turno.estado.nodo == "p2_caido"
    assert turno.observaciones == ()


@pytest.mark.parametrize("texto", ["", "   ", "hola"])
def test_primer_turno_sin_nada_util_empieza_por_el_principio(texto: str) -> None:
    assert iniciar(P2_CAIDA, "Ana", Trato.TU, texto).estado.nodo == "p2_caido"


def test_el_texto_del_primer_turno_es_opcional() -> None:
    assert iniciar(P2_CAIDA, "Ana", Trato.TU).estado.nodo == "p2_caido"


def test_primer_turno_con_riesgo_no_absorbido_sale_a_la_salida_de_riesgo() -> None:
    turno = iniciar(P2_CAIDA, "Ana", Trato.TU, "me duele el pecho")

    assert turno.salida.codigo == P2_CAIDA.salida_riesgo
    assert turno.senal_riesgo.kind is TipoRiesgo.CHEST_PAIN
    assert not turno.riesgo_absorbido


# ---- Riesgo en todos los nodos ---------------------------------------------

_NODOS = [pytest.param(p, n, id=n.id) for p in _TODOS for n in p.nodos]


@pytest.mark.parametrize(("protocolo", "nodo"), _NODOS)
@pytest.mark.parametrize(
    ("texto", "tipo"),
    [
        ("me duele el pecho", TipoRiesgo.CHEST_PAIN),
        ("no puedo respirar", TipoRiesgo.BREATHING),
        ("no quiero vivir", TipoRiesgo.SELF_HARM),
        ("socorro", TipoRiesgo.OTHER),
        ("auxilio", TipoRiesgo.OTHER),
        ("me he caído, socorro", None),
        ("no puedo levantarme y me duele el pecho", TipoRiesgo.CHEST_PAIN),
    ],
)
def test_el_riesgo_no_absorbido_sale_a_la_salida_de_riesgo_en_todos_los_nodos(
    protocolo, nodo, texto: str, tipo: TipoRiesgo | None
) -> None:
    estado = EstadoProtocolo(protocolo.version, nodo.id)

    turno = avanzar(protocolo, estado, texto, _REGLAS, "Ana", Trato.TU)

    assert turno.salida.codigo == protocolo.salida_riesgo
    assert turno.terminado
    if tipo is not None:
        assert turno.senal_riesgo.kind is tipo
    assert turno.senal_riesgo is not None
    assert not turno.riesgo_absorbido
    assert "112" in turno.texto_a_decir


def test_autolesion_menciona_el_024_ademas_del_112() -> None:
    estado = EstadoProtocolo(P2_CAIDA.version, "p2_caido")

    turno = avanzar(P2_CAIDA, estado, "quiero morirme", _REGLAS, "Ana", Trato.USTED)

    assert "024" in turno.texto_a_decir
    assert "112" in turno.texto_a_decir
    assert "familia" in turno.texto_a_decir
    assert turno.salida.escalado is Escalado.FAMILY_URGENT


def test_el_riesgo_se_atiende_con_el_estado_terminado() -> None:
    estado = EstadoProtocolo(P2_CAIDA.version, FIN)

    turno = avanzar(P2_CAIDA, estado, "no puedo respirar", _REGLAS, "Ana", Trato.TU)

    assert turno.salida.codigo == P2_CAIDA.salida_riesgo


def test_el_riesgo_se_atiende_con_el_estado_roto() -> None:
    estado = EstadoProtocolo("otra-version", "nodo_raro", 9)

    turno = avanzar(P2_CAIDA, estado, "no puedo respirar", _REGLAS, "Ana", Trato.TU)

    assert turno.salida.codigo == P2_CAIDA.salida_riesgo
    assert turno.senal_riesgo.kind is TipoRiesgo.BREATHING


def test_riesgo_absorbido_continua_y_se_guarda() -> None:
    estado = EstadoProtocolo(P2_CAIDA.version, "p2_caido")

    turno = avanzar(P2_CAIDA, estado, "me he caído", _REGLAS, "Ana", Trato.TU)

    assert not turno.terminado
    assert turno.estado.nodo == "p2_levantarse"
    assert turno.riesgo_absorbido
    assert turno.senal_riesgo.kind is TipoRiesgo.FALL


def test_ayuda_suelta_se_absorbe_en_los_nodos_de_ayuda() -> None:
    estado = EstadoProtocolo(P2_CAIDA.version, "p2_ayuda")

    turno = avanzar(P2_CAIDA, estado, "sí, necesito ayuda", _REGLAS, "Ana", Trato.TU)

    assert turno.salida.codigo == "fall_help"
    assert turno.riesgo_absorbido
    assert turno.senal_riesgo.kind is TipoRiesgo.OTHER


def test_una_caida_no_se_absorbe_fuera_de_los_nodos_de_caida() -> None:
    estado = EstadoProtocolo(P2_CAIDA.version, "p2_como")

    turno = avanzar(P2_CAIDA, estado, "me he caído otra vez", _REGLAS, "Ana", Trato.TU)

    assert turno.salida.codigo == P2_CAIDA.salida_riesgo


# ---- Repeticiones, textos y observaciones ----------------------------------


def test_la_primera_vez_que_no_entiende_repite_la_pregunta() -> None:
    estado = EstadoProtocolo(P2_CAIDA.version, "p2_levantarse")

    turno = avanzar(P2_CAIDA, estado, "mmm", _REGLAS, "Ana", Trato.TU)

    assert turno.texto_a_decir == "Perdona, no te he entendido. ¿Puedes levantarte?"
    assert turno.estado == EstadoProtocolo(P2_CAIDA.version, "p2_levantarse", 1)
    assert turno.observaciones == ()


def test_la_observacion_lleva_indicador_valor_y_frase() -> None:
    estado = EstadoProtocolo(P2_CAIDA.version, "p2_como")

    turno = avanzar(P2_CAIDA, estado, "  más o menos ", _REGLAS, "Ana", Trato.TU)

    (obs,) = turno.observaciones
    assert (obs.indicator_code, obs.value_code, obs.value_text) == (
        "estado_tras_caida",
        "regular",
        None,
    )
    assert obs.verbatim == "más o menos"
    assert turno.estado.nodo == "p2_ayuda"


def test_un_interprete_roto_cuenta_como_no_entendido() -> None:
    primero = _conversar(P2_CAIDA, ("sí", "sí"), interprete=_Roto())[-1]
    segundo = avanzar(P2_CAIDA, primero.estado, "sí", _Roto(), "Ana", Trato.TU)

    assert primero.estado.intentos == 1
    assert segundo.salida.codigo == "no_response"


def test_un_valor_inventado_por_el_interprete_se_descarta() -> None:
    estado = EstadoProtocolo(P2_CAIDA.version, "p2_como", MAX_FALLOS)

    turno = avanzar(P2_CAIDA, estado, "hola", _Inventa(), "Ana", Trato.TU)

    assert turno.estado.nodo == "p2_ayuda"
    assert turno.observaciones == ()


def test_texto_que_no_es_cadena_cuenta_como_silencio() -> None:
    estado = EstadoProtocolo(P2_CAIDA.version, "p2_caido", MAX_FALLOS)

    turno = avanzar(P2_CAIDA, estado, None, _REGLAS, "Ana", Trato.TU)  # type: ignore[arg-type]

    assert turno.salida.codigo == "no_response"


def test_un_nombre_invalido_se_omite_sin_romper_el_turno() -> None:
    turno = iniciar(P2_CAIDA, "Ana2", Trato.TU, "sí")

    assert (
        turno.texto_a_decir
        == "Gracias. Hemos detectado una posible caída. ¿Te has caído?"
    )
    assert "{" not in turno.texto_a_decir


def test_un_trato_invalido_cae_a_usted() -> None:
    turno = iniciar(P2_CAIDA, "Ana", "colega", "sí")  # type: ignore[arg-type]

    assert turno.texto_a_decir.endswith("¿Se ha caído?")


def test_con_el_estado_terminado_no_se_dice_nada() -> None:
    estado = EstadoProtocolo(P2_CAIDA.version, FIN)

    turno = avanzar(P2_CAIDA, estado, "hola", _REGLAS, "Ana", Trato.TU)

    assert turno.texto_a_decir == ""
    assert turno.estado == estado
    assert turno.salida is None


def test_los_cierres_usan_el_trato() -> None:
    tu = _conversar(P2_CAIDA, ("sí", "no me he caído"), trato=Trato.TU)[-1]
    usted = _conversar(P2_CAIDA, ("sí", "no me he caído"), trato=Trato.USTED)[-1]

    assert "estés" in tu.texto_a_decir
    assert "esté" in usted.texto_a_decir


# ---- Estado manipulado -> salida de error -----------------------------------


@pytest.mark.parametrize(
    "estado",
    [
        EstadoProtocolo(P3_INACTIVIDAD.version, "p3_bien"),
        EstadoProtocolo(P2_CAIDA.version, "p3_bien"),
        EstadoProtocolo(P2_CAIDA.version, "nodo_inventado"),
        EstadoProtocolo(P2_CAIDA.version, "p2_caido", MAX_FALLOS + 1),
        EstadoProtocolo(P2_CAIDA.version, "p2_caido", -1),
        EstadoProtocolo("p2-caida-v0", "p2_caido"),
        EstadoProtocolo(P2_CAIDA.version, "no_fall"),
    ],
)
def test_un_estado_manipulado_acaba_en_la_salida_de_error(
    estado: EstadoProtocolo,
) -> None:
    turno = avanzar(P2_CAIDA, estado, "sí", _REGLAS, "Ana", Trato.TU)

    assert turno.salida.codigo == P2_CAIDA.salida_error
    assert turno.terminado
    assert turno.salida.escalado is Escalado.FAMILY_URGENT
    assert "112" in turno.texto_a_decir


def test_una_excepcion_inesperada_acaba_en_la_salida_de_error() -> None:
    estado = EstadoProtocolo(P2_CAIDA.version, "p2_caido")
    sin_transiciones = replace(
        P2_CAIDA.nodos[0], transiciones={"si": "zzz", "no": "zzz"}
    )
    roto = replace(P2_CAIDA, nodos=(sin_transiciones, *P2_CAIDA.nodos[1:]))

    turno = avanzar(roto, estado, "no", _REGLAS, "Ana", Trato.TU)

    assert turno.salida.codigo == P2_CAIDA.salida_error


# ---- Atributos de sesión ----------------------------------------------------


def test_el_estado_viaja_en_atributos_con_prefijo_protocolo() -> None:
    estado = EstadoProtocolo(P2_CAIDA.version, "p2_ayuda", 1)

    atributos = estado.a_atributos()

    assert set(atributos) == {
        "protocolo_version",
        "protocolo_nodo",
        "protocolo_intentos",
    }
    assert not any(k.startswith("checkin_") for k in atributos)
    assert EstadoProtocolo.desde_atributos(atributos, P2_CAIDA) == estado


def test_desde_atributos_rechaza_estados_rotos() -> None:
    bueno = EstadoProtocolo(P2_CAIDA.version, "p2_caido").a_atributos()
    rotos = [
        {},
        {**bueno, "protocolo_version": "otra"},
        {**bueno, "protocolo_nodo": "p3_bien"},
        {**bueno, "protocolo_intentos": "7"},
        {**bueno, "protocolo_intentos": "-1"},
        {**bueno, "protocolo_intentos": 1},
        {**bueno, "protocolo_nodo": None},
        "no es un mapa",
    ]

    for roto in rotos:
        with pytest.raises(EstadoInvalido):
            EstadoProtocolo.desde_atributos(roto, P2_CAIDA)  # type: ignore[arg-type]


def test_desde_atributos_admite_el_estado_terminado() -> None:
    atributos = EstadoProtocolo(P2_CAIDA.version, FIN).a_atributos()

    assert EstadoProtocolo.desde_atributos(atributos, P2_CAIDA).terminado


def test_hay_estado_mira_el_prefijo() -> None:
    assert hay_estado({"protocolo_nodo": "x"})
    assert not hay_estado({"checkin_paso": "animo_hoy", "call_id": "x"})
    assert not hay_estado({})


def test_el_catalogo_encuentra_el_protocolo_de_unos_atributos() -> None:
    for protocolo in _TODOS:
        atributos = EstadoProtocolo(protocolo.version, FIN).a_atributos()

        assert protocolo_de_atributos(atributos) is protocolo


@pytest.mark.parametrize("atributos", [{}, {"protocolo_version": "zzz"}])
def test_el_catalogo_rechaza_versiones_desconocidas(atributos: dict[str, str]) -> None:
    with pytest.raises(EstadoInvalido):
        protocolo_de_atributos(atributos)


def test_los_nodos_de_p2_son_si_no_salvo_como_se_encuentra() -> None:
    tipos = {n.id: n.tipo for n in P2_CAIDA.nodos}

    assert tipos["p2_como"] is TipoRespuesta.ANIMO
    assert tipos["p2_caido"] is TipoRespuesta.SI_NO


# ---- Repetición sin señal duplicada y logs --------------------------------


def test_la_repeticion_no_vuelve_a_pasar_la_senal_absorbida() -> None:
    estado = EstadoProtocolo(P2_CAIDA.version, "p2_ayuda")

    primero = avanzar(P2_CAIDA, estado, "ayuda", _REGLAS, "Ana", Trato.TU)
    segundo = avanzar(P2_CAIDA, primero.estado, "ayuda", _REGLAS, "Ana", Trato.TU)

    assert primero.estado.intentos == 1
    assert primero.senal_riesgo is None
    assert not primero.riesgo_absorbido
    assert segundo.salida.codigo == "no_response"
    assert segundo.riesgo_absorbido
    assert segundo.senal_riesgo.kind is TipoRiesgo.OTHER


def test_un_interprete_roto_deja_log_sin_texto_ni_nombre(
    caplog: pytest.LogCaptureFixture,
) -> None:
    estado = EstadoProtocolo(P2_CAIDA.version, "p2_caido")

    with caplog.at_level("WARNING", logger="core.protocolos.motor"):
        avanzar(P2_CAIDA, estado, "frase secreta", _Roto(), "Ana", Trato.TU)

    (registro,) = caplog.records
    assert registro.getMessage() == "protocolo_fallido"
    assert registro.tipo == "RuntimeError"
    assert "frase secreta" not in caplog.text
    assert "Ana" not in caplog.text


def test_una_excepcion_inesperada_deja_log_sin_datos(
    caplog: pytest.LogCaptureFixture,
) -> None:
    estado = EstadoProtocolo(P2_CAIDA.version, "p2_caido")
    roto = replace(P2_CAIDA.nodos[0], transiciones={"si": "zzz", "no": "zzz"})
    protocolo = replace(P2_CAIDA, nodos=(roto, *P2_CAIDA.nodos[1:]))

    with caplog.at_level("WARNING", logger="core.protocolos.motor"):
        avanzar(protocolo, estado, "no", _REGLAS, "Ana", Trato.TU)

    (registro,) = caplog.records
    assert registro.getMessage() == "protocolo_fallido"
    assert registro.tipo == "KeyError"
    assert "Ana" not in caplog.text
