"""Datos de P2, P3 y P4: tablas propias, textos y reglas comunes."""

import re

import pytest

from core.checkin_guion import Trato
from core.interprete import InterpreteReglas, interpretar_tipo
from core.protocolos.catalogo import (
    KIND_CAIDA,
    KIND_SOS,
    PROTOCOLOS,
    REGLA_ALARMA_RELOJ,
    REGLA_CAIDA_CONFIRMADA,
    REGLA_INACTIVIDAD,
    REGLA_SALIDA_INESPERADA,
    protocolo_para_alerta,
)
from core.protocolos.modelo import Escalado, Protocolo
from core.protocolos.motor import EstadoProtocolo, avanzar, iniciar
from core.protocolos.p2_caida import P2_CAIDA
from core.protocolos.p3_inactividad import P3_INACTIVIDAD
from core.protocolos.p4_geocerca import P4_GEOCERCA
from core.protocolos.validacion import validar

_TODOS = (P2_CAIDA, P3_INACTIVIDAD, P4_GEOCERCA)
_TRATOS = (Trato.TU, Trato.USTED)
_REGLAS = InterpreteReglas()
_MAX_PALABRAS = 110
_VETADAS = (
    "fractura",
    "no te muevas",
    "no se mueva",
    "diagnóstico",
    "diagnostico",
    "tranquilo",
    "tranquila",
    "tranquilízate",
    "no pasa nada",
)
# Palabras con género que se podrían colar en un texto hablado.
_CON_GENERO = re.compile(
    r"\b(?:solo|sola|seguro|segura|preocupado|preocupada|cansado|cansada|"
    r"contento|contenta|asustado|asustada|herido|herida|mareado|mareada)\b",
    re.IGNORECASE,
)


def _textos(protocolo: Protocolo, trato: Trato) -> list[str]:
    nodos = [n.texto(trato) for n in protocolo.nodos]
    cierres = [s.cierre(trato) for s in protocolo.salidas]
    return [protocolo.intro(trato), *nodos, *cierres]


def _palabras(texto: str) -> int:
    return len(texto.replace("{nombre}", "Ana").split())


def _camino_mas_largo(protocolo: Protocolo, trato: Trato) -> int:
    def desde(id_: str) -> int:
        if not protocolo.tiene_nodo(id_):
            return _palabras(protocolo.salida(id_).cierre(trato))
        nodo = protocolo.nodo(id_)
        destinos = {*nodo.transiciones.values(), nodo.si_no_entiende}
        return _palabras(nodo.texto(trato)) + max(desde(d) for d in destinos)

    return _palabras(protocolo.intro(trato)) + desde(protocolo.inicial)


def _recorrer(protocolo: Protocolo, frases: tuple[str, ...]) -> str:
    turno = iniciar(protocolo, "Ana", Trato.TU, frases[0])
    for frase in frases[1:]:
        assert not turno.terminado
        turno = avanzar(protocolo, turno.estado, frase, _REGLAS, "Ana", Trato.TU)
    assert turno.salida is not None
    return turno.salida.codigo


# ---- Reglas comunes a todos los protocolos --------------------------------


@pytest.mark.parametrize("protocolo", _TODOS, ids=lambda p: p.codigo)
@pytest.mark.parametrize("trato", _TRATOS)
def test_el_camino_mas_largo_no_pasa_de_110_palabras(
    protocolo: Protocolo, trato: Trato
) -> None:
    assert _camino_mas_largo(protocolo, trato) <= _MAX_PALABRAS


@pytest.mark.parametrize("protocolo", _TODOS, ids=lambda p: p.codigo)
@pytest.mark.parametrize("trato", _TRATOS)
def test_ningun_texto_lleva_palabras_vetadas_ni_con_genero(
    protocolo: Protocolo, trato: Trato
) -> None:
    for texto in _textos(protocolo, trato):
        assert not any(v in texto.lower() for v in _VETADAS), texto
        assert _CON_GENERO.search(texto) is None, texto


@pytest.mark.parametrize("protocolo", _TODOS, ids=lambda p: p.codigo)
@pytest.mark.parametrize("trato", _TRATOS)
def test_toda_salida_urgente_dice_112_y_todas_se_despiden(
    protocolo: Protocolo, trato: Trato
) -> None:
    for salida in protocolo.salidas:
        assert salida.cierre(trato).rstrip().endswith("Hasta luego.")
        if salida.escalado is Escalado.FAMILY_URGENT:
            assert "112" in salida.cierre(trato)


