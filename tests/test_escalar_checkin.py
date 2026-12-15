"""Escalado de un check-in de Nova: sin alerta, con motivo de lista cerrada."""

import logging

import pytest

from core.errores import ErrorConnect, EscaladoEnCurso
from core.escalar import (
    CADUCIDAD_RECLAMACION_S,
    MOTIVOS_CHECKIN,
    PERMISO_AVISOS,
    IntentosAviso,
    MotivoCheckin,
    ResultadoEscalado,
    ServicioEscalado,
)
from core.fin_llamada import NivelEscalado
from core.lista_blanca import ListaBlanca
from core.motivos import FRASES_ESCALADO, VERSION_GUION, texto_detalle_escalado
from tests.dobles import CanalFalso
from tests.dobles_escalado import (
    CALL_ID,
    CONTACTO_ID,
    PERSON_ID,
    PERSONA,
    RECLAMACION_CHECKIN,
    TELEFONO,
    RepositorioEscaladoFalso,
    error_base_datos,
)

NUEVO_ID = "99999999-9999-9999-9999-999999999999"


def _repo(**kwargs: object) -> RepositorioEscaladoFalso:
    return RepositorioEscaladoFalso(
        reclamacion=RECLAMACION_CHECKIN,
        **kwargs,  # type: ignore[arg-type]
    )


def _servicio(
    repo: RepositorioEscaladoFalso, canal: CanalFalso | None = None
) -> ServicioEscalado:
    return ServicioEscalado(
        repositorio=repo,
        canal=canal or CanalFalso(),
        lista_blanca=ListaBlanca(frozenset({TELEFONO})),
        nuevo_id=lambda: NUEVO_ID,
    )


def test_hay_frase_para_cada_motivo_y_urgencia_coherente() -> None:
    assert {m.value for m in MotivoCheckin} == {"riesgo", "ayuda", "caida", "malestar"}
    for motivo, nivel in MOTIVOS_CHECKIN.items():
        texto = FRASES_ESCALADO[f"p7_{motivo.value}"]
        assert "112" in texto and "{persona}" in texto
        assert "asistente" not in texto or "automático" in texto
        assert ("ahora mismo" in texto) is (nivel is NivelEscalado.FAMILY_URGENT)


@pytest.mark.parametrize("motivo", list(MotivoCheckin))
def test_escala_un_checkin_sin_alerta(motivo: MotivoCheckin) -> None:
    repo = _repo()
    canal = CanalFalso()

    resultado = _servicio(repo, canal).escalar_checkin(CALL_ID, motivo)

    assert resultado is ResultadoEscalado.LLAMADA
    assert repo.reclamadas == [(CALL_ID, MOTIVOS_CHECKIN[motivo].value)]
    assert "reclamar" in repo.de_checkin
    reserva = repo.reservas[0]
    assert (reserva.alert_id, reserva.rule_id, reserva.severity) == (None, None, None)
    assert reserva.parent_call_id == CALL_ID
    assert reserva.person_id == PERSON_ID
    assert reserva.destinatario.contacto_id == CONTACTO_ID
    assert reserva.version_guion == VERSION_GUION
    assert reserva.intento == 1
    assert repo.padres_intentos == [CALL_ID]
    assert repo.permiso_pedido == PERMISO_AVISOS
    assert len(canal.llamadas) == 1
    assert canal.llamadas[0][0] == TELEFONO
    assert repo.contactos_registrados[0][0] == NUEVO_ID


def test_el_mensaje_usa_la_frase_del_motivo() -> None:
    canal = CanalFalso()

    _servicio(_repo(), canal).escalar_checkin(CALL_ID, MotivoCheckin.RIESGO)

    esperado = texto_detalle_escalado("p7_riesgo", PERSONA, urgente=True)
    mensaje = canal.llamadas[0][1]
    assert esperado.split(".")[0] in mensaje.detalle


def test_acepta_el_motivo_como_texto() -> None:
    resultado = _servicio(_repo()).escalar_checkin(CALL_ID, "ayuda")

    assert resultado is ResultadoEscalado.LLAMADA


@pytest.mark.parametrize("motivo", ["", "RIESGO", "otro", "riesgo; DROP", None, 3])
def test_un_motivo_fuera_de_la_lista_no_escala(motivo: object) -> None:
    repo = _repo()
    canal = CanalFalso()

    resultado = _servicio(repo, canal).escalar_checkin(CALL_ID, motivo)  # type: ignore[arg-type]

    assert resultado is ResultadoEscalado.MOTIVO_NO_VALIDO
    assert repo.orden == []
    assert canal.llamadas == []


