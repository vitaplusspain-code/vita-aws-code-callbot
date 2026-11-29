import logging
from itertools import product

import pytest

from core.errores import ErrorBaseDatos, ErrorCallbot, ErrorConnect, EscaladoEnCurso
from core.escalar import (
    CADUCIDAD_RECLAMACION_S,
    INTENTOS_MAXIMOS,
    PERMISO_AVISOS,
    EscaladorDesactivado,
    IntentosAviso,
    Reclamacion,
    RepositorioEscalado,
    ResultadoEscalado,
    ServicioEscalado,
)
from core.fin_llamada import Escalada, Escalador, NivelEscalado, Resultado
from core.lista_blanca import ListaBlanca
from core.motivos import VERSION_GUION, texto_detalle_escalado
from tests.dobles import CanalFalso
from tests.dobles_escalado import (
    ALERT_ID,
    CALL_ID,
    CONTACTO_ID,
    DESTINATARIO,
    FAMILIAR,
    PERSON_ID,
    PERSONA,
    TELEFONO,
    RepositorioEscaladoFalso,
    error_base_datos,
)

NUEVO_ID = "99999999-9999-9999-9999-999999999999"
PROPOSITOS_PROTOCOLO = ["protocol_fall", "protocol_inactivity", "protocol_geofence"]


def _escalada(
    proposito: str = "protocol_fall",
    nivel: NivelEscalado = NivelEscalado.FAMILY_URGENT,
    codigo_salida: str | None = "no_response",
    codigo_texto: str | None = None,
    desde_fin_llamada: bool = False,
) -> Escalada:
    return Escalada(
        CALL_ID,
        proposito,
        Resultado.NO_ANSWER,
        True,
        nivel=nivel,
        codigo_salida=codigo_salida,
        codigo_texto_familiar=codigo_texto,
        desde_fin_llamada=desde_fin_llamada,
    )


def _servicio(
    repo: RepositorioEscaladoFalso,
    canal: CanalFalso | None = None,
    lista: ListaBlanca | None = None,
) -> ServicioEscalado:
    return ServicioEscalado(
        repositorio=repo,
        canal=canal or CanalFalso(),
        lista_blanca=lista or ListaBlanca(frozenset({TELEFONO})),
        nuevo_id=lambda: NUEVO_ID,
    )


def _registros(
    caplog: pytest.LogCaptureFixture, mensaje: str
) -> list[logging.LogRecord]:
    return [r for r in caplog.records if r.message == mensaje]


def _extras(registro: logging.LogRecord) -> dict[str, object]:
    """Solo los campos que añade el código (`extra`), no los de `logging`."""
    estandar = set(vars(logging.makeLogRecord({}))) | {"message"}
    return {k: v for k, v in vars(registro).items() if k not in estandar}


# --- Compatibilidad del puerto ----------------------------------------------


def test_cumple_el_puerto_escalador_y_el_repositorio() -> None:
    assert isinstance(_servicio(RepositorioEscaladoFalso()), Escalador)
    assert isinstance(RepositorioEscaladoFalso(), RepositorioEscalado)
    assert isinstance(EscaladorDesactivado(), Escalador)


def test_escalada_sigue_siendo_compatible_sin_el_texto() -> None:
    escalada = Escalada(CALL_ID, "checkin", Resultado.NO_ANSWER, True)

    assert escalada.codigo_texto_familiar is None
    assert escalada.nivel is NivelEscalado.FAMILY


# --- Camino feliz -----------------------------------------------------------


def test_reclama_reserva_y_llama_con_el_texto_de_la_salida() -> None:
    repo = RepositorioEscaladoFalso()
    canal = CanalFalso(contact_id="contacto-9")

    resultado = _servicio(repo, canal).procesar(
        _escalada(codigo_texto="p2_fall_cannot_get_up")
    )

    assert resultado is ResultadoEscalado.LLAMADA
    assert repo.reclamadas == [(CALL_ID, "family_urgent")]
    assert repo.orden.index("reclamar") < repo.orden.index("reservar_aviso")
    assert repo.orden.index("reservar_aviso") < repo.orden.index("registrar_contacto")
    reserva = repo.reservas[0]
    assert reserva.call_id == NUEVO_ID
    assert reserva.parent_call_id == CALL_ID
    assert reserva.alert_id == ALERT_ID
    assert reserva.person_id == PERSON_ID
    assert reserva.rule_id == "fall_confirmed"
    assert reserva.severity == "critical"
    assert reserva.destinatario == DESTINATARIO
    assert reserva.version_guion == VERSION_GUION
    assert reserva.intento == 1
    assert repo.contactos_registrados == [(NUEVO_ID, "contacto-9")]
    destino, mensaje = canal.llamadas[0]
    assert destino == TELEFONO
    assert FAMILIAR in mensaje.saludo
    esperado = texto_detalle_escalado("p2_fall_cannot_get_up", PERSONA, urgente=True)
    assert esperado in mensaje.detalle