@pytest.mark.parametrize("protocolo", _TODOS, ids=lambda p: p.codigo)
def test_las_preguntas_son_preguntas_y_el_cierre_pide_nombre_solo_con_coma(
    protocolo: Protocolo,
) -> None:
    for trato in _TRATOS:
        assert all(
            n.texto(trato).startswith("¿") and n.texto(trato).endswith("?")
            for n in protocolo.nodos
        )
        for texto in _textos(protocolo, trato):
            assert "{nombre}" not in texto.replace(", {nombre}", "")


@pytest.mark.parametrize("protocolo", _TODOS, ids=lambda p: p.codigo)
def test_cada_escalado_tiene_texto_para_el_familiar_unico(
    protocolo: Protocolo,
) -> None:
    codigos = [
        s.codigo_texto_familiar
        for s in protocolo.salidas
        if s.escalado is not Escalado.NONE
    ]

    assert all(codigos)
    assert len(set(codigos)) == len(codigos)


@pytest.mark.parametrize("protocolo", _TODOS, ids=lambda p: p.codigo)
def test_los_protocolos_importados_ya_estan_validados(protocolo: Protocolo) -> None:
    assert validar(protocolo) is protocolo


def test_versiones_codigos_y_propositos_no_se_repiten() -> None:
    for campo in ("codigo", "version", "proposito"):
        valores = [getattr(p, campo) for p in _TODOS]
        assert len(set(valores)) == len(valores)
    assert {p.proposito for p in _TODOS} == set(PROTOCOLOS)


@pytest.mark.parametrize("protocolo", _TODOS, ids=lambda p: p.codigo)
def test_todas_las_preguntas_de_cada_protocolo_se_hacen_en_ambos_tratos(
    protocolo: Protocolo,
) -> None:
    for nodo in protocolo.nodos:
        estado = EstadoProtocolo(protocolo.version, nodo.id)
        for trato in _TRATOS:
            turno = avanzar(protocolo, estado, "mmm", _REGLAS, "Ana", trato)
            assert turno.texto_a_decir.endswith(nodo.texto(trato))


# ---- P2: textos --------------------------------------------------------------


def test_preguntas_literales_de_p2() -> None:
    preguntas = {n.id: (n.texto_tu, n.texto_usted) for n in P2_CAIDA.nodos}

    assert preguntas == {
        "p2_caido": ("¿Te has caído?", "¿Se ha caído?"),
        "p2_levantarse": ("¿Puedes levantarte?", "¿Puede levantarse?"),
        "p2_como": ("¿Cómo te encuentras?", "¿Cómo se encuentra?"),
        "p2_ayuda": ("¿Necesitas ayuda?", "¿Necesita ayuda?"),
    }
    assert P2_CAIDA.intro_tu == "Gracias, {nombre}. Hemos detectado una posible caída."


def test_cierres_acordados_de_p2() -> None:
    cierres = {s.codigo: s.cierre_tu for s in P2_CAIDA.salidas}

    assert cierres["no_fall"] == (
        "Me alegro de que estés bien, {nombre}. Lo dejo apuntado. Hasta luego."
    )
    assert cierres["fall_help"] == (
        "De acuerdo, {nombre}. Ahora mismo aviso a tu familia para que te llame. "
        "Si empeoras, llama al 112. Hasta luego."
    )
    assert cierres["no_response"] == (
        "No te he oído bien. Voy a avisar a tu familia. "
        "Si necesitas ayuda, llama al 112. Hasta luego."
    )


# ---- P3 ------------------------------------------------------------------------

_TABLA_P3 = [
    (("sí", "sí, estoy bien", "puedo moverme", "no"), "ok"),
    (("sí", "estoy bien", "sí puedo moverme", "sí necesito ayuda"), "needs_help"),
    (("sí", "no estoy bien", "puedo moverme", "no"), "needs_help"),
    (("sí", "estoy bien", "no puedo moverme"), "cannot_move"),
    (("sí", "estoy mal", "no me puedo mover"), "cannot_move"),
    (("sí", "no estoy bien", "puedo moverme", "sí necesito ayuda"), "urgent"),
    (("sí", "no", "sí", "sí"), "urgent"),
    (("sí", "", ""), "no_response"),
    (("sí", "sí", "", ""), "no_response"),
    (("sí", "no", "bla", "bla"), "no_response"),
    (("sí", "sí", "sí", "", ""), "no_response"),
]


@pytest.mark.parametrize(("frases", "salida"), _TABLA_P3)
def test_tabla_de_p3(frases: tuple[str, ...], salida: str) -> None:
    assert _recorrer(P3_INACTIVIDAD, frases) == salida


