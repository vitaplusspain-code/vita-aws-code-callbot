import ast
import inspect
import json
from pathlib import Path
from typing import Any

import acciones
import protocolos
import pytest
from acciones import Demo, ErrorDemo, EstadoProtocolo
from personas import PERSONAS
from test_demo_acciones import (
    ALERT_ID,
    CALL_ID,
    ENTORNO,
    FRANCISCO,
    HttpFalso,
    _clientes,
    _config,
    _demo,
    _fila,
    _ok,
    _uuid_param,
)

HIJA_ID = "33333333-3333-4333-8333-333333333333"
OTRO_ID = "44444444-4444-4444-8444-444444444444"


def _esperar_sql(
    rds: Any,
    sql: str,
    parametros: list[dict[str, Any]],
    filas: list[dict[str, Any]] | None = None,
) -> None:
    rds.add_response(
        "execute_statement",
        {"formattedRecords": json.dumps(filas or [])},
        expected_params={
            "resourceArn": ENTORNO["DB_CLUSTER_ARN"],
            "secretArn": ENTORNO["DB_SECRET_ARN"],
            "database": "base",
            "sql": sql,
            "formatRecordsAs": "JSON",
            "parameters": parametros,
        },
    )


def _fila_protocolo(**campos: Any) -> dict[str, Any]:
    base = {
        "purpose": "protocol_fall",
        "protocol_exit": "fall_cannot_get_up",
        "escalation": "family_urgent",
        "escalated_at": "2026-11-26 12:01:00",
        "human_validation_required": False,
        "emergency_recommended": False,
    }
    return _fila(**{**base, **campos})


# -- Opciones del desplegable ------------------------------------------------


def test_el_desplegable_tiene_las_cinco_opciones_en_orden() -> None:
    assert list(protocolos.HITOS) == [
        "Hito 1 · Aviso urgente al familiar (SOS)",
        "P2 · Posible caída",
        "P3 · Inactividad prolongada",
        "P4 · Salida de la zona habitual",
        "Hito 2 · Llamada del abuelit@",
    ]
    assert all(len(texto) > 20 for texto in protocolos.HITOS.values())


def test_cada_protocolo_se_busca_por_su_opcion() -> None:
    for protocolo in protocolos.PROTOCOLOS:
        assert protocolos.protocolo_por_hito(protocolo.hito) is protocolo
    assert protocolos.protocolo_por_hito(protocolos.HITO_AVISO) is None
    assert protocolos.protocolo_por_hito(protocolos.HITO_COMPANIA) is None


def test_las_alertas_simuladas_son_las_del_plan() -> None:
    datos = {
        p.codigo: (p.rule_id, p.severity, p.detail, p.proposito)
        for p in protocolos.PROTOCOLOS
    }

    assert datos == {
        "P2": ("watch_alarm", "critical", {"kind": "fall"}, "protocol_fall"),
        "P3": (
            protocolos.REGLA_INACTIVIDAD,
            "high",
            {"inactive_minutes": 180},
            "protocol_inactivity",
        ),
        "P4": ("unexpected_exit", "high", {"zone": "casa"}, "protocol_geofence"),
    }


def test_los_rule_id_coinciden_con_el_catalogo_del_core() -> None:
    try:
        from core.protocolos import catalogo
    except ImportError:
        pytest.skip("core/protocolos/catalogo.py aún no está integrado en esta rama")
    fuente = inspect.getsource(catalogo)

    for regla in (
        protocolos.REGLA_CAIDA_RELOJ,
        protocolos.REGLA_INACTIVIDAD,
        protocolos.REGLA_SALIDA_INESPERADA,
    ):
        assert regla in fuente


def test_las_salidas_se_traducen_a_lenguaje_llano() -> None:
    assert (
        protocolos.texto_salida("protocol_fall", "fall_cannot_get_up")
        == "Se ha caído y no puede levantarse"
    )
    assert protocolos.texto_salida("protocol_inactivity", "cannot_move")
    assert protocolos.texto_salida("protocol_geofence", "asks_help")


def test_una_salida_desconocida_o_vacia_no_rompe_el_panel() -> None:
    assert protocolos.texto_salida("protocol_fall", "nueva") == "nueva"
    assert protocolos.texto_salida("otro", "no_response") == "no_response"
    assert protocolos.texto_salida(None, None) == "Todavía sin salida"
    assert protocolos.texto_salida("protocol_fall", "") == "Todavía sin salida"


