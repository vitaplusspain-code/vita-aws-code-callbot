import errno
import io
import json
import logging
import urllib.error
from collections.abc import Callable
from datetime import datetime, time
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import acciones
import boto3
import pytest
from acciones import (
    Config,
    ConfigIncompleta,
    Demo,
    ErrorDemo,
    EstadoLlamada,
    cargar_config,
)
from botocore.exceptions import (
    BotoCoreError,
    CredentialRetrievalError,
    EndpointConnectionError,
    NoCredentialsError,
    PartialCredentialsError,
    ProfileNotFound,
    SSOTokenLoadError,
    TokenRetrievalError,
    UnauthorizedSSOTokenError,
)
from botocore.response import StreamingBody
from botocore.stub import Stubber
from personas import PERSONAS

from core import lanzador

MADRID = ZoneInfo("Europe/Madrid")
ENTORNO = {
    "CALLBOT_API_URL": "https://api.example.test/v1/",
    "CALLBOT_API_KEY": "clave-secreta",
    "DB_CLUSTER_ARN": "arn:aws:rds:eu-west-1:1:cluster:x",
    "DB_SECRET_ARN": "arn:aws:secretsmanager:eu-west-1:1:secret:y",
    "DB_NAME": "base",
    "LANZADOR_FUNCION": "vita-dev-callbot-lanzar-checkin",
    "AWS_REGION": "eu-west-1",
    "AWS_PROFILE": "perfil",
}
CALL_ID = "11111111-1111-4111-8111-111111111111"
ALERT_ID = "22222222-2222-4222-8222-222222222222"
FRANCISCO = PERSONAS[0]


class RespuestaFalsa:
    def __init__(self, status: int) -> None:
        self.status = status

    def __enter__(self) -> "RespuestaFalsa":
        return self

    def __exit__(self, *_: object) -> None:
        return None


class HttpFalso:
    """Sustituye a `urlopen`: guarda la petición y devuelve o lanza lo pedido."""

    def __init__(self, resultado: int | Exception = 202) -> None:
        self.resultado = resultado
        self.peticiones: list[Any] = []
        self.timeouts: list[float] = []

    def __call__(self, peticion: Any, timeout: float) -> RespuestaFalsa:
        self.peticiones.append(peticion)
        self.timeouts.append(timeout)
        if isinstance(self.resultado, Exception):
            raise self.resultado
        return RespuestaFalsa(self.resultado)


def _config() -> Config:
    return cargar_config(ENTORNO)


def _clientes() -> tuple[Any, Any, Stubber, Stubber]:
    sesion = boto3.Session(region_name="eu-west-1")
    rds = sesion.client("rds-data")
    lambda_ = sesion.client("lambda")
    return rds, lambda_, Stubber(rds), Stubber(lambda_)


def _hora(texto: str) -> Callable[[], datetime]:
    ahora = datetime.fromisoformat(f"2026-11-26T{texto}").replace(tzinfo=MADRID)
    return lambda: ahora


def _demo(
    *,
    hora: str = "12:34",
    http: HttpFalso | None = None,
    esperas: list[float] | None = None,
    franja: str | None = None,
    inicio: str | None = None,
) -> tuple[Demo, Stubber, Stubber, HttpFalso]:
    rds, lambda_, stub_rds, stub_lambda = _clientes()
    entorno = dict(ENTORNO)
    if franja is not None:
        entorno["FRANJA_HORA_FIN"] = franja
    if inicio is not None:
        entorno["FRANJA_HORA_INICIO"] = inicio
    http = http or HttpFalso()
    guardadas = esperas if esperas is not None else []
    demo = Demo(
        cargar_config(entorno),
        rds,
        lambda_,
        abrir_url=http,
        ahora=_hora(hora),
        esperar=guardadas.append,
        nuevo_id=lambda: ALERT_ID,
    )
    return demo, stub_rds, stub_lambda, http


def _ok(stub: Stubber, filas: list[dict[str, Any]] | None = None) -> None:
    """Encola una respuesta correcta de `execute_statement` (formato JSON)."""
    stub.add_response(
        "execute_statement",
        {"numberOfRecordsUpdated": 0, "formattedRecords": json.dumps(filas or [])},
    )


def _lambda_responde(stub: Stubber, resumen: Any, *, error: str | None = None) -> None:
    cuerpo = json.dumps(resumen).encode()
    respuesta: dict[str, Any] = {
        "StatusCode": 200,
        "Payload": StreamingBody(io.BytesIO(cuerpo), len(cuerpo)),
    }
    if error:
        respuesta["FunctionError"] = error
    stub.add_response("invoke", respuesta)


# -- Configuración ---------------------------------------------------------


def test_cargar_config_normaliza_la_url_y_oculta_secretos() -> None:
    config = _config()

    assert config.api_url == "https://api.example.test/v1"
    assert "clave-secreta" not in repr(config)
    assert "arn:aws" not in repr(config)


def test_cargar_config_dice_que_variables_faltan() -> None:
    entorno = {k: v for k, v in ENTORNO.items() if k not in ("DB_NAME", "AWS_PROFILE")}
    entorno["CALLBOT_API_KEY"] = "  "

    with pytest.raises(ConfigIncompleta) as error:
        cargar_config(entorno)

    mensaje = str(error.value)
    assert "DB_NAME" in mensaje
    assert "AWS_PROFILE" in mensaje
    assert "CALLBOT_API_KEY" in mensaje
    assert "clave-secreta" not in mensaje


