import json
from typing import Any

import boto3
import pytest
from botocore.stub import Stubber

import adapters.aurora_extraccion as modulo
from adapters.aurora import param_texto, param_texto_o_nulo, param_uuid
from adapters.aurora_extraccion import AuroraExtraccion
from core.errores import DatosInvalidos, ErrorBaseDatos
from core.extraccion import Indicador, ObservacionExtraida, ResultadoExtraccion
from core.puertos_extraccion import LlamadaExtraccion, RepositorioExtraccion
from core.riesgo import SenalRiesgo, TipoRiesgo

CLUSTER = "arn:aws:rds:eu-west-1:000000000000:cluster:vita-dev-callbot-db"
SECRETO = "arn:aws:secretsmanager:eu-west-1:000000000000:secret:vita-dev-callbot-x"
BASE = "vitaplus"
CALL_ID = "44444444-4444-4444-4444-444444444444"
CONTACTO = "5f0a9c2e-7777-4888-9999-aaaabbbbcccc"
LLAMADA = LlamadaExtraccion(CALL_ID, CONTACTO)
PARAMS = [param_uuid("call_id", CALL_ID), param_texto("contacto_id", CONTACTO)]
CLAVE = f"Analysis/Voice/2026/11/29/{CONTACTO}_analysis_2026-11-29T10:00:00Z.json"


def _cliente() -> Any:
    return boto3.client(
        "rds-data",
        region_name="eu-west-1",
        aws_access_key_id="test",
        aws_secret_access_key="test",
    )


def _esperado(sql: str, parametros: list[Any], lectura: bool) -> Any:
    esperado: dict[str, Any] = {
        "resourceArn": CLUSTER,
        "secretArn": SECRETO,
        "database": BASE,
        "sql": sql,
        "parameters": parametros,
    }
    if lectura:
        esperado["formatRecordsAs"] = "JSON"
    return esperado


def _lectura(stubber: Stubber, sql: str, params: list[Any], filas: Any) -> None:
    stubber.add_response(
        "execute_statement",
        {"formattedRecords": json.dumps(filas)},
        _esperado(sql, params, True),
    )


def _escritura(stubber: Stubber, sql: str, params: list[Any], filas: int) -> None:
    stubber.add_response(
        "execute_statement",
        {"numberOfRecordsUpdated": filas},
        _esperado(sql, params, False),
    )


def _resultado(**cambios: Any) -> ResultadoExtraccion:
    base: dict[str, Any] = {
        "observaciones": (
            ObservacionExtraida("sueno", "regular", None, "dormido regular"),
            ObservacionExtraida(
                "animo_motivo", None, "Se siente sola", "no viene nadie"
            ),
        ),
        "resumen": "Durmió regular.",
        "explicacion": "Se despertó mucho.",
        "temas_seguimiento": ("sueño",),
    }
    return ResultadoExtraccion(**{**base, **cambios})


def _params_obs(
    codigo: str, code: str | None, texto: str | None, verbatim: str
) -> list[Any]:
    return [
        *PARAMS,
        param_texto("indicator_code", codigo),
        param_texto_o_nulo("value_code", code),
        param_texto_o_nulo("value_text", texto),
        param_texto("verbatim", verbatim),
        param_texto("question_version", "nova-v1"),
    ]


def _params_ficha(explicacion: dict[str, Any] | None = ...) -> list[Any]:  # type: ignore[assignment]
    texto = {"texto": "Se despertó mucho."} if explicacion is ... else explicacion
    return [
        *PARAMS,
        param_texto("summary", "Durmió regular."),
        {
            "name": "explanation",
            "typeHint": "JSON",
            "value": {"stringValue": json.dumps(texto, ensure_ascii=False)},
        }
        if texto
        else {"name": "explanation", "value": {"isNull": True}},
        {
            "name": "temas",
            "typeHint": "JSON",
            "value": {"stringValue": json.dumps(["sueño"], ensure_ascii=False)},
        },
    ]


def _adaptador(cliente: Any) -> AuroraExtraccion:
    return AuroraExtraccion(cliente, CLUSTER, SECRETO, BASE)


def test_cumple_el_puerto() -> None:
    assert isinstance(_adaptador(_cliente()), RepositorioExtraccion)