def test_pide_el_permiso_de_avisos_a_la_familia() -> None:
    repo = RepositorioEscaladoFalso()

    _servicio(repo).procesar(_escalada())

    assert repo.permiso_pedido == PERMISO_AVISOS == "alert_calls"


@pytest.mark.parametrize(
    ("proposito", "esperado"),
    [
        ("protocol_fall", "p2_no_response"),
        ("protocol_inactivity", "p3_no_response"),
        ("protocol_geofence", "p4_no_response"),
    ],
)
def test_el_no_responde_deriva_la_clave_del_texto_del_protocolo(
    proposito: str, esperado: str
) -> None:
    canal = CanalFalso()

    _servicio(RepositorioEscaladoFalso(), canal).procesar(_escalada(proposito))

    detalle = canal.llamadas[0][1].detalle
    assert texto_detalle_escalado(esperado, PERSONA, urgente=True) in detalle


def test_el_texto_explicito_manda_sobre_el_derivado() -> None:
    canal = CanalFalso()

    _servicio(RepositorioEscaladoFalso(), canal).procesar(
        _escalada(codigo_texto="p2_fall_help", nivel=NivelEscalado.FAMILY)
    )

    detalle = canal.llamadas[0][1].detalle
    assert "necesita ayuda" in detalle
    assert "ahora mismo" not in detalle


def test_sin_texto_conocido_usa_el_generico_y_lo_registra(
    caplog: pytest.LogCaptureFixture,
) -> None:
    canal = CanalFalso()

    with caplog.at_level(logging.WARNING):
        resultado = _servicio(RepositorioEscaladoFalso(), canal).procesar(
            _escalada("protocol_watch", codigo_salida="x")
        )

    assert resultado is ResultadoEscalado.LLAMADA
    assert "por una alerta importante" in canal.llamadas[0][1].detalle
    assert _registros(caplog, "escalado_texto_generico")


# --- No aplica / ya escalada -------------------------------------------------


@pytest.mark.parametrize("proposito", ["checkin", "alert_notice", "otro"])
def test_solo_escalan_las_llamadas_de_protocolo(proposito: str) -> None:
    repo = RepositorioEscaladoFalso()
    canal = CanalFalso()

    resultado = _servicio(repo, canal).procesar(_escalada(proposito))

    assert resultado is ResultadoEscalado.NO_APLICA
    assert repo.orden == []
    assert canal.llamadas == []


def test_un_checkin_sin_alerta_solo_deja_registro(
    caplog: pytest.LogCaptureFixture,
) -> None:
    repo = RepositorioEscaladoFalso()

    with caplog.at_level(logging.INFO):
        _servicio(repo).escalar(_escalada("checkin", NivelEscalado.FAMILY))

    registro = _registros(caplog, "escalado_procesado")
    assert registro[0].resultado == "no_aplica"  # type: ignore[attr-defined]
    assert repo.reclamadas == []


def test_si_alguien_ya_escalo_no_se_hace_nada() -> None:
    repo = RepositorioEscaladoFalso(reclamacion=None)
    canal = CanalFalso()

    resultado = _servicio(repo, canal).procesar(_escalada())

    assert resultado is ResultadoEscalado.YA_ESCALADA
    assert canal.llamadas == []
    assert repo.reservas == []
    assert repo.liberadas == []


def test_dos_disparadores_a_la_vez_producen_una_sola_llamada() -> None:
    repo = RepositorioEscaladoFalso()
    canal = CanalFalso()
    servicio = _servicio(repo, canal)

    primero = servicio.procesar(_escalada())
    segundo = servicio.procesar(_escalada())

    assert (primero, segundo) == (
        ResultadoEscalado.LLAMADA,
        ResultadoEscalado.YA_ESCALADA,
    )
    assert len(canal.llamadas) == 1