def test_cargar_config_rechaza_url_que_no_es_https() -> None:
    with pytest.raises(ConfigIncompleta, match="https"):
        cargar_config({**ENTORNO, "CALLBOT_API_URL": "http://api.example.test"})


def test_los_valores_por_defecto_de_la_franja_coinciden_con_los_del_lanzador() -> None:
    assert acciones.HORA_MINIMA == lanzador.HORA_MINIMA_LLAMADA == time(0, 0)
    assert acciones.HORA_MAXIMA == lanzador.HORA_MAXIMA_CALL_TIME == time(23, 59)
    config = cargar_config(ENTORNO)
    assert config.hora_minima == lanzador.HORA_MINIMA_LLAMADA
    assert config.hora_maxima == lanzador.HORA_MAXIMA_CALL_TIME


def test_el_reposo_no_depende_de_la_hora() -> None:
    sql_otras = acciones._SQL_REPOSO_ELEGIDA

    assert "call_time = NULL" in sql_otras
    assert ":reposo" not in sql_otras
    assert not hasattr(acciones, "HORA_REPOSO")


def test_los_datos_de_la_demo_arrancan_en_reposo_sin_hora() -> None:
    ruta = Path(acciones.__file__).parent / "datos-demo.sql"
    texto = ruta.read_text(encoding="utf-8")

    assert "03:00" not in texto
    assert texto.count("NULL, NULL, 'usted'") + texto.count("NULL, NULL, 'tu'") == 3


# -- Hito 1 ----------------------------------------------------------------


@pytest.mark.parametrize("tipo", ["sos", "fall"])
def test_aviso_urgente_inserta_la_alerta_y_llama_a_la_api(tipo: str) -> None:
    demo, rds, _, http = _demo()
    rds.add_response(
        "execute_statement",
        {"numberOfRecordsUpdated": 1, "formattedRecords": "[]"},
        expected_params={
            "resourceArn": ENTORNO["DB_CLUSTER_ARN"],
            "secretArn": ENTORNO["DB_SECRET_ARN"],
            "database": "base",
            "sql": acciones._SQL_ALERTA,
            "formatRecordsAs": "JSON",
            "parameters": [
                {
                    "name": "id",
                    "typeHint": "UUID",
                    "value": {"stringValue": ALERT_ID},
                },
                {
                    "name": "person_id",
                    "typeHint": "UUID",
                    "value": {"stringValue": FRANCISCO.mayor_id},
                },
                {
                    "name": "explanation",
                    "value": {
                        "stringValue": json.dumps(
                            {"reason": acciones._EXPLICACION[tipo]}
                        )
                    },
                },
                {
                    "name": "detail",
                    "value": {"stringValue": json.dumps({"kind": tipo})},
                },
            ],
        },
    )
    with rds:
        resultado = demo.avisar_urgente(FRANCISCO, tipo)

    assert resultado.alert_id == ALERT_ID
    assert resultado.estado_http == 202
    peticion = http.peticiones[0]
    assert peticion.full_url == "https://api.example.test/v1/avisos"
    assert peticion.get_method() == "POST"
    assert peticion.get_header("X-api-key") == "clave-secreta"
    assert json.loads(peticion.data) == {"alert_id": ALERT_ID}
    assert http.timeouts == [acciones.TIMEOUT_HTTP]


def test_aviso_urgente_usa_un_uuid_nuevo_cada_vez() -> None:
    rds, lambda_, stub_rds, _ = _clientes()
    demo = Demo(_config(), rds, lambda_, abrir_url=HttpFalso())
    ids: list[str] = []
    original = demo._sql

    def espiar(sql: str, parametros: list[dict[str, Any]]) -> list[dict[str, Any]]:
        ids.append(parametros[0]["value"]["stringValue"])
        return original(sql, parametros)

    demo._sql = espiar  # type: ignore[method-assign]
    _ok(stub_rds)
    _ok(stub_rds)
    with stub_rds:
        demo.avisar_urgente(FRANCISCO, "sos")
        demo.avisar_urgente(FRANCISCO, "sos")

    assert len(set(ids)) == 2


def test_aviso_urgente_rechaza_un_tipo_desconocido_sin_tocar_nada() -> None:
    demo, rds, _, http = _demo()

    with rds, pytest.raises(ErrorDemo):
        demo.avisar_urgente(FRANCISCO, "incendio")

    assert http.peticiones == []


@pytest.mark.parametrize(
    ("estado", "texto"), [(403, "clave"), (429, "esperar"), (500, "HTTP 500")]
)
def test_aviso_urgente_traduce_los_errores_http(estado: int, texto: str) -> None:
    error = urllib.error.HTTPError("https://x", estado, "m", None, None)  # type: ignore[arg-type]
    demo, rds, _, _ = _demo(http=HttpFalso(error))
    _ok(rds)

    with rds, pytest.raises(ErrorDemo, match=texto) as capturado:
        demo.avisar_urgente(FRANCISCO, "fall")

    assert "clave-secreta" not in str(capturado.value)


@pytest.mark.parametrize(
    "fallo", [urllib.error.URLError("sin red"), TimeoutError(), ConnectionResetError()]
)
def test_aviso_urgente_traduce_los_fallos_de_red(fallo: Exception) -> None:
    demo, rds, _, _ = _demo(http=HttpFalso(fallo))
    _ok(rds)

    with rds, pytest.raises(ErrorDemo, match="No se pudo contactar"):
        demo.avisar_urgente(FRANCISCO, "sos")