def test_todas_las_salidas_del_plan_tienen_texto_propio() -> None:
    esperadas = {
        "protocol_fall": (
            "no_fall fall_ok fall_help fall_cannot_get_up fall_unwell no_response"
        ),
        "protocol_inactivity": "ok needs_help cannot_move urgent no_response",
        "protocol_geofence": (
            "expected_ok unexpected_controlled disoriented asks_help no_response"
        ),
    }
    for proposito, codigos in esperadas.items():
        for codigo in codigos.split():
            assert protocolos.texto_salida(proposito, codigo) != codigo


def test_los_niveles_de_aviso_se_traducen() -> None:
    assert protocolos.texto_escalado("none") == "Sin aviso al familiar"
    assert protocolos.texto_escalado("family") == "Aviso al familiar"
    assert protocolos.texto_escalado("family_urgent") == "Aviso urgente al familiar"
    assert protocolos.texto_escalado(None) == "Pendiente de decidir"
    assert protocolos.texto_escalado("raro") == "raro"


# -- Lanzar un protocolo -----------------------------------------------------


@pytest.mark.parametrize("protocolo", protocolos.PROTOCOLOS, ids=lambda p: p.codigo)
def test_lanzar_protocolo_inserta_la_alerta_y_llama_a_la_api(
    protocolo: protocolos.Protocolo,
) -> None:
    demo, rds, _, http = _demo()
    _esperar_sql(
        rds,
        acciones._SQL_ALERTA_PROTOCOLO,
        [
            _uuid_param("id", ALERT_ID),
            _uuid_param("person_id", FRANCISCO.mayor_id),
            {"name": "rule_id", "value": {"stringValue": protocolo.rule_id}},
            {"name": "severity", "value": {"stringValue": protocolo.severity}},
            {
                "name": "explanation",
                "value": {"stringValue": json.dumps({"reason": protocolo.motivo})},
            },
            {
                "name": "detail",
                "value": {"stringValue": json.dumps(dict(protocolo.detail))},
            },
        ],
    )

    with rds:
        resultado = demo.lanzar_protocolo(FRANCISCO, protocolo.codigo)

    assert resultado.alert_id == ALERT_ID
    assert resultado.estado_http == 202
    peticion = http.peticiones[0]
    assert peticion.full_url == "https://api.example.test/v1/avisos"
    assert json.loads(peticion.data) == {"alert_id": ALERT_ID}


def test_lanzar_protocolo_usa_un_id_nuevo_cada_vez() -> None:
    rds, lambda_, stub_rds, _ = _clientes()
    ids = iter([OTRO_ID, ALERT_ID])
    demo = Demo(
        _config(), rds, lambda_, abrir_url=HttpFalso(), nuevo_id=lambda: next(ids)
    )
    _ok(stub_rds)
    _ok(stub_rds)
    with stub_rds:
        primero = demo.lanzar_protocolo(FRANCISCO, "P2")
        segundo = demo.lanzar_protocolo(FRANCISCO, "P2")

    assert primero.alert_id != segundo.alert_id


def test_lanzar_protocolo_rechaza_un_codigo_desconocido_sin_tocar_nada() -> None:
    demo, rds, _, http = _demo()

    with rds, pytest.raises(ErrorDemo):
        demo.lanzar_protocolo(FRANCISCO, "P9")

    assert http.peticiones == []


def test_lanzar_protocolo_no_llama_a_la_api_si_la_base_falla() -> None:
    demo, rds, _, http = _demo()
    rds.add_client_error("execute_statement", "BadRequestException")

    with rds, pytest.raises(ErrorDemo, match="BadRequestException"):
        demo.lanzar_protocolo(FRANCISCO, "P3")

    assert http.peticiones == []


# -- Hito 1: la consulta filtra por `purpose` ----------------------------------


def test_el_hito_1_solo_mira_la_llamada_de_aviso_al_familiar() -> None:
    sql = acciones._SQL_LLAMADA_ALERTA

    assert "purpose = 'alert_notice'" in sql
    assert "alert_id = CAST(:alert_id AS uuid)" in sql