def test_escalado_de_las_salidas_de_p3() -> None:
    real = {s.codigo: (s.escalado, s.validacion_humana) for s in P3_INACTIVIDAD.salidas}

    assert real == {
        "ok": (Escalado.NONE, False),
        "needs_help": (Escalado.FAMILY, False),
        "cannot_move": (Escalado.FAMILY_URGENT, False),
        "urgent": (Escalado.FAMILY_URGENT, True),
        "no_response": (Escalado.FAMILY_URGENT, True),
    }
    assert P3_INACTIVIDAD.salida_riesgo == "urgent"
    assert P3_INACTIVIDAD.salida_error == "no_response"


def test_p3_nodos_y_proposito() -> None:
    assert {n.id for n in P3_INACTIVIDAD.nodos} == {
        "p3_bien",
        "p3_moverse_tras_bien",
        "p3_moverse_tras_mal",
        "p3_ayuda_tras_bien",
        "p3_ayuda_tras_mal",
    }
    assert P3_INACTIVIDAD.proposito == "protocol_inactivity"
    assert P3_INACTIVIDAD.intro_usted.startswith("Gracias, {nombre}.")


def test_p3_estoy_bien_en_el_primer_turno_responde_a_la_primera_pregunta() -> None:
    turno = iniciar(P3_INACTIVIDAD, "Ana", Trato.TU, "sí, estoy bien")

    assert turno.estado.nodo == "p3_moverse_tras_bien"


# ---- P4 ------------------------------------------------------------------------

_TABLA_P4 = [
    (("sí", "sí, todo bien", "sé dónde estoy", "no"), "expected_ok"),
    (("sí", "todo bien", "sí", "sí necesito ayuda"), "asks_help"),
    (("sí", "no estoy bien", "sé dónde estoy", "no"), "unexpected_controlled"),
    (("sí", "no", "sí", "sí"), "asks_help"),
    (("sí", "sí", "no sé dónde estoy"), "disoriented"),
    (("sí", "no estoy bien", "estoy perdido"), "disoriented"),
    (("sí", "", ""), "no_response"),
    (("sí", "sí", "", ""), "no_response"),
    (("sí", "no", "bla", "bla"), "no_response"),
    (("sí", "sí", "sí", "", ""), "no_response"),
]


@pytest.mark.parametrize(("frases", "salida"), _TABLA_P4)
def test_tabla_de_p4(frases: tuple[str, ...], salida: str) -> None:
    assert _recorrer(P4_GEOCERCA, frases) == salida


def test_escalado_de_las_salidas_de_p4() -> None:
    real = {s.codigo: (s.escalado, s.validacion_humana) for s in P4_GEOCERCA.salidas}

    assert real == {
        "expected_ok": (Escalado.NONE, False),
        "unexpected_controlled": (Escalado.FAMILY, False),
        "disoriented": (Escalado.FAMILY_URGENT, True),
        "asks_help": (Escalado.FAMILY_URGENT, False),
        "no_response": (Escalado.FAMILY_URGENT, True),
        "risk": (Escalado.FAMILY_URGENT, True),
    }
    assert P4_GEOCERCA.salida_riesgo == "risk"
    assert P4_GEOCERCA.salida_error == "no_response"


def test_p4_nodos_y_proposito() -> None:
    assert {n.id for n in P4_GEOCERCA.nodos} == {
        "p4_todo_bien",
        "p4_sabe_donde_tras_bien",
        "p4_sabe_donde_tras_mal",
        "p4_ayuda_tras_bien",
        "p4_ayuda_tras_mal",
    }
    assert P4_GEOCERCA.proposito == "protocol_geofence"


def test_p4_no_lee_la_ubicacion_en_voz() -> None:
    for trato in _TRATOS:
        for texto in _textos(P4_GEOCERCA, trato):
            assert "ubicación" not in texto.lower()


# ---- Catálogo -----------------------------------------------------------------

_TODOS_ACTIVOS = ("P2", "P3", "P4")