def test_aviso_urgente_no_llama_a_la_api_si_la_base_falla() -> None:
    demo, rds, _, http = _demo()
    rds.add_client_error("execute_statement", "BadRequestException")

    with rds, pytest.raises(ErrorDemo, match="BadRequestException"):
        demo.avisar_urgente(FRANCISCO, "sos")

    assert http.peticiones == []


# -- Hito 2 ----------------------------------------------------------------


def _encolar_preparacion(rds: Stubber) -> None:
    """Sin llamada previa, perfil, reposo de las otras, 4 borrados y reposo final."""
    for _ in range(1 + 1 + 1 + 4 + 1):
        _ok(rds)


def _esperar(rds: Stubber, sql: str, parametros: list[dict[str, Any]]) -> None:
    """Encola una respuesta que exige ese SQL y esos parámetros."""
    rds.add_response(
        "execute_statement",
        {"formattedRecords": "[]"},
        expected_params={
            "resourceArn": ENTORNO["DB_CLUSTER_ARN"],
            "secretArn": ENTORNO["DB_SECRET_ARN"],
            "database": "base",
            "sql": sql,
            "formatRecordsAs": "JSON",
            "parameters": parametros,
        },
    )


def _uuid_param(nombre: str, valor: str) -> dict[str, Any]:
    return {"name": nombre, "typeHint": "UUID", "value": {"stringValue": valor}}


def _reposo(persona: Any) -> list[dict[str, Any]]:
    return [_uuid_param("person_id", persona.mayor_id)]


def test_compania_prepara_la_base_e_invoca_el_lanzador() -> None:
    demo, rds, lambda_, _ = _demo(hora="12:34")
    elegida = [_uuid_param("person_id", FRANCISCO.mayor_id)]
    otras = [p.mayor_id for p in PERSONAS[1:]]
    _esperar(rds, acciones._SQL_LLAMADA_CHECKIN, elegida)
    _esperar(rds, acciones._SQL_PERFIL_ELEGIDA, elegida)
    _esperar(
        rds,
        "UPDATE callbot.callbot_profile SET call_time = NULL, "
        "updated_at = now() WHERE person_id IN "
        "(CAST(:o0 AS uuid), CAST(:o1 AS uuid))",
        [
            _uuid_param("o0", otras[0]),
            _uuid_param("o1", otras[1]),
        ],
    )
    for sql in acciones._SQL_BORRAR_CHECKIN:
        _esperar(rds, sql, elegida)
    _esperar(rds, acciones._SQL_REPOSO_ELEGIDA, _reposo(FRANCISCO))
    lambda_.add_response(
        "invoke",
        {
            "StatusCode": 200,
            "Payload": StreamingBody(io.BytesIO(b'{"estado":"ok","llamadas":1}'), 28),
        },
        expected_params={
            "FunctionName": "vita-dev-callbot-lanzar-checkin",
            "InvocationType": "RequestResponse",
            "Payload": b'{"origen": "demo-frontal"}',
        },
    )

    with rds, lambda_:
        resultado = demo.llamar_compania(FRANCISCO)

    assert resultado.lanzada
    assert not resultado.fuera_de_franja


def test_la_hora_de_llamada_se_calcula_en_la_base_sin_dos_puntos_dobles() -> None:
    sql = acciones._SQL_PERFIL_ELEGIDA

    assert "date_trunc('minute', now() AT TIME ZONE 'Europe/Madrid')" in sql
    assert "interval '1 minute'" in sql
    assert "::" not in sql
    assert ":hora" not in sql


@pytest.mark.parametrize("fase", [{}, {"answered_at": "2026-11-26 12:00:05"}])
def test_compania_se_niega_si_ya_hay_una_llamada_en_marcha(
    fase: dict[str, Any],
) -> None:
    demo, rds, lambda_, _ = _demo()
    _ok(rds, [_fila(**fase)])

    with rds, lambda_:  # ni un solo borrado ni invocación más
        resultado = demo.llamar_compania(FRANCISCO)

    assert not resultado.lanzada
    assert "en marcha" in resultado.mensaje


def test_compania_permite_repetir_si_la_anterior_ya_termino() -> None:
    demo, rds, lambda_, _ = _demo()
    _ok(rds, [_fila(outcome="answered")])
    for _ in range(1 + 1 + 4 + 1):
        _ok(rds)
    _lambda_responde(lambda_, {"estado": "ok", "llamadas": 1})

    with rds, lambda_:
        assert demo.llamar_compania(FRANCISCO).lanzada


def test_el_perfil_vuelve_a_reposo_cuando_el_lanzador_falla() -> None:
    demo, rds, lambda_, _ = _demo()
    for _ in range(1 + 1 + 1 + 4):
        _ok(rds)
    _esperar(rds, acciones._SQL_REPOSO_ELEGIDA, _reposo(FRANCISCO))
    lambda_.add_client_error("invoke", "ServiceException")

    with rds, lambda_, pytest.raises(ErrorDemo, match="ServiceException"):
        demo.llamar_compania(FRANCISCO)


def test_el_perfil_vuelve_a_reposo_si_falla_la_preparacion() -> None:
    demo, rds, lambda_, _ = _demo()
    _ok(rds)  # sin llamada previa
    _ok(rds)  # perfil
    rds.add_client_error("execute_statement", "BadRequestException")  # reposo otras
    _esperar(rds, acciones._SQL_REPOSO_ELEGIDA, _reposo(FRANCISCO))

    with rds, lambda_, pytest.raises(ErrorDemo, match="BadRequestException"):
        demo.llamar_compania(FRANCISCO)