def test_el_sql_no_exige_llamada_abierta_y_si_contacto_y_proposito() -> None:
    sentencias = (
        modulo.SQL_TRANSCRIPCION,
        modulo.SQL_RIESGO,
        modulo.SQL_FICHA,
        modulo.SQL_OBSERVACION,
    )
    for sql in sentencias:
        assert "ended_at" not in sql
        assert "connect_contact_id = :contacto_id" in sql
        assert "purpose = 'checkin'" in sql
        assert "callbot." in sql


def test_busca_la_llamada_por_contacto() -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        _lectura(
            stubber,
            modulo.SQL_LLAMADA,
            [param_texto("contacto_id", CONTACTO)],
            [{"call_id": CALL_ID}],
        )

        llamada = _adaptador(cliente).llamada_por_contacto(CONTACTO)

    assert llamada == LLAMADA


def test_llamada_inexistente_devuelve_none() -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        _lectura(
            stubber, modulo.SQL_LLAMADA, [param_texto("contacto_id", CONTACTO)], []
        )

        assert _adaptador(cliente).llamada_por_contacto(CONTACTO) is None


def test_contacto_que_no_es_uuid_no_toca_la_base() -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        assert _adaptador(cliente).llamada_por_contacto("x'; DROP") is None
        stubber.assert_no_pending_responses()


def test_dos_llamadas_del_mismo_contacto_son_datos_invalidos() -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        _lectura(
            stubber,
            modulo.SQL_LLAMADA,
            [param_texto("contacto_id", CONTACTO)],
            [{"call_id": CALL_ID}, {"call_id": CALL_ID}],
        )

        with pytest.raises(DatosInvalidos):
            _adaptador(cliente).llamada_por_contacto(CONTACTO)


def test_fila_de_llamada_con_id_raro_es_datos_invalidos() -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        _lectura(
            stubber,
            modulo.SQL_LLAMADA,
            [param_texto("contacto_id", CONTACTO)],
            [{"call_id": "no-uuid"}],
        )

        with pytest.raises(DatosInvalidos):
            _adaptador(cliente).llamada_por_contacto(CONTACTO)


def test_lee_el_catalogo() -> None:
    cliente = _cliente()
    filas = [
        {
            "code": "sueno",
            "description": "Cómo ha dormido",
            "value_type": "enum",
            "allowed_values": '["bien","regular","mal"]',
        },
        {"code": "animo_motivo", "description": "Qué le pasa", "value_type": "text"},
    ]
    with Stubber(cliente) as stubber:
        _lectura(stubber, modulo.SQL_CATALOGO, [], filas)

        catalogo = _adaptador(cliente).catalogo()

    assert catalogo == (
        Indicador("sueno", "Cómo ha dormido", "enum", ("bien", "regular", "mal")),
        Indicador("animo_motivo", "Qué le pasa", "text", ()),
    )


@pytest.mark.parametrize("valores", ["no json", '{"a": 1}', "[1, 2]"])
def test_valores_permitidos_mal_formados_son_datos_invalidos(valores: str) -> None:
    cliente = _cliente()
    fila = {
        "code": "x",
        "description": "d",
        "value_type": "enum",
        "allowed_values": valores,
    }
    with Stubber(cliente) as stubber:
        _lectura(stubber, modulo.SQL_CATALOGO, [], [fila])

        with pytest.raises(DatosInvalidos):
            _adaptador(cliente).catalogo()


def test_guarda_la_clave_de_la_transcripcion() -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        _escritura(
            stubber,
            modulo.SQL_TRANSCRIPCION,
            [*PARAMS, param_texto("clave", CLAVE)],
            1,
        )

        _adaptador(cliente).guardar_transcripcion(LLAMADA, CLAVE)

        stubber.assert_no_pending_responses()


def test_clave_sin_llamada_es_error_de_base_de_datos() -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        _escritura(
            stubber, modulo.SQL_TRANSCRIPCION, [*PARAMS, param_texto("clave", CLAVE)], 0
        )

        with pytest.raises(ErrorBaseDatos):
            _adaptador(cliente).guardar_transcripcion(LLAMADA, CLAVE)


def test_ids_no_validos_no_llegan_a_la_base() -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        with pytest.raises(DatosInvalidos):
            _adaptador(cliente).guardar_transcripcion(
                LlamadaExtraccion("x", CONTACTO), CLAVE
            )
        stubber.assert_no_pending_responses()