@pytest.mark.parametrize(
    ("regla", "kind", "esperado"),
    [
        (REGLA_CAIDA_CONFIRMADA, None, P2_CAIDA),
        (REGLA_CAIDA_CONFIRMADA, "sos", P2_CAIDA),
        (REGLA_ALARMA_RELOJ, KIND_CAIDA, P2_CAIDA),
        (REGLA_ALARMA_RELOJ, " FALL ", P2_CAIDA),
        (REGLA_ALARMA_RELOJ, KIND_SOS, None),
        (REGLA_ALARMA_RELOJ, None, None),
        (REGLA_ALARMA_RELOJ, "otra", None),
        (REGLA_INACTIVIDAD, None, P3_INACTIVIDAD),
        (REGLA_SALIDA_INESPERADA, None, P4_GEOCERCA),
        ("regla_desconocida", None, None),
        ("", None, None),
    ],
)
def test_protocolo_para_alerta_segun_la_tabla(
    regla: str, kind: str | None, esperado: Protocolo | None
) -> None:
    assert protocolo_para_alerta(regla, kind, _TODOS_ACTIVOS) is esperado


@pytest.mark.parametrize("activos", [(), frozenset(), ("P3", "P4")])
def test_sin_p2_activo_la_caida_no_tiene_protocolo(activos: tuple[str, ...]) -> None:
    assert protocolo_para_alerta(REGLA_CAIDA_CONFIRMADA, None, activos) is None


def test_solo_se_usan_los_protocolos_activos() -> None:
    assert protocolo_para_alerta(REGLA_INACTIVIDAD, None, ("P2",)) is None
    assert protocolo_para_alerta(REGLA_INACTIVIDAD, None, ("P3",)) is P3_INACTIVIDAD
    assert protocolo_para_alerta(REGLA_SALIDA_INESPERADA, None, ["P4"]) is P4_GEOCERCA


def test_los_ids_de_regla_conocidos() -> None:
    assert REGLA_CAIDA_CONFIRMADA == "fall_confirmed"
    assert REGLA_ALARMA_RELOJ == "watch_alarm"
    assert REGLA_SALIDA_INESPERADA == "unexpected_exit"
    assert REGLA_INACTIVIDAD


# ---- Textos literales del documento de VitaPlus (P3 y P4) -------------------


def test_textos_literales_de_p3() -> None:
    preguntas = {n.id: (n.texto_tu, n.texto_usted) for n in P3_INACTIVIDAD.nodos}

    assert P3_INACTIVIDAD.intro_tu == (
        "Gracias, {nombre}. Hemos detectado un periodo largo sin movimiento."
    )
    assert P3_INACTIVIDAD.intro_usted == P3_INACTIVIDAD.intro_tu
    assert preguntas["p3_bien"] == ("¿Estás bien?", "¿Está bien?")
    for id_ in ("p3_moverse_tras_bien", "p3_moverse_tras_mal"):
        assert preguntas[id_] == (
            "¿Puedes moverte con normalidad?",
            "¿Puede moverse con normalidad?",
        )
    for id_ in ("p3_ayuda_tras_bien", "p3_ayuda_tras_mal"):
        assert preguntas[id_] == ("¿Necesitas ayuda?", "¿Necesita ayuda?")


def test_textos_literales_de_p4() -> None:
    preguntas = {n.id: (n.texto_tu, n.texto_usted) for n in P4_GEOCERCA.nodos}

    assert P4_GEOCERCA.intro_tu == (
        "Gracias, {nombre}. Hemos detectado que estás fuera de tu zona habitual."
    )
    assert P4_GEOCERCA.intro_usted == (
        "Gracias, {nombre}. Hemos detectado que está fuera de su zona habitual."
    )
    assert preguntas["p4_todo_bien"] == ("¿Está todo bien?", "¿Está todo bien?")
    for id_ in ("p4_sabe_donde_tras_bien", "p4_sabe_donde_tras_mal"):
        assert preguntas[id_] == ("¿Sabes dónde estás?", "¿Sabe dónde está?")
    for id_ in ("p4_ayuda_tras_bien", "p4_ayuda_tras_mal"):
        assert preguntas[id_] == (
            "¿Necesitas ayuda para volver o que avisemos a alguien?",
            "¿Necesita ayuda para volver o que avisemos a alguien?",
        )


@pytest.mark.parametrize(
    "frase",
    ["que avisemos a alguien", "sí, que avisen a alguien", "avisad a mi familia"],
)
@pytest.mark.parametrize("previo", ["sí", "no estoy bien"])
def test_p4_que_avisemos_a_alguien_cuenta_como_si(frase: str, previo: str) -> None:
    frases = ("sí", previo, "sé dónde estoy", frase)

    assert _recorrer(P4_GEOCERCA, frases) == "asks_help"