def test_si_el_reposo_final_falla_no_tapa_el_resultado() -> None:
    demo, rds, lambda_, _ = _demo()
    for _ in range(1 + 1 + 1 + 4):
        _ok(rds)
    rds.add_client_error("execute_statement", "BadRequestException")
    _lambda_responde(lambda_, {"estado": "ok", "llamadas": 1})

    with rds, lambda_:
        assert demo.llamar_compania(FRANCISCO).lanzada


def test_los_borrados_siguen_el_orden_de_reiniciar_checkin() -> None:
    tablas = [s.split()[2] for s in acciones._SQL_BORRAR_CHECKIN]

    assert tablas == [
        "callbot.callbot_observation",
        "callbot.callbot_risk_signal",
        "callbot.callbot_checkin",
        "callbot.callbot_call",
    ]
    assert all(":person_id" in s for s in acciones._SQL_BORRAR_CHECKIN)


@pytest.mark.parametrize("hora", ["08:59", "20:46", "23:30", "00:10"])
def test_compania_fuera_de_franja_avisa_y_no_toca_nada(hora: str) -> None:
    demo, rds, lambda_, _ = _demo(hora=hora, inicio="09:00", franja="20:45")

    with rds, lambda_:
        resultado = demo.llamar_compania(FRANCISCO)

    assert resultado.fuera_de_franja
    assert not resultado.lanzada
    assert "09:00" in resultado.mensaje


@pytest.mark.parametrize("hora", ["09:00", "20:45"])
def test_compania_acepta_los_limites_de_la_franja(hora: str) -> None:
    demo, rds, lambda_, _ = _demo(hora=hora, inicio="09:00", franja="20:45")
    _encolar_preparacion(rds)
    _lambda_responde(lambda_, {"estado": "ok", "llamadas": 1})

    with rds, lambda_:
        resultado = demo.llamar_compania(FRANCISCO)

    assert resultado.lanzada


@pytest.mark.parametrize(
    ("resumen", "lanzada", "texto"),
    [
        ({"estado": "desactivado"}, False, "desactivadas"),
        ({"estado": "ok", "llamadas": 0, "fallos": 1}, False, "Connect"),
        ({"estado": "ok", "llamadas": 0, "fuera_lista_blanca": 1}, False, "lista"),
        ({"estado": "ok", "llamadas": 0, "ya_reservadas": 1}, False, "reservada"),
        ({"estado": "ok", "llamadas": 0}, False, "consentimiento"),
        ({"estado": "ok", "llamadas": 0, "llamadas_sin_registro": 1}, True, "sonar"),
    ],
)
def test_compania_traduce_el_resumen_del_lanzador(
    resumen: dict[str, Any], lanzada: bool, texto: str
) -> None:
    demo, rds, lambda_, _ = _demo()
    _encolar_preparacion(rds)
    _lambda_responde(lambda_, resumen)

    with rds, lambda_:
        resultado = demo.llamar_compania(PERSONAS[1])

    assert resultado.lanzada is lanzada
    assert texto in resultado.mensaje


def test_compania_con_error_en_el_lanzador() -> None:
    demo, rds, lambda_, _ = _demo()
    _encolar_preparacion(rds)
    _lambda_responde(lambda_, {"errorMessage": "x"}, error="Unhandled")

    with rds, lambda_, pytest.raises(ErrorDemo, match="lanzador ha fallado"):
        demo.llamar_compania(FRANCISCO)


def test_compania_con_respuesta_del_lanzador_ilegible() -> None:
    demo, rds, lambda_, _ = _demo()
    _encolar_preparacion(rds)
    lambda_.add_response(
        "invoke",
        {"StatusCode": 200, "Payload": StreamingBody(io.BytesIO(b"no json"), 7)},
    )

    with rds, lambda_, pytest.raises(ErrorDemo, match="ilegible"):
        demo.llamar_compania(FRANCISCO)


def test_compania_con_respuesta_del_lanzador_inesperada() -> None:
    demo, rds, lambda_, _ = _demo()
    _encolar_preparacion(rds)
    _lambda_responde(lambda_, ["lista"])

    with rds, lambda_, pytest.raises(ErrorDemo, match="inesperada"):
        demo.llamar_compania(FRANCISCO)


def test_compania_sin_permiso_para_invocar_no_enseña_arn() -> None:
    demo, rds, lambda_, _ = _demo()
    _encolar_preparacion(rds)
    lambda_.add_client_error(
        "invoke",
        "AccessDeniedException",
        "User arn:aws:iam::1:user/x is not authorized on arn:aws:lambda:...",
    )

    with rds, lambda_, pytest.raises(ErrorDemo) as error:
        demo.llamar_compania(FRANCISCO)

    assert "arn:" not in str(error.value)
    assert "permiso" in str(error.value)


def test_compania_con_fallo_de_red_en_el_lanzador() -> None:
    demo, rds, _, _ = _demo()
    _encolar_preparacion(rds)
    demo._lambda = _LambdaConFallo()

    with rds, pytest.raises(ErrorDemo, match="EndpointConnectionError"):
        demo.llamar_compania(FRANCISCO)


class _LambdaConFallo:
    def invoke(self, **_: object) -> None:
        raise EndpointConnectionError(endpoint_url="https://secreto.example")


# -- Errores de la base ----------------------------------------------------


