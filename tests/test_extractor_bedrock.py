import logging
from typing import Any

import boto3
import pytest
from botocore.stub import Stubber

from adapters.extractor_bedrock import (
    MODELO_POR_DEFECTO,
    VAR_MODELO,
    ExtractorBedrock,
    cargar_prompt,
)
from core.errores import ErrorConfiguracion, ErrorExtractor
from core.extraccion import Indicador
from core.puertos_extraccion import ExtractorLLM
from core.transcripcion import Rol, Transcripcion, TurnoTranscripcion

MODELO = "eu.anthropic.claude-test-v1:0"
CATALOGO = (
    Indicador("sueno", "Cómo ha dormido", "enum", ("bien", "regular", "mal")),
    Indicador("animo_motivo", "Qué le pasa", "text", ()),
)
TRANSCRIPCION = Transcripcion(
    (
        TurnoTranscripcion(Rol.IA, "¿Cómo ha dormido?"),
        TurnoTranscripcion(Rol.MAYOR, "He dormido regular."),
    )
)
SALIDA = {
    "observaciones": [
        {"indicator_code": "sueno", "valor": "regular", "verbatim": "dormido regular"}
    ],
    "resumen": "Durmió regular.",
}


def _cliente() -> Any:
    return boto3.client(
        "bedrock-runtime",
        region_name="eu-west-1",
        aws_access_key_id="test",
        aws_secret_access_key="test",
    )


def _respuesta(contenido: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "output": {"message": {"role": "assistant", "content": contenido}},
        "stopReason": "tool_use",
        "usage": {"inputTokens": 10, "outputTokens": 5, "totalTokens": 15},
        "metrics": {"latencyMs": 100},
    }


def _tool_use(entrada: dict[str, Any], nombre: str = "registrar_extraccion") -> Any:
    return {"toolUse": {"toolUseId": "t1", "name": nombre, "input": entrada}}


def test_cumple_el_puerto() -> None:
    assert isinstance(ExtractorBedrock(_cliente(), MODELO), ExtractorLLM)


def test_pide_salida_estructurada_con_tool_use_y_devuelve_la_entrada() -> None:
    cliente = _cliente()
    peticion: dict[str, Any] = {}

    def comprobar(**kwargs: Any) -> None:
        peticion.update(kwargs)

    with Stubber(cliente) as stubber:
        stubber.add_response("converse", _respuesta([_tool_use(SALIDA)]))
        cliente.meta.events.register(
            "provide-client-params.bedrock-runtime.Converse",
            lambda params, **_: comprobar(**params),
        )

        salida = ExtractorBedrock(cliente, MODELO).extraer(TRANSCRIPCION, CATALOGO)
        stubber.assert_no_pending_responses()

    assert salida == SALIDA
    assert peticion["modelId"] == MODELO
    assert peticion["toolConfig"]["toolChoice"] == {
        "tool": {"name": "registrar_extraccion"}
    }
    esquema = peticion["toolConfig"]["tools"][0]["toolSpec"]["inputSchema"]["json"]
    item = esquema["properties"]["observaciones"]["items"]
    assert item["properties"]["indicator_code"]["enum"] == ["sueno", "animo_motivo"]
    sistema = peticion["system"][0]["text"]
    assert "SOLO lo que dijo la persona mayor" in sistema
    usuario = peticion["messages"][0]["content"][0]["text"]
    assert "MAYOR: He dormido regular." in usuario
    assert "sueno" in usuario
    assert "regular, bien" not in usuario  # los valores van en el orden del catálogo
    assert "bien | regular | mal" in usuario
    assert peticion["inferenceConfig"]["temperature"] == 0


def test_error_de_bedrock_se_traduce_sin_filtrar_el_mensaje(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING)
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        stubber.add_client_error(
            "converse",
            service_error_code="ThrottlingException",
            service_message="detalle interno con datos",
        )

        with pytest.raises(ErrorExtractor) as info:
            ExtractorBedrock(cliente, MODELO).extraer(TRANSCRIPCION, CATALOGO)

    assert "detalle interno" not in str(info.value)
    assert "detalle interno" not in caplog.text
    assert [r.codigo for r in caplog.records] == ["ThrottlingException"]


@pytest.mark.parametrize(
    "contenido",
    [
        [{"text": "no uso la herramienta"}],
        [_tool_use(SALIDA, nombre="otra")],
        [_tool_use("no es un objeto")],
        [],
    ],
)
def test_sin_tool_use_valido_lanza_error(contenido: list[dict[str, Any]]) -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        stubber.add_response("converse", _respuesta(contenido))

        with pytest.raises(ErrorExtractor):
            ExtractorBedrock(cliente, MODELO).extraer(TRANSCRIPCION, CATALOGO)


def test_modelo_por_defecto_y_por_entorno() -> None:
    por_defecto = ExtractorBedrock.desde_entorno({})
    elegido = ExtractorBedrock.desde_entorno({VAR_MODELO: MODELO})

    assert por_defecto.modelo == MODELO_POR_DEFECTO
    assert MODELO_POR_DEFECTO.startswith("eu.")
    assert elegido.modelo == MODELO


def test_modelo_en_blanco_vuelve_al_defecto() -> None:
    assert ExtractorBedrock.desde_entorno({VAR_MODELO: "  "}).modelo == (
        MODELO_POR_DEFECTO
    )


def test_modelo_vacio_en_el_constructor_es_error_de_configuracion() -> None:
    with pytest.raises(ErrorConfiguracion):
        ExtractorBedrock(_cliente(), "")


def test_el_prompt_se_carga_del_fichero_versionado() -> None:
    assert "registrar_extraccion" in cargar_prompt("extraccion-v1")


@pytest.mark.parametrize("version", ["no-existe", "../README", "a/b"])
def test_prompt_inexistente_o_con_ruta_es_error_de_configuracion(version: str) -> None:
    with pytest.raises(ErrorConfiguracion):
        cargar_prompt(version)