@pytest.mark.parametrize("protocolo", _TODOS, ids=lambda p: p.codigo)
def test_la_salida_de_riesgo_pide_validacion_humana_y_emergencias(
    protocolo: Protocolo,
) -> None:
    salida = protocolo.salida(protocolo.salida_riesgo)

    assert salida.escalado is Escalado.FAMILY_URGENT
    assert salida.validacion_humana
    assert salida.emergencias_si_procede


@pytest.mark.parametrize("texto", ["me duele el pecho", "quiero morirme"])
def test_p4_con_riesgo_cierra_con_validacion_y_emergencias(texto: str) -> None:
    for nodo in P4_GEOCERCA.nodos:
        estado = EstadoProtocolo(P4_GEOCERCA.version, nodo.id)

        turno = avanzar(P4_GEOCERCA, estado, texto, _REGLAS, "Ana", Trato.TU)

        assert turno.salida.codigo == "risk"
        assert turno.salida.validacion_humana
        assert turno.salida.emergencias_si_procede


# ---- Falso «sí» por subcadena ------------------------------------------------


def _valor(protocolo: Protocolo, nodo_id: str, texto: str) -> str | None:
    nodo = protocolo.nodo(nodo_id)
    return interpretar_tipo(
        nodo.tipo,
        texto,
        Trato.TU,
        frases_si=nodo.frases_si,
        frases_no=nodo.frases_no,
    )


@pytest.mark.parametrize(
    "texto",
    [
        "no me he levantado",
        "todavía no me he levantado",
        "aún no me he levantado",
        "no me he podido levantar",
        "no he podido levantarme",
        "no me he movido",
        "no me puedo mover",
        "no puedo levantarme",
    ],
)
def test_p2_levantarse_con_negacion_es_no(texto: str) -> None:
    assert _valor(P2_CAIDA, "p2_levantarse", texto) == "no"


@pytest.mark.parametrize("texto", ["me he levantado", "ya me he levantado"])
def test_p2_levantarse_afirmativo_sigue_siendo_si(texto: str) -> None:
    assert _valor(P2_CAIDA, "p2_levantarse", texto) == "si"


@pytest.mark.parametrize(
    "texto",
    ["no necesito que me ayuden", "no necesito ayuda", "no hace falta"],
)
def test_ayuda_con_negacion_es_no(texto: str) -> None:
    assert _valor(P2_CAIDA, "p2_ayuda", texto) == "no"


def _nodos_con_frases_si() -> list[tuple[Protocolo, str, str]]:
    return [(p, n.id, f) for p in _TODOS for n in p.nodos for f in n.frases_si]


@pytest.mark.parametrize(
    ("protocolo", "nodo_id", "frase"),
    _nodos_con_frases_si(),
    ids=lambda v: v if isinstance(v, str) else v.codigo,
)
@pytest.mark.parametrize("negacion", ["no", "todavía no", "aún no"])
def test_ninguna_frase_si_con_negacion_delante_da_si(
    protocolo: Protocolo, nodo_id: str, frase: str, negacion: str
) -> None:
    assert _valor(protocolo, nodo_id, f"{negacion} {frase}") != "si"


# ---- Riesgo grave junto a una respuesta de ayuda ------------------------------

_URGENCIAS_CON_AYUDA = [
    "estoy sangrando pero no necesito ayuda",
    "creo que tengo un ictus, no hace falta",
    "me muero de dolor, no necesito ayuda",
    "no necesito ayuda, llamad a una ambulancia",
    "no necesito ayuda, llamad al 112",
    "me he desmayado",
    "estoy en el suelo sangrando",
]
_NODOS_DE_AYUDA = [
    pytest.param(p, n.id, id=n.id)
    for p in _TODOS
    for n in p.nodos
    if n.id.split("_")[1] == "ayuda"
]


@pytest.mark.parametrize(("protocolo", "nodo_id"), _NODOS_DE_AYUDA)
@pytest.mark.parametrize("texto", _URGENCIAS_CON_AYUDA)
def test_una_urgencia_dicha_junto_a_la_ayuda_no_se_absorbe(
    protocolo: Protocolo, nodo_id: str, texto: str
) -> None:
    estado = EstadoProtocolo(protocolo.version, nodo_id)

    turno = avanzar(protocolo, estado, texto, _REGLAS, "Ana", Trato.TU)

    assert turno.salida.codigo == protocolo.salida_riesgo
    assert not turno.riesgo_absorbido


def test_hay_nodos_de_ayuda_en_los_tres_protocolos() -> None:
    codigos = {param.values[0].codigo for param in _NODOS_DE_AYUDA}

    assert codigos == {"P2", "P3", "P4"}