def test_la_base_dormida_se_reintenta_con_esperas() -> None:
    esperas: list[float] = []
    demo, rds, _, _ = _demo(esperas=esperas)
    rds.add_client_error("execute_statement", "DatabaseResumingException")
    rds.add_client_error("execute_statement", "DatabaseResumingException")
    _ok(rds, [])

    with rds:
        assert demo.estado_llamada(FRANCISCO) is None

    assert esperas == [5.0, 10.0]


def test_la_base_dormida_acaba_en_error_claro() -> None:
    demo, rds, _, _ = _demo()
    for _ in range(4):
        rds.add_client_error("execute_statement", "DatabaseResumingException")

    with rds, pytest.raises(ErrorDemo, match="DatabaseResumingException"):
        demo.estado_llamada(FRANCISCO)


def test_sesion_caducada_pide_login_sin_secretos() -> None:
    demo, rds, _, _ = _demo()
    rds.add_client_error(
        "execute_statement", "ExpiredTokenException", "token arn:aws:x secreto"
    )

    with rds, pytest.raises(ErrorDemo) as error:
        demo.estado_llamada(FRANCISCO)

    assert "aws sso login" in str(error.value)
    assert "arn:" not in str(error.value)


def test_error_de_aws_no_filtra_el_mensaje_de_la_base() -> None:
    demo, rds, _, _ = _demo()
    rds.add_client_error(
        "execute_statement", "BadRequestException", "ERROR: +34600000000 duplicado"
    )

    with rds, pytest.raises(ErrorDemo) as error:
        demo.estado_llamada(FRANCISCO)

    assert "600000000" not in str(error.value)


def test_error_de_boto_sin_respuesta_se_traduce() -> None:
    demo, _, _, _ = _demo()

    class RdsCaido:
        def execute_statement(self, **_: object) -> None:
            raise EndpointConnectionError(endpoint_url="https://secreto.example")

    demo._rds = RdsCaido()

    with pytest.raises(ErrorDemo) as error:
        demo.estado_llamada(FRANCISCO)

    assert "secreto" not in str(error.value)


def test_respuesta_ilegible_de_la_base() -> None:
    demo, rds, _, _ = _demo()
    rds.add_response("execute_statement", {"formattedRecords": "{no json"})

    with rds, pytest.raises(ErrorDemo, match="ilegible"):
        demo.estado_llamada(FRANCISCO)


def test_respuesta_sin_registros_formateados_son_cero_filas() -> None:
    demo, rds, _, _ = _demo()
    rds.add_response("execute_statement", {"records": []})

    with rds:
        assert demo.estado_llamada(FRANCISCO) is None


# -- Estado ----------------------------------------------------------------


def _fila(**campos: Any) -> dict[str, Any]:
    base = {
        "id": CALL_ID,
        "outcome": None,
        "error_code": None,
        "requested_at": "2026-11-26 12:00:00",
        "sin_cerrar": False,
        "answered_at": None,
        "ended_at": None,
        "acknowledged_at": None,
    }
    return {**base, **campos}


@pytest.mark.parametrize(
    ("campos", "fase"),
    [
        ({}, "marcando"),
        ({"answered_at": "2026-11-26 12:00:05"}, "en_curso"),
        ({"outcome": "answered"}, "terminada"),
        ({"ended_at": "2026-11-26 12:01:00"}, "terminada"),
        ({"outcome": "no_answer"}, "sin_respuesta"),
        ({"outcome": "busy"}, "sin_respuesta"),
        ({"outcome": "failed", "error_code": "x"}, "fallida"),
        ({"error_code": "error_interno"}, "fallida"),
    ],
)
def test_fase_de_la_llamada(campos: dict[str, Any], fase: str) -> None:
    demo, rds, _, _ = _demo()
    _ok(rds, [_fila(**campos)])

    with rds:
        estado = demo.estado_llamada(FRANCISCO)

    assert estado is not None
    assert estado.fase == fase
    assert estado.call_id == CALL_ID


def test_estado_del_checkin_calcula_la_duracion() -> None:
    demo, rds, _, _ = _demo()
    _ok(
        rds,
        [
            _fila(
                outcome="answered",
                answered_at="2026-11-26 12:00:05.5",
                ended_at="2026-11-26 12:01:35",
                acknowledged_at="2026-11-26 12:01:00",
            )
        ],
    )

    with rds:
        estado = demo.estado_llamada(FRANCISCO)

    assert estado == EstadoLlamada(
        call_id=CALL_ID,
        fase="terminada",
        reconocida=True,
        duracion_s=89,
        codigo_error=None,
    )


@pytest.mark.parametrize(
    ("inicio", "fin"),
    [(None, "2026-11-26 12:00:00"), ("2026-11-26 12:00:00", None), ("x", "y")],
)
def test_duracion_desconocida_si_faltan_marcas_o_son_raras(
    inicio: object, fin: object
) -> None:
    assert acciones._segundos(inicio, fin) is None


def test_duracion_nunca_es_negativa() -> None:
    assert acciones._segundos("2026-11-26 12:00:10", "2026-11-26 12:00:00") == 0