def test_el_hito_1_sigue_leyendo_la_llamada_por_alert_id() -> None:
    demo, rds, _, _ = _demo()
    _esperar_sql(
        rds,
        acciones._SQL_LLAMADA_ALERTA,
        [_uuid_param("alert_id", ALERT_ID)],
        [_fila()],
    )

    with rds:
        estado = demo.estado_llamada(FRANCISCO, alert_id=ALERT_ID)

    assert estado is not None
    assert estado.fase == "marcando"


# -- Carril de la persona ------------------------------------------------------


def test_la_consulta_del_protocolo_filtra_por_purpose_de_protocolo() -> None:
    sql = acciones._SQL_LLAMADA_PROTOCOLO

    for proposito in protocolos.PROPOSITOS_PROTOCOLO:
        assert f"'{proposito}'" in sql
    assert "'alert_notice'" not in sql
    for columna in (
        "protocol_exit",
        "escalation",
        "escalated_at",
        "human_validation_required",
        "emergency_recommended",
        "purpose",
    ):
        assert columna in sql


def test_estado_protocolo_lee_la_llamada_a_la_persona() -> None:
    demo, rds, _, _ = _demo()
    _esperar_sql(
        rds,
        acciones._SQL_LLAMADA_PROTOCOLO,
        [_uuid_param("alert_id", ALERT_ID)],
        [
            _fila_protocolo(
                outcome="answered",
                answered_at="2026-11-26 12:00:05",
                ended_at="2026-11-26 12:00:50",
                human_validation_required=True,
                emergency_recommended=True,
            )
        ],
    )

    with rds:
        estado = demo.estado_protocolo(ALERT_ID)

    assert isinstance(estado, EstadoProtocolo)
    assert estado.llamada.call_id == CALL_ID
    assert estado.llamada.fase == "terminada"
    assert estado.llamada.duracion_s == 45
    assert estado.proposito == "protocol_fall"
    assert estado.salida == "fall_cannot_get_up"
    assert estado.escalado == "family_urgent"
    assert estado.escalado_ya is True
    assert estado.validacion_humana is True
    assert estado.emergencias is True


def test_estado_protocolo_sin_salida_ni_escalado_todavia() -> None:
    demo, rds, _, _ = _demo()
    _ok(
        rds,
        [
            _fila_protocolo(
                protocol_exit=None,
                escalation=None,
                escalated_at=None,
                human_validation_required=None,
                emergency_recommended=None,
            )
        ],
    )

    with rds:
        estado = demo.estado_protocolo(ALERT_ID)

    assert estado is not None
    assert estado.salida is None
    assert estado.escalado is None
    assert estado.escalado_ya is False
    assert estado.validacion_humana is False
    assert estado.emergencias is False


def test_estado_protocolo_es_none_si_no_hay_fila_de_protocolo() -> None:
    demo, rds, _, _ = _demo()
    _ok(rds, [])

    with rds:
        assert demo.estado_protocolo(ALERT_ID) is None


# -- Carril del familiar -------------------------------------------------------


def test_el_aviso_al_familiar_se_busca_por_la_llamada_madre() -> None:
    demo, rds, _, _ = _demo()
    _esperar_sql(
        rds,
        acciones._SQL_LLAMADA_HIJA,
        [_uuid_param("parent_call_id", CALL_ID)],
        [_fila(id=HIJA_ID)],
    )

    with rds:
        estado = demo.estado_aviso_familiar(ALERT_ID, CALL_ID)

    assert estado is not None
    assert estado.call_id == HIJA_ID
    assert estado.fase == "marcando"


def test_la_consulta_hija_solo_mira_avisos_al_familiar() -> None:
    sql = acciones._SQL_LLAMADA_HIJA

    assert "parent_call_id = CAST(:parent_call_id AS uuid)" in sql
    assert "purpose = 'alert_notice'" in sql


def test_sin_llamada_a_la_persona_el_aviso_se_busca_por_alert_id() -> None:
    demo, rds, _, _ = _demo()
    _esperar_sql(
        rds, acciones._SQL_LLAMADA_ALERTA, [_uuid_param("alert_id", ALERT_ID)], []
    )

    with rds:
        assert demo.estado_aviso_familiar(ALERT_ID, None) is None


# -- Fin del seguimiento -------------------------------------------------------


def _protocolo_estado(fase: str, escalado: str | None) -> EstadoProtocolo:
    return EstadoProtocolo(
        llamada=acciones.EstadoLlamada(CALL_ID, fase, False, 40, None),
        proposito="protocol_fall",
        salida="fall_help",
        escalado=escalado,
        escalado_ya=escalado not in (None, "none"),
        validacion_humana=False,
        emergencias=False,
    )