def test_una_reclamacion_sin_regla_no_llama() -> None:
    repo = RepositorioEscaladoFalso(
        reclamacion=Reclamacion(ALERT_ID, PERSON_ID, None, "critical")
    )

    resultado = _servicio(repo).procesar(_escalada())

    assert resultado is ResultadoEscalado.SIN_ALERTA


def test_una_reclamacion_sin_alerta_no_llama() -> None:
    repo = RepositorioEscaladoFalso(
        reclamacion=Reclamacion(None, PERSON_ID, None, None)
    )
    canal = CanalFalso()

    resultado = _servicio(repo, canal).procesar(_escalada())

    assert resultado is ResultadoEscalado.SIN_ALERTA
    assert canal.llamadas == []


# --- Descartes: la reclamación se queda (nadie más podría avisar) ------------


@pytest.mark.parametrize(
    ("ajuste", "esperado"),
    [
        ({"nombre": None}, ResultadoEscalado.SIN_PERSONA),
        ({"consentimiento": False}, ResultadoEscalado.SIN_CONSENTIMIENTO),
        ({"contacto": None}, ResultadoEscalado.SIN_CONTACTO),
        ({"reserva_libre": False}, ResultadoEscalado.YA_AVISADA),
        ({"intentos": IntentosAviso(1, 0, 1)}, ResultadoEscalado.YA_AVISADA),
        (
            {"intentos": IntentosAviso(INTENTOS_MAXIMOS, INTENTOS_MAXIMOS, 3)},
            ResultadoEscalado.INTENTOS_AGOTADOS,
        ),
    ],
)
def test_los_descartes_no_llaman_y_dejan_la_reclamacion(
    ajuste: dict[str, object], esperado: ResultadoEscalado
) -> None:
    repo = RepositorioEscaladoFalso(**ajuste)  # type: ignore[arg-type]
    canal = CanalFalso()

    resultado = _servicio(repo, canal).procesar(_escalada())

    assert resultado is esperado
    assert canal.llamadas == []
    assert repo.liberadas == []
    assert repo.reclamadas != []


def test_fuera_de_la_lista_blanca_no_llama() -> None:
    repo = RepositorioEscaladoFalso()
    canal = CanalFalso()
    lista = ListaBlanca(frozenset({"+34699999999"}))

    resultado = _servicio(repo, canal, lista).procesar(_escalada())

    assert resultado is ResultadoEscalado.FUERA_LISTA_BLANCA
    assert canal.llamadas == []
    assert repo.reservas == []


def test_con_lista_blanca_vacia_no_llama_a_nadie() -> None:
    canal = CanalFalso()

    resultado = _servicio(
        RepositorioEscaladoFalso(), canal, ListaBlanca(frozenset())
    ).procesar(_escalada())

    assert resultado is ResultadoEscalado.FUERA_LISTA_BLANCA
    assert canal.llamadas == []


def test_tras_un_fallo_previo_reserva_el_intento_siguiente() -> None:
    repo = RepositorioEscaladoFalso(intentos=IntentosAviso(2, 2, 2))

    resultado = _servicio(repo).procesar(_escalada())

    assert resultado is ResultadoEscalado.LLAMADA
    assert repo.reservas[0].intento == 3


# --- Fallos y compensación ---------------------------------------------------


@pytest.mark.parametrize(
    "metodo",
    [
        "nombre_persona",
        "tiene_consentimiento",
        "contacto_principal",
        "intentos_aviso",
        "reservar_aviso",
    ],
)
def test_un_fallo_de_la_base_antes_de_llamar_libera_y_relanza(metodo: str) -> None:
    repo = RepositorioEscaladoFalso(errores={metodo: error_base_datos()})
    canal = CanalFalso()

    with pytest.raises(ErrorBaseDatos):
        _servicio(repo, canal).procesar(_escalada())

    assert canal.llamadas == []
    assert repo.liberadas == [CALL_ID]
    assert repo.reclamadas == []


def test_si_falla_reclamar_no_hay_nada_que_liberar() -> None:
    repo = RepositorioEscaladoFalso(errores={"reclamar": error_base_datos()})

    with pytest.raises(ErrorBaseDatos):
        _servicio(repo).procesar(_escalada())

    assert repo.liberadas == []


def test_si_falla_la_llamada_marca_el_fallo_libera_y_relanza() -> None:
    repo = RepositorioEscaladoFalso()
    canal = CanalFalso(error=ErrorConnect("rechazada"))

    with pytest.raises(ErrorConnect):
        _servicio(repo, canal).procesar(_escalada())

    assert repo.fallos == [(NUEVO_ID, "error_connect")]
    assert repo.liberadas == [CALL_ID]
    assert repo.reclamadas == []
    assert repo.contactos_registrados == []