def test_estado_del_aviso_busca_por_alert_id() -> None:
    demo, rds, _, _ = _demo()
    rds.add_response(
        "execute_statement",
        {"formattedRecords": json.dumps([_fila()])},
        expected_params={
            "resourceArn": ENTORNO["DB_CLUSTER_ARN"],
            "secretArn": ENTORNO["DB_SECRET_ARN"],
            "database": "base",
            "sql": acciones._SQL_LLAMADA_ALERTA,
            "formatRecordsAs": "JSON",
            "parameters": [
                {
                    "name": "alert_id",
                    "typeHint": "UUID",
                    "value": {"stringValue": ALERT_ID},
                }
            ],
        },
    )

    with rds:
        estado = demo.estado_llamada(FRANCISCO, alert_id=ALERT_ID)

    assert estado is not None
    assert estado.fase == "marcando"


def test_lo_guardado_en_la_llamada_se_lee_por_call_id() -> None:
    demo, rds, _, _ = _demo()
    observaciones = [{"indicator_code": "animo_hoy", "value_code": "bien"}]
    senales = [{"kind": "caida", "verbatim": "me he caído", "action_taken": "x"}]
    _ok(rds, observaciones)
    _ok(rds, senales)
    _ok(rds, [{"summary": "Está bien."}])
    _ok(rds, [])

    with rds:
        assert demo.observaciones(CALL_ID) == observaciones
        assert demo.senales_de_riesgo(CALL_ID) == senales
        assert demo.resumen(CALL_ID) == "Está bien."
        assert demo.resumen(CALL_ID) is None


def test_todo_el_sql_va_parametrizado() -> None:
    consultas = [
        acciones._SQL_ALERTA,
        acciones._SQL_PERFIL_ELEGIDA,
        *acciones._SQL_BORRAR_CHECKIN,
        acciones._SQL_LLAMADA_ALERTA,
        acciones._SQL_LLAMADA_CHECKIN,
        acciones._SQL_OBSERVACIONES,
        acciones._SQL_SENALES,
        acciones._SQL_RESUMEN,
    ]

    assert all(":" in sql for sql in consultas)
    assert not any("::" in sql for sql in consultas)
    assert not any(f.mayor_id in sql for f in PERSONAS for sql in consultas)