def test_guarda_riesgo_una_vez_por_tipo_y_la_autolesion_sin_frase() -> None:
    cliente = _cliente()
    senales = (
        SenalRiesgo(TipoRiesgo.SELF_HARM, "quiero morirme"),
        SenalRiesgo(TipoRiesgo.CHEST_PAIN, "me duele el pecho"),
    )
    with Stubber(cliente) as stubber:
        for tipo, frase in (("self_harm", ""), ("chest_pain", "me duele el pecho")):
            _escritura(
                stubber,
                modulo.SQL_RIESGO,
                [
                    *PARAMS,
                    param_texto("kind", tipo),
                    param_texto("verbatim", frase),
                    param_texto("action_taken", "transcript_review"),
                ],
                0 if tipo == "self_harm" else 1,  # repetir (0 filas) no es error
            )

        _adaptador(cliente).guardar_riesgo(LLAMADA, senales)

        stubber.assert_no_pending_responses()


def test_guarda_observaciones_con_version_nova_y_la_ficha_la_ultima() -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        _escritura(
            stubber,
            modulo.SQL_OBSERVACION,
            _params_obs("sueno", "regular", None, "dormido regular"),
            1,
        )
        _escritura(
            stubber,
            modulo.SQL_OBSERVACION,
            _params_obs("animo_motivo", None, "Se siente sola", "no viene nadie"),
            0,  # ya estaba: repetir es seguro
        )
        _escritura(stubber, modulo.SQL_FICHA, _params_ficha(), 1)

        _adaptador(cliente).guardar_extraccion(LLAMADA, _resultado(), sin_frases=False)

        stubber.assert_no_pending_responses()


def test_con_autolesion_las_observaciones_van_sin_frase() -> None:
    cliente = _cliente()
    resultado = _resultado(observaciones=(_resultado().observaciones[0],))
    with Stubber(cliente) as stubber:
        _escritura(
            stubber,
            modulo.SQL_OBSERVACION,
            _params_obs("sueno", "regular", None, ""),
            1,
        )
        _escritura(stubber, modulo.SQL_FICHA, _params_ficha(), 1)

        _adaptador(cliente).guardar_extraccion(LLAMADA, resultado, sin_frases=True)

        stubber.assert_no_pending_responses()


def test_sin_explicacion_se_guarda_nula() -> None:
    cliente = _cliente()
    resultado = _resultado(observaciones=(), explicacion="")
    with Stubber(cliente) as stubber:
        _escritura(stubber, modulo.SQL_FICHA, _params_ficha(None), 1)

        _adaptador(cliente).guardar_extraccion(LLAMADA, resultado, sin_frases=False)

        stubber.assert_no_pending_responses()


def test_ficha_sin_llamada_es_error() -> None:
    cliente = _cliente()
    resultado = _resultado(observaciones=())
    with Stubber(cliente) as stubber:
        _escritura(stubber, modulo.SQL_FICHA, _params_ficha(), 0)

        with pytest.raises(ErrorBaseDatos):
            _adaptador(cliente).guardar_extraccion(LLAMADA, resultado, sin_frases=False)


def test_filas_inesperadas_en_una_observacion_son_error_y_no_escriben_la_ficha() -> (
    None
):
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        _escritura(
            stubber,
            modulo.SQL_OBSERVACION,
            _params_obs("sueno", "regular", None, "dormido regular"),
            2,
        )

        with pytest.raises(ErrorBaseDatos):
            _adaptador(cliente).guardar_extraccion(
                LLAMADA, _resultado(), sin_frases=False
            )

        stubber.assert_no_pending_responses()


@pytest.mark.parametrize("ya", [True, False])
def test_ya_extraida_lee_la_marca_de_la_ficha(ya: bool) -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        _lectura(
            stubber,
            modulo.SQL_YA_EXTRAIDA,
            [param_uuid("call_id", CALL_ID)],
            [{"ya": ya}],
        )

        assert _adaptador(cliente).ya_extraida(LLAMADA) is ya


@pytest.mark.parametrize("filas", [[], [{"ya": True}, {"ya": True}], [{"ya": "si"}]])
def test_ya_extraida_con_respuesta_rara_es_datos_invalidos(filas: list[Any]) -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        _lectura(
            stubber, modulo.SQL_YA_EXTRAIDA, [param_uuid("call_id", CALL_ID)], filas
        )

        with pytest.raises(DatosInvalidos):
            _adaptador(cliente).ya_extraida(LLAMADA)