def test_un_error_inesperado_al_llamar_tambien_compensa() -> None:
    repo = RepositorioEscaladoFalso()
    canal = CanalFalso(error=RuntimeError("raro"))

    with pytest.raises(RuntimeError):
        _servicio(repo, canal).procesar(_escalada())

    assert repo.fallos == [(NUEVO_ID, "error_interno")]
    assert repo.liberadas == [CALL_ID]


def test_el_reintento_tras_un_fallo_de_canal_vuelve_a_escalar_una_vez() -> None:
    repo = RepositorioEscaladoFalso()
    canal = CanalFalso(error=ErrorConnect("rechazada"))
    servicio = _servicio(repo, canal)
    with pytest.raises(ErrorConnect):
        servicio.procesar(_escalada())
    canal.error = None
    repo.intentos = IntentosAviso(1, 1, 1)

    resultado = servicio.procesar(_escalada())

    assert resultado is ResultadoEscalado.LLAMADA
    assert [r.intento for r in repo.reservas] == [1, 2]
    assert len(canal.llamadas) == 2


def test_si_falla_marcar_el_fallo_se_libera_igualmente() -> None:
    repo = RepositorioEscaladoFalso(errores={"registrar_fallo": error_base_datos()})
    canal = CanalFalso(error=ErrorConnect("rechazada"))

    with pytest.raises(ErrorConnect):
        _servicio(repo, canal).procesar(_escalada())

    assert repo.liberadas == [CALL_ID]


def test_si_falla_la_liberacion_se_registra_y_se_relanza_el_error_original(
    caplog: pytest.LogCaptureFixture,
) -> None:
    repo = RepositorioEscaladoFalso(errores={"liberar": error_base_datos()})
    canal = CanalFalso(error=ErrorConnect("rechazada"))

    with caplog.at_level(logging.ERROR), pytest.raises(ErrorConnect):
        _servicio(repo, canal).procesar(_escalada())

    assert _registros(caplog, "escalado_liberacion_fallida")


def test_si_la_llamada_sale_pero_no_se_guarda_el_contacto_no_se_libera() -> None:
    repo = RepositorioEscaladoFalso(errores={"registrar_contacto": error_base_datos()})
    canal = CanalFalso()

    resultado = _servicio(repo, canal).procesar(_escalada())

    assert resultado is ResultadoEscalado.LLAMADA_SIN_REGISTRO
    assert len(canal.llamadas) == 1
    assert repo.liberadas == []
    assert repo.fallos == []


# --- Registro sin datos personales ------------------------------------------


def test_los_logs_no_llevan_datos_personales(
    caplog: pytest.LogCaptureFixture,
) -> None:
    repo = RepositorioEscaladoFalso(errores={"liberar": error_base_datos()})
    canal = CanalFalso(error=ErrorConnect("rechazada"))

    with caplog.at_level(logging.DEBUG):
        with pytest.raises(ErrorConnect):
            _servicio(repo, canal).escalar(_escalada())
        _servicio(RepositorioEscaladoFalso(), CanalFalso()).escalar(_escalada())

    registro = caplog.text + repr([_extras(r) for r in caplog.records])
    assert caplog.records
    for dato in (CALL_ID, NUEVO_ID, ALERT_ID, PERSON_ID, CONTACTO_ID):
        assert dato not in registro
    for dato in (TELEFONO, PERSONA, FAMILIAR):
        assert dato not in registro


def test_escalar_registra_el_fallo_y_lo_relanza(
    caplog: pytest.LogCaptureFixture,
) -> None:
    canal = CanalFalso(error=ErrorConnect("rechazada"))

    with caplog.at_level(logging.INFO), pytest.raises(ErrorConnect):
        _servicio(RepositorioEscaladoFalso(), canal).escalar(_escalada())

    fallos = _registros(caplog, "escalado_fallido")
    assert len(fallos) == 1
    assert fallos[0].codigo == "error_connect"  # type: ignore[attr-defined]