def test_si_alguien_ya_escalo_no_se_llama() -> None:
    repo = _repo()
    repo.reclamadas.append(("x", "family"))
    canal = CanalFalso()

    resultado = _servicio(repo, canal).escalar_checkin(CALL_ID, MotivoCheckin.AYUDA)

    assert resultado is ResultadoEscalado.YA_ESCALADA
    assert canal.llamadas == []


@pytest.mark.parametrize(
    ("campo", "valor", "esperado"),
    [
        ("nombre", None, ResultadoEscalado.SIN_PERSONA),
        ("consentimiento", False, ResultadoEscalado.SIN_CONSENTIMIENTO),
        ("contacto", None, ResultadoEscalado.SIN_CONTACTO),
        ("intentos", IntentosAviso(1, 0, 1), ResultadoEscalado.YA_AVISADA),
        ("intentos", IntentosAviso(3, 3, 3), ResultadoEscalado.INTENTOS_AGOTADOS),
        ("reserva_libre", False, ResultadoEscalado.YA_AVISADA),
    ],
)
def test_los_descartes_no_llaman(
    campo: str, valor: object, esperado: ResultadoEscalado
) -> None:
    repo = _repo(**{campo: valor})
    canal = CanalFalso()

    resultado = _servicio(repo, canal).escalar_checkin(CALL_ID, MotivoCheckin.CAIDA)

    assert resultado is esperado
    assert canal.llamadas == []


def test_fuera_de_la_lista_blanca_no_llama() -> None:
    canal = CanalFalso()
    servicio = ServicioEscalado(
        repositorio=_repo(), canal=canal, lista_blanca=ListaBlanca(frozenset())
    )

    resultado = servicio.escalar_checkin(CALL_ID, MotivoCheckin.CAIDA)

    assert resultado is ResultadoEscalado.FUERA_LISTA_BLANCA
    assert canal.llamadas == []


def test_tras_un_fallo_previo_reserva_el_intento_siguiente() -> None:
    repo = _repo(intentos=IntentosAviso(1, 1, 1))

    _servicio(repo).escalar_checkin(CALL_ID, MotivoCheckin.AYUDA)

    assert repo.reservas[0].intento == 2


def test_un_fallo_antes_de_llamar_suelta_la_reclamacion() -> None:
    repo = _repo(errores={"reservar_aviso": error_base_datos()})

    with pytest.raises(Exception, match="fallo"):
        _servicio(repo).escalar_checkin(CALL_ID, MotivoCheckin.AYUDA)

    assert repo.liberadas == [CALL_ID]
    assert repo.de_checkin.count("liberar") == 1


def test_un_fallo_al_llamar_marca_la_fila_y_suelta() -> None:
    repo = _repo()
    canal = CanalFalso(error=ErrorConnect("no"))

    with pytest.raises(ErrorConnect):
        _servicio(repo, canal).escalar_checkin(CALL_ID, MotivoCheckin.AYUDA)

    assert [f[0] for f in repo.fallos] == [NUEVO_ID]
    assert repo.liberadas == [CALL_ID]


def test_e2_con_el_aviso_ya_salido_termina_bien() -> None:
    repo = _repo(aviso_ya_salido=True)
    repo.reclamadas.append(("x", "family"))

    resultado = _servicio(repo).escalar_checkin(
        CALL_ID, MotivoCheckin.RIESGO, desde_fin_llamada=True
    )

    assert resultado is ResultadoEscalado.YA_ESCALADA


def test_e2_con_reclamacion_viva_pide_reintento() -> None:
    repo = _repo(edad=5.0)
    repo.reclamadas.append(("x", "family"))

    with pytest.raises(EscaladoEnCurso):
        _servicio(repo).escalar_checkin(
            CALL_ID, MotivoCheckin.RIESGO, desde_fin_llamada=True
        )

    assert "segundos_reclamada" in repo.de_checkin


def test_e2_retoma_una_reclamacion_huerfana() -> None:
    repo = _repo(edad=CADUCIDAD_RECLAMACION_S + 1)
    repo.reclamadas.append(("x", "family"))
    canal = CanalFalso()

    resultado = _servicio(repo, canal).escalar_checkin(
        CALL_ID, MotivoCheckin.RIESGO, desde_fin_llamada=True
    )

    assert resultado is ResultadoEscalado.LLAMADA
    assert "retomar" in repo.de_checkin
    assert len(canal.llamadas) == 1