@pytest.mark.parametrize(
    ("persona", "escalado", "familiar_lanzado", "terminado"),
    [
        (None, None, False, False),
        ("en_curso", None, False, False),
        ("terminada", "none", False, True),
        ("terminada", None, False, False),
        ("terminada", "family", False, False),
        ("terminada", "family", True, True),
        ("sin_respuesta", "family_urgent", True, True),
        ("fallida", "none", False, True),
    ],
)
def test_el_seguimiento_del_protocolo_termina_cuando_no_queda_nada_por_ver(
    persona: str | None, escalado: str | None, familiar_lanzado: bool, terminado: bool
) -> None:
    estado = None if persona is None else _protocolo_estado(persona, escalado)

    assert acciones.protocolo_terminado(estado, familiar_lanzado) is terminado


# -- Seguridad -----------------------------------------------------------------


def test_el_sql_nuevo_va_parametrizado_y_sin_datos_incrustados() -> None:
    consultas = [
        acciones._SQL_ALERTA_PROTOCOLO,
        acciones._SQL_LLAMADA_PROTOCOLO,
        acciones._SQL_LLAMADA_HIJA,
    ]

    assert all(":" in sql for sql in consultas)
    assert not any("::" in sql for sql in consultas)
    assert not any(f.mayor_id in sql for f in PERSONAS for sql in consultas)
    assert "'watch_alarm'" not in acciones._SQL_ALERTA_PROTOCOLO


# -- Revisión: inmutabilidad, literales y límites ------------------------------


def test_el_detalle_de_la_alerta_es_inmutable() -> None:
    for protocolo in protocolos.PROTOCOLOS:
        with pytest.raises(TypeError):
            protocolo.detail["otro"] = 1  # type: ignore[index]


def test_un_protocolo_creado_con_un_dict_tambien_queda_inmutable() -> None:
    origen = {"kind": "fall"}
    protocolo = protocolos.Protocolo(
        codigo="PX",
        hito="PX",
        explicacion="x",
        proposito="protocol_fall",
        rule_id="r",
        severity="high",
        detail=origen,
        motivo="m",
    )
    origen["kind"] = "otro"

    assert protocolo.detail == {"kind": "fall"}
    with pytest.raises(TypeError):
        protocolo.detail["x"] = 1  # type: ignore[index]


def test_las_frases_literales_no_se_pintan_como_markdown() -> None:
    """Un `verbatim` nunca va a `st.write`, `st.caption`, etc. (enlaces, imágenes)."""
    ruta = Path(__file__).resolve().parents[2] / "demo" / "app.py"
    arbol = ast.parse(ruta.read_text(encoding="utf-8"))
    markdown = {"write", "caption", "warning", "info", "error", "markdown", "success"}
    culpables = [
        llamada.lineno
        for llamada in ast.walk(arbol)
        if isinstance(llamada, ast.Call)
        and isinstance(llamada.func, ast.Attribute)
        and isinstance(llamada.func.value, ast.Name)
        and llamada.func.value.id == "st"
        and llamada.func.attr in markdown
        and "verbatim" in ast.unparse(llamada)
    ]

    assert culpables == []


def test_el_limite_del_modo_directo_es_una_constante_explicita() -> None:
    ruta = Path(__file__).resolve().parents[2] / "demo" / "app.py"
    fuente = ruta.read_text(encoding="utf-8")

    assert "ESPERA_MODO_DIRECTO_S" in fuente
    assert "_sondeo_caducado(HITO_AVISO)" not in fuente


def test_todas_las_salidas_del_core_tienen_traduccion() -> None:
    try:
        from core.protocolos import catalogo
    except ImportError:
        pytest.skip("core/protocolos/catalogo.py aún no está integrado en esta rama")
    definidos = getattr(catalogo, "PROTOCOLOS", None)
    assert definidos is not None, "el catálogo del core debe exponer PROTOCOLOS"
    lista = definidos.values() if hasattr(definidos, "values") else definidos
    for protocolo in lista:
        salidas = protocolo.salidas
        codigos = salidas.keys() if hasattr(salidas, "keys") else salidas
        for codigo in codigos:
            codigo = getattr(codigo, "codigo", codigo)
            assert codigo in protocolos._SALIDAS[protocolo.proposito], codigo