def test_escalar_registra_un_error_inesperado_con_su_tipo(
    caplog: pytest.LogCaptureFixture,
) -> None:
    canal = CanalFalso(error=RuntimeError("raro"))

    with caplog.at_level(logging.INFO), pytest.raises(RuntimeError):
        _servicio(RepositorioEscaladoFalso(), canal).escalar(_escalada())

    fallos = _registros(caplog, "escalado_fallido")
    assert fallos[0].tipo == "RuntimeError"  # type: ignore[attr-defined]


def test_escalar_registra_el_resultado(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO):
        _servicio(RepositorioEscaladoFalso()).escalar(_escalada())

    registro = _registros(caplog, "escalado_procesado")
    assert registro[0].resultado == "llamada"  # type: ignore[attr-defined]
    assert registro[0].proposito == "protocol_fall"  # type: ignore[attr-defined]
    assert registro[0].levelno == logging.INFO


def test_un_descarte_sin_aviso_se_registra_como_advertencia(
    caplog: pytest.LogCaptureFixture,
) -> None:
    repo = RepositorioEscaladoFalso(contacto=None)

    with caplog.at_level(logging.INFO):
        _servicio(repo).escalar(_escalada())

    registro = _registros(caplog, "escalado_procesado")
    assert registro[0].levelno == logging.WARNING


# --- Escalador desactivado ---------------------------------------------------


def test_el_escalador_desactivado_solo_registra(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.INFO):
        EscaladorDesactivado().escalar(_escalada())

    registro = _registros(caplog, "escalado_desactivado")
    assert len(registro) == 1
    assert registro[0].proposito == "protocol_fall"  # type: ignore[attr-defined]
    assert registro[0].nivel == "family_urgent"  # type: ignore[attr-defined]
    assert CALL_ID not in caplog.text


# --- Todos los protocolos y niveles producen un mensaje ----------------------


def test_cada_nivel_y_protocolo_produce_un_mensaje_con_el_112() -> None:
    for proposito, nivel in product(PROPOSITOS_PROTOCOLO, NivelEscalado):
        canal = CanalFalso()

        _servicio(RepositorioEscaladoFalso(), canal).procesar(
            _escalada(proposito, nivel)
        )

        assert "112" in canal.llamadas[0][1].detalle


# --- E2 y la reclamación viva o huérfana (H2) -----------------------------------


def _e2() -> Escalada:
    return _escalada(desde_fin_llamada=True)


def _reclamada_hace(
    segundos: float | None, **kwargs: object
) -> RepositorioEscaladoFalso:
    """Repositorio cuya llamada ya fue reclamada por otro hace `segundos`."""
    repo = RepositorioEscaladoFalso(**kwargs)  # type: ignore[arg-type]
    repo.reclamadas.append((CALL_ID, "family_urgent"))
    repo.edad = segundos
    return repo


def test_la_caducidad_supera_el_timeout_de_e1() -> None:
    assert CADUCIDAD_RECLAMACION_S == 60
    assert CADUCIDAD_RECLAMACION_S > 25


def test_escalado_en_curso_es_un_error_del_dominio_con_codigo() -> None:
    assert issubclass(EscaladoEnCurso, ErrorCallbot)
    assert EscaladoEnCurso.codigo == "escalado_en_curso"


def test_e2_con_reclamacion_viva_y_sin_aviso_salido_pide_reintento() -> None:
    repo = _reclamada_hace(10.0)
    canal = CanalFalso()

    with pytest.raises(EscaladoEnCurso):
        _servicio(repo, canal).procesar(_e2())

    assert canal.llamadas == []
    assert repo.retomadas == []
    assert repo.liberadas == []


def test_e2_con_reclamacion_viva_pero_aviso_ya_salido_termina_bien() -> None:
    repo = _reclamada_hace(10.0, aviso_ya_salido=True)
    canal = CanalFalso()

    resultado = _servicio(repo, canal).procesar(_e2())

    assert resultado is ResultadoEscalado.YA_ESCALADA
    assert canal.llamadas == []
    assert repo.retomadas == []


def test_e2_retoma_la_reclamacion_caducada_y_llama_una_sola_vez() -> None:
    repo = _reclamada_hace(CADUCIDAD_RECLAMACION_S + 1)
    canal = CanalFalso()
    servicio = _servicio(repo, canal)

    primero = servicio.procesar(_e2())
    segundo = servicio.procesar(_e2())

    assert primero is ResultadoEscalado.LLAMADA
    assert segundo is ResultadoEscalado.YA_ESCALADA
    assert len(canal.llamadas) == 1
    assert repo.retomadas == [(CALL_ID, "family_urgent", CADUCIDAD_RECLAMACION_S)]
    assert repo.reservas[0].parent_call_id == CALL_ID