def test_crear_demo_usa_el_perfil_sso_y_no_reintenta_la_invocacion(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sesiones: list[dict[str, str]] = []
    real = boto3.Session

    def sesion(**kwargs: str) -> boto3.Session:
        sesiones.append(kwargs)
        return real(region_name=kwargs["region_name"])

    monkeypatch.setattr(acciones.boto3, "Session", sesion)

    demo = acciones.crear_demo(_config())

    assert sesiones == [{"profile_name": "perfil", "region_name": "eu-west-1"}]
    assert demo._lambda.meta.config.retries["total_max_attempts"] == 1
    assert demo._lambda.meta.config.read_timeout == 130


# -- Sesión de AWS caducada (G6) --------------------------------------------

MENSAJE_SESION = (
    "La sesión de AWS ha caducado: haz `aws sso login --profile vita-dev-callbot` "
    "y recarga la página."
)
FALLOS_DE_CREDENCIALES = [
    TokenRetrievalError(provider="sso", error_msg="secreto"),
    SSOTokenLoadError(error_msg="secreto"),
    UnauthorizedSSOTokenError(),
    NoCredentialsError(),
    OSError(errno.EROFS, "Read-only file system: /home/demo/.aws/sso/cache/x.json"),
    OSError(errno.EACCES, "Permission denied: /home/demo/.aws/sso/cache/x.json"),
    PartialCredentialsError(provider="sso", cred_var="secreto"),
    CredentialRetrievalError(provider="sso", error_msg="secreto"),
]


def test_un_oserror_cualquiera_no_se_presenta_como_sesion_caducada() -> None:
    demo, _, _, _ = _demo()

    class RdsSinDisco:
        def execute_statement(self, **_: object) -> None:
            raise OSError(errno.ENOSPC, "No space left on device: /secreto")

    demo._rds = RdsSinDisco()

    with pytest.raises(ErrorDemo) as error:
        demo.estado_llamada(FRANCISCO)

    assert str(error.value) == "Ha fallado una llamada a AWS (código OSError)."


def test_crear_demo_traduce_un_perfil_inexistente(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def sesion(**_: str) -> boto3.Session:
        raise ProfileNotFound(profile="perfil")

    monkeypatch.setattr(acciones.boto3, "Session", sesion)

    with pytest.raises(ErrorDemo) as error:
        acciones.crear_demo(_config())

    assert "No encuentro el perfil `perfil`" in str(error.value)
    assert "aws sso login --profile vita-dev-callbot" in str(error.value)


def test_crear_demo_traduce_un_fallo_de_botocore_al_crear_los_clientes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class SesionRota:
        def client(self, *_: object, **__: object) -> None:
            raise BotoCoreError()

    monkeypatch.setattr(acciones.boto3, "Session", lambda **_: SesionRota())

    with pytest.raises(ErrorDemo) as error:
        acciones.crear_demo(_config())

    assert "No he podido preparar la conexión con AWS" in str(error.value)


def test_crear_demo_con_credenciales_caducadas_da_el_mensaje_de_login(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class SesionSinToken:
        def client(self, *_: object, **__: object) -> None:
            raise TokenRetrievalError(provider="sso", error_msg="secreto")

    monkeypatch.setattr(acciones.boto3, "Session", lambda **_: SesionSinToken())

    with pytest.raises(ErrorDemo) as error:
        acciones.crear_demo(_config())

    assert str(error.value) == MENSAJE_SESION


# -- Decisión de «llamada lanzada» del hito 1 --------------------------------


def _estado(fase: str) -> EstadoLlamada:
    return EstadoLlamada(
        call_id="c", fase=fase, reconocida=False, duracion_s=None, codigo_error=None
    )


@pytest.mark.parametrize(
    ("es_aviso", "estado", "caducado", "esperado"),
    [
        (True, None, True, True),
        (True, None, False, False),
        (True, _estado("marcando"), True, True),
        (True, _estado("en_curso"), False, False),
        (True, _estado("sin_cerrar"), False, True),
        (True, _estado("terminada"), True, False),
        (True, _estado("fallida"), True, False),
        (False, None, True, False),
        (False, _estado("sin_cerrar"), True, False),
    ],
)
def test_llamada_lanzada_solo_en_el_hito_1_sin_resultado(
    es_aviso: bool, estado: EstadoLlamada | None, caducado: bool, esperado: bool
) -> None:
    assert (
        acciones.llamada_lanzada(es_aviso=es_aviso, estado=estado, caducado=caducado)
        is esperado
    )


@pytest.mark.parametrize("fallo", FALLOS_DE_CREDENCIALES)
def test_credenciales_caducadas_en_la_base_dan_el_mensaje_de_login(
    fallo: Exception,
) -> None:
    demo, _, _, _ = _demo()

    class RdsSinCredenciales:
        def execute_statement(self, **_: object) -> None:
            raise fallo

    demo._rds = RdsSinCredenciales()

    with pytest.raises(ErrorDemo) as error:
        demo.estado_llamada(FRANCISCO)

    assert str(error.value) == MENSAJE_SESION


@pytest.mark.parametrize("fallo", FALLOS_DE_CREDENCIALES)
def test_credenciales_caducadas_en_el_lanzador_dan_el_mensaje_de_login(
    fallo: Exception,
) -> None:
    demo, rds, _, _ = _demo()
    _encolar_preparacion(rds)

    class LambdaSinCredenciales:
        def invoke(self, **_: object) -> None:
            raise fallo

    demo._lambda = LambdaSinCredenciales()

    with rds, pytest.raises(ErrorDemo) as error:
        demo.llamar_compania(FRANCISCO)

    assert str(error.value) == MENSAJE_SESION


def test_token_caducado_de_aws_da_el_mensaje_de_login() -> None:
    demo, rds, _, _ = _demo()
    rds.add_client_error("execute_statement", "ExpiredTokenException")

    with rds, pytest.raises(ErrorDemo) as error:
        demo.estado_llamada(FRANCISCO)

    assert str(error.value) == MENSAJE_SESION


# -- Llamadas sin cerrar (G7) ------------------------------------------------


def test_la_consulta_de_llamada_calcula_en_sql_si_esta_sin_cerrar() -> None:
    for sql in (acciones._SQL_LLAMADA_ALERTA, acciones._SQL_LLAMADA_CHECKIN):
        assert "ended_at IS NULL" in sql
        # Una conversación en curso cuenta desde que se descolgó, no desde que
        # se pidió: si no, una larga saldría «sin cerrar» y se podría volver a
        # llamar a la misma persona mientras habla.
        assert "COALESCE(answered_at, requested_at) < now()" in sql
        assert f"interval '{acciones.MINUTOS_SIN_CERRAR} minutes'" in sql
        assert "AS sin_cerrar" in sql
    assert acciones.MINUTOS_SIN_CERRAR == 10


@pytest.mark.parametrize(
    "campos",
    [{}, {"answered_at": "2026-11-26 12:00:05"}],
)
def test_una_llamada_vieja_sin_cierre_sale_como_sin_cerrar(
    campos: dict[str, Any],
) -> None:
    demo, rds, _, _ = _demo()
    _ok(rds, [_fila(sin_cerrar=True, **campos)])

    with rds:
        estado = demo.estado_llamada(FRANCISCO)

    assert estado is not None
    assert estado.fase == "sin_cerrar"


def test_una_llamada_con_resultado_no_es_sin_cerrar_aunque_sea_vieja() -> None:
    assert acciones._fase(_fila(outcome="no_answer", sin_cerrar=True)) == (
        "sin_respuesta"
    )
    assert acciones._fase(_fila(outcome="failed", sin_cerrar=True)) == "fallida"
    assert acciones._fase(_fila(outcome="answered", sin_cerrar=True)) == "terminada"


def test_compania_no_se_bloquea_por_una_llamada_vieja_sin_cerrar() -> None:
    demo, rds, lambda_, _ = _demo()
    _ok(rds, [_fila(sin_cerrar=True)])
    for _ in range(1 + 1 + 4 + 1):
        _ok(rds)
    _lambda_responde(lambda_, {"estado": "ok", "llamadas": 1})

    with rds, lambda_:
        assert demo.llamar_compania(FRANCISCO).lanzada


# -- Franja configurable (hotfix 1.0.1, decisión 60) -------------------------


@pytest.mark.parametrize(
    ("valor", "esperado"),
    [
        (None, time(23, 59)),
        ("", time(23, 59)),
        ("22:30", time(22, 30)),
        (" 18:00 ", time(18, 0)),
        ("20:45", time(20, 45)),
        ("00:01", time(0, 1)),
        ("23:59", time(23, 59)),
        ("24:00", time(23, 59)),
        ("9:30", time(23, 59)),
        ("tarde", time(23, 59)),
        ("22:30:00", time(23, 59)),
    ],
)
def test_cargar_config_lee_franja_hora_fin_con_respaldo(
    valor: str | None, esperado: time
) -> None:
    entorno = dict(ENTORNO)
    if valor is not None:
        entorno["FRANJA_HORA_FIN"] = valor

    assert cargar_config(entorno).hora_maxima == esperado


@pytest.mark.parametrize(
    ("valor", "esperado"),
    [
        (None, time(0, 0)),
        ("", time(0, 0)),
        ("09:00", time(9, 0)),
        (" 00:00 ", time(0, 0)),
        ("23:58", time(23, 58)),
        ("24:00", time(0, 0)),
        ("9:30", time(0, 0)),
        ("pronto", time(0, 0)),
    ],
)
def test_cargar_config_lee_franja_hora_inicio_con_respaldo(
    valor: str | None, esperado: time
) -> None:
    entorno = dict(ENTORNO)
    if valor is not None:
        entorno["FRANJA_HORA_INICIO"] = valor

    assert cargar_config(entorno).hora_minima == esperado


def test_inicio_no_menor_que_fin_deja_las_24_horas(
    caplog: pytest.LogCaptureFixture,
) -> None:
    entorno = {
        **ENTORNO,
        "FRANJA_HORA_INICIO": "21:00",
        "FRANJA_HORA_FIN": "09:00",
    }

    with caplog.at_level(logging.WARNING):
        config = cargar_config(entorno)

    assert (config.hora_minima, config.hora_maxima) == (time(0, 0), time(23, 59))
    assert "franja_horas_incoherentes" in caplog.text


def test_la_franja_de_produccion_se_lee_entera() -> None:
    entorno = {
        **ENTORNO,
        "FRANJA_HORA_INICIO": "09:00",
        "FRANJA_HORA_FIN": "20:45",
    }

    config = cargar_config(entorno)

    assert (config.hora_minima, config.hora_maxima) == (time(9, 0), time(20, 45))


def test_franja_hora_fin_invalida_se_avisa_sin_el_valor(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.WARNING):
        cargar_config({**ENTORNO, "FRANJA_HORA_FIN": "secreto-raro"})

    assert "franja_hora_fin_invalida" in caplog.text
    assert "secreto-raro" not in caplog.text


def test_franja_hora_inicio_invalida_se_avisa_sin_el_valor(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.WARNING):
        cargar_config({**ENTORNO, "FRANJA_HORA_INICIO": "secreto-raro"})

    assert "franja_hora_inicio_invalida" in caplog.text
    assert "secreto-raro" not in caplog.text


@pytest.mark.parametrize("hora", ["00:16", "03:00", "12:34", "23:44"])
def test_compania_en_el_mvp_acepta_cualquier_hora(hora: str) -> None:
    demo, rds, lambda_, _ = _demo(hora=hora)
    _encolar_preparacion(rds)
    _lambda_responde(lambda_, {"estado": "ok", "llamadas": 1})

    with rds, lambda_:
        resultado = demo.llamar_compania(FRANCISCO)

    assert resultado.lanzada
    assert not resultado.fuera_de_franja


def test_compania_con_franja_ampliada_acepta_las_22_30() -> None:
    demo, rds, lambda_, _ = _demo(hora="22:30", franja="22:30")
    _encolar_preparacion(rds)
    _lambda_responde(lambda_, {"estado": "ok", "llamadas": 1})

    with rds, lambda_:
        resultado = demo.llamar_compania(FRANCISCO)

    assert resultado.lanzada


def test_compania_con_franja_rechaza_pasada_la_hora_maxima_y_la_nombra() -> None:
    demo, rds, lambda_, _ = _demo(hora="22:31", franja="22:30")

    with rds, lambda_:
        resultado = demo.llamar_compania(FRANCISCO)

    assert resultado.fuera_de_franja
    assert "22:30" in resultado.mensaje
    assert "23:59" not in resultado.mensaje


def test_compania_con_la_franja_de_produccion_el_mensaje_dice_09_00_a_20_45() -> None:
    demo, rds, lambda_, _ = _demo(hora="20:46", inicio="09:00", franja="20:45")

    with rds, lambda_:
        resultado = demo.llamar_compania(FRANCISCO)

    assert "09:00 a 20:45" in resultado.mensaje


def test_la_hora_minima_de_la_franja_es_el_suelo_de_la_hora_elegida() -> None:
    sql = acciones._sql_perfil_elegida(time(9, 0))

    assert "TIME '09:00'" in sql
    assert "TIME '00:00'" in acciones._SQL_PERFIL_ELEGIDA


# -- Medianoche: la hora elegida (ahora - 1 min) caería en el día anterior -----


@pytest.mark.parametrize("hora", ["23:45", "23:59", "00:00", "00:10", "00:15"])
def test_compania_cerca_de_la_medianoche_no_lanza_y_no_toca_nada(hora: str) -> None:
    demo, rds, lambda_, _ = _demo(hora=hora)

    with rds, lambda_:
        resultado = demo.llamar_compania(FRANCISCO)

    assert not resultado.lanzada
    assert resultado.fuera_de_franja
    assert "00:15" in resultado.mensaje


@pytest.mark.parametrize("hora", ["23:44", "00:16"])
def test_compania_justo_fuera_del_margen_de_medianoche_lanza(hora: str) -> None:
    demo, rds, lambda_, _ = _demo(hora=hora)
    _encolar_preparacion(rds)
    _lambda_responde(lambda_, {"estado": "ok", "llamadas": 1})

    with rds, lambda_:
        resultado = demo.llamar_compania(FRANCISCO)

    assert resultado.lanzada