def test_e2_sin_checkin_elegible_no_hace_nada() -> None:
    repo = _repo(edad=None)
    repo.reclamadas.append(("x", "family"))

    resultado = _servicio(repo).escalar_checkin(
        CALL_ID, MotivoCheckin.RIESGO, desde_fin_llamada=True
    )

    assert resultado is ResultadoEscalado.YA_ESCALADA


def test_registra_el_resultado_sin_datos_personales(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.INFO):
        _servicio(_repo()).escalar_checkin(CALL_ID, MotivoCheckin.AYUDA)

    registros = [r for r in caplog.records if r.message == "escalado_procesado"]
    assert registros[0].resultado == "llamada"  # type: ignore[attr-defined]
    assert registros[0].proposito == "checkin"  # type: ignore[attr-defined]
    assert CALL_ID not in caplog.text and PERSONA not in caplog.text


@pytest.mark.parametrize("desde_fin", [False, True])
def test_el_modo_e1_o_e2_llega_a_la_reclamacion(desde_fin: bool) -> None:
    repo = _repo()

    _servicio(repo).escalar_checkin(
        CALL_ID, MotivoCheckin.AYUDA, desde_fin_llamada=desde_fin
    )

    assert repo.reclamar_desde_fin == [desde_fin]


@pytest.mark.parametrize("motivo", ["riesgo", MotivoCheckin.AYUDA])
def test_acepta_un_motivo_valido_como_texto_o_enum(motivo: object) -> None:
    resultado = _servicio(_repo()).escalar_checkin(CALL_ID, motivo)

    assert resultado is ResultadoEscalado.LLAMADA


def test_un_checkin_con_alerta_es_incoherente_y_suelta_la_reclamacion() -> None:
    repo = RepositorioEscaladoFalso()  # reclamación de protocolo, con alerta

    with pytest.raises(AssertionError):
        _servicio(repo).escalar_checkin(CALL_ID, MotivoCheckin.AYUDA)

    assert repo.liberadas == [CALL_ID]


# --- ClientToken: un reintento de la misma emergencia no duplica la llamada ---


def _intentar(repo: RepositorioEscaladoFalso, canal: CanalFalso) -> None:
    try:
        _servicio(repo, canal).escalar_checkin(CALL_ID, MotivoCheckin.RIESGO)
    except ErrorConnect:
        pass


def test_el_token_es_el_mismo_en_el_reintento_tras_un_timeout() -> None:
    # Resultado desconocido: la fila queda `failed` sin contacto y el reintento
    # reserva el intento 2. El token no depende del numero de intento.
    canal = CanalFalso(error=ErrorConnect("timeout"))
    _intentar(_repo(), canal)
    canal.error = None
    repo = _repo(intentos=IntentosAviso(1, 1, 1))

    _servicio(repo, canal).escalar_checkin(CALL_ID, MotivoCheckin.RIESGO)

    assert repo.reservas[0].intento == 2
    assert canal.tokens[0] is not None
    assert canal.tokens[0] == canal.tokens[1]


def test_el_token_cambia_si_el_intento_anterior_si_llego_a_llamar() -> None:
    # Un intento que de verdad llamo (con contacto) y acabo `failed`: el nuevo
    # intento es legitimo y no debe ser deduplicado por Connect.
    canal = CanalFalso()
    _servicio(_repo(), canal).escalar_checkin(CALL_ID, MotivoCheckin.RIESGO)
    repo = _repo(intentos=IntentosAviso(1, 1, 1, con_contacto=1))

    _servicio(repo, canal).escalar_checkin(CALL_ID, MotivoCheckin.RIESGO)

    assert canal.tokens[0] != canal.tokens[1]


def test_el_token_cambia_con_otra_llamada_padre() -> None:
    canal = CanalFalso()
    _servicio(_repo(), canal).escalar_checkin(CALL_ID, MotivoCheckin.RIESGO)
    otra = "55555555-5555-4555-8555-555555555555"
    repo = _repo()
    repo.reclamacion = RECLAMACION_CHECKIN

    _servicio(repo, canal).escalar_checkin(otra, MotivoCheckin.RIESGO)

    assert canal.tokens[0] != canal.tokens[1]


def test_el_token_no_lleva_datos_personales() -> None:
    canal = CanalFalso()
    _servicio(_repo(), canal).escalar_checkin(CALL_ID, MotivoCheckin.RIESGO)

    token = canal.tokens[0]
    assert token is not None and len(token) <= 64
    assert CALL_ID not in token and CONTACTO_ID not in token and TELEFONO not in token