def test_el_reintento_tras_el_en_curso_retoma_cuando_caduca() -> None:
    repo = _reclamada_hace(10.0)
    canal = CanalFalso()
    servicio = _servicio(repo, canal)
    with pytest.raises(EscaladoEnCurso):
        servicio.procesar(_e2())

    repo.edad = CADUCIDAD_RECLAMACION_S + 60.0  # el reintento llega ~1 min después
    resultado = servicio.procesar(_e2())

    assert resultado is ResultadoEscalado.LLAMADA
    assert len(canal.llamadas) == 1


def test_e2_con_la_reclamacion_justo_en_el_limite_ya_se_retoma() -> None:
    repo = _reclamada_hace(float(CADUCIDAD_RECLAMACION_S))

    resultado = _servicio(repo).procesar(_e2())

    assert resultado is ResultadoEscalado.LLAMADA


def test_e2_si_otro_retoma_primero_no_llama() -> None:
    repo = _reclamada_hace(CADUCIDAD_RECLAMACION_S + 1)
    repo.retomadas.append(("otro", "family_urgent", CADUCIDAD_RECLAMACION_S))
    canal = CanalFalso()

    resultado = _servicio(repo, canal).procesar(_e2())

    assert resultado is ResultadoEscalado.YA_ESCALADA
    assert canal.llamadas == []


def test_e2_con_la_reclamacion_liberada_entre_medias_pide_reintento() -> None:
    repo = _reclamada_hace(0.0)  # E1 la soltó justo después de rechazarnos

    with pytest.raises(EscaladoEnCurso):
        _servicio(repo).procesar(_e2())


def test_una_llamada_no_elegible_no_se_retoma_nunca() -> None:
    """Inactividad nocturna u otro propósito: no hay nada que recoger."""
    repo = _reclamada_hace(None)
    canal = CanalFalso()

    resultado = _servicio(repo, canal).procesar(_e2())

    assert resultado is ResultadoEscalado.YA_ESCALADA
    assert repo.retomadas == []
    assert canal.llamadas == []


def test_e1_con_la_reclamacion_rechazada_no_hace_nada_mas() -> None:
    repo = _reclamada_hace(CADUCIDAD_RECLAMACION_S + 100.0)
    canal = CanalFalso()

    resultado = _servicio(repo, canal).procesar(_escalada())

    assert resultado is ResultadoEscalado.YA_ESCALADA
    assert repo.orden == ["reclamar"]
    assert canal.llamadas == []


def test_la_retoma_que_falla_antes_de_llamar_libera_y_relanza() -> None:
    repo = _reclamada_hace(CADUCIDAD_RECLAMACION_S + 1)
    repo.errores["nombre_persona"] = error_base_datos()

    with pytest.raises(ErrorBaseDatos):
        _servicio(repo).procesar(_e2())

    assert repo.liberadas == [CALL_ID]


def test_la_retoma_respeta_el_tope_de_intentos() -> None:
    repo = _reclamada_hace(
        CADUCIDAD_RECLAMACION_S + 1,
        intentos=IntentosAviso(INTENTOS_MAXIMOS, INTENTOS_MAXIMOS, INTENTOS_MAXIMOS),
    )
    canal = CanalFalso()

    resultado = _servicio(repo, canal).procesar(_e2())

    assert resultado is ResultadoEscalado.INTENTOS_AGOTADOS
    assert canal.llamadas == []


def test_la_retoma_con_un_aviso_vivo_reservado_no_avisa_dos_veces() -> None:
    """Aviso en marcha (no fallido ni huérfano): el recuento lo da por hecho."""
    repo = _reclamada_hace(CADUCIDAD_RECLAMACION_S + 1, intentos=IntentosAviso(1, 0, 1))
    canal = CanalFalso()

    resultado = _servicio(repo, canal).procesar(_e2())

    assert resultado is ResultadoEscalado.YA_AVISADA
    assert canal.llamadas == []


def test_en_curso_se_registra_como_aviso_sin_error(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    repo = _reclamada_hace(5.0)

    with pytest.raises(EscaladoEnCurso):
        _servicio(repo).escalar(_e2())

    assert _registros(caplog, "escalado_fallido") == []
    registro = _registros(caplog, "escalado_en_curso")
    assert registro[0].levelno == logging.WARNING
    assert CALL_ID not in caplog.text
