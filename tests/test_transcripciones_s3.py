import io
import json
from datetime import date
from pathlib import Path
from typing import Any

import boto3
import pytest
from botocore.exceptions import EndpointConnectionError
from botocore.response import StreamingBody
from botocore.stub import Stubber

from adapters.transcripciones_s3 import MAXIMO_BYTES, TranscripcionesS3
from core.errores import ErrorAlmacenamiento, ErrorConfiguracion, TranscripcionInvalida
from core.puertos_extraccion import LectorTranscripcion
from core.transcripcion import Rol

BUCKET = "vita-dev-callbot-connect"
ID = "9b1f6c1e-0a54-4d52-8f3a-2f6e7c1d4a10"
CLAVE = f"Analysis/Voice/2026/11/29/{ID}_analysis_2026-11-29T10:00:00Z.json"
FIXTURE = Path(__file__).parent / "fixtures" / "transcripcion_normal.json"


def _cliente() -> Any:
    return boto3.client(
        "s3",
        region_name="eu-central-1",
        aws_access_key_id="test",
        aws_secret_access_key="test",
    )


def _cuerpo(datos: bytes) -> StreamingBody:
    return StreamingBody(io.BytesIO(datos), len(datos))


def test_cumple_el_puerto() -> None:
    assert isinstance(TranscripcionesS3(_cliente(), BUCKET), LectorTranscripcion)


def test_lee_y_parsea_el_objeto() -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        stubber.add_response(
            "get_object",
            {"Body": _cuerpo(FIXTURE.read_bytes())},
            {"Bucket": BUCKET, "Key": CLAVE},
        )

        transcripcion = TranscripcionesS3(cliente, BUCKET).leer(CLAVE)

    assert transcripcion.turnos[1].rol is Rol.MAYOR
    assert transcripcion.completada


def test_documento_mal_formado_lanza_transcripcion_invalida() -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        stubber.add_response("get_object", {"Body": _cuerpo(b"no json")})

        with pytest.raises(TranscripcionInvalida):
            TranscripcionesS3(cliente, BUCKET).leer(CLAVE)


def test_fallo_de_s3_es_error_de_almacenamiento_sin_filtrar_la_clave(
    caplog: pytest.LogCaptureFixture,
) -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        stubber.add_client_error("get_object", service_error_code="NoSuchKey")

        with pytest.raises(ErrorAlmacenamiento) as info:
            TranscripcionesS3(cliente, BUCKET).leer(CLAVE)

    assert ID not in str(info.value)
    assert ID not in caplog.text


def test_localiza_el_objeto_mas_reciente_del_dia() -> None:
    cliente = _cliente()
    prefijo = f"Analysis/Voice/2026/11/29/{ID}_analysis_"
    antigua = f"{prefijo}2026-11-29T10:00:00Z.json"
    nueva = f"{prefijo}2026-11-29T10:30:00Z.json"
    with Stubber(cliente) as stubber:
        stubber.add_response("list_objects_v2", {"KeyCount": 0})  # IVR vacío
        stubber.add_response(
            "list_objects_v2",
            {"Contents": [{"Key": nueva}, {"Key": antigua}]},
            {"Bucket": BUCKET, "Prefix": prefijo},
        )

        clave = TranscripcionesS3(cliente, BUCKET).localizar(ID, date(2026, 11, 29))

    assert clave == nueva


def test_si_no_esta_ese_dia_prueba_el_anterior() -> None:
    cliente = _cliente()
    ayer = f"Analysis/Voice/2026/11/28/{ID}_analysis_2026-11-28T23:59:00Z.json"
    with Stubber(cliente) as stubber:
        for _ in range(3):  # IVR y normal de hoy, IVR de ayer
            stubber.add_response("list_objects_v2", {"KeyCount": 0})
        stubber.add_response("list_objects_v2", {"Contents": [{"Key": ayer}]})

        clave = TranscripcionesS3(cliente, BUCKET).localizar(ID, date(2026, 11, 29))

    assert clave == ayer


def test_si_no_hay_objeto_el_error_es_reintentable() -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        for _ in range(4):
            stubber.add_response("list_objects_v2", {"KeyCount": 0})

        with pytest.raises(ErrorAlmacenamiento):
            TranscripcionesS3(cliente, BUCKET).localizar(ID, date(2026, 11, 29))


def test_localiza_en_la_ruta_ivr_antes_que_en_la_normal() -> None:
    cliente = _cliente()
    prefijo = f"Analysis/Voice/ivr/2026/11/29/{ID}_analysis_"
    ivr = f"{prefijo}2026-11-29T10:00:00Z.json"
    with Stubber(cliente) as stubber:
        stubber.add_response(
            "list_objects_v2",
            {"Contents": [{"Key": ivr}]},
            {"Bucket": BUCKET, "Prefix": prefijo},
        )

        clave = TranscripcionesS3(cliente, BUCKET).localizar(ID, date(2026, 11, 29))

        stubber.assert_no_pending_responses()
    assert clave == ivr


def test_si_ivr_esta_vacio_cae_a_la_ruta_normal() -> None:
    cliente = _cliente()
    ivr = f"Analysis/Voice/ivr/2026/11/29/{ID}_analysis_"
    normal = f"Analysis/Voice/2026/11/29/{ID}_analysis_"
    clave_normal = f"{normal}2026-11-29T10:00:00Z.json"
    with Stubber(cliente) as stubber:
        stubber.add_response(
            "list_objects_v2", {"KeyCount": 0}, {"Bucket": BUCKET, "Prefix": ivr}
        )
        stubber.add_response(
            "list_objects_v2",
            {"Contents": [{"Key": clave_normal}]},
            {"Bucket": BUCKET, "Prefix": normal},
        )

        clave = TranscripcionesS3(cliente, BUCKET).localizar(ID, date(2026, 11, 29))

    assert clave == clave_normal


def test_el_dia_anterior_tambien_prueba_primero_ivr() -> None:
    cliente = _cliente()
    ivr_ayer = f"Analysis/Voice/ivr/2026/11/28/{ID}_analysis_"
    clave_ayer = f"{ivr_ayer}2026-11-28T23:59:00Z.json"
    with Stubber(cliente) as stubber:
        stubber.add_response("list_objects_v2", {"KeyCount": 0})
        stubber.add_response("list_objects_v2", {"KeyCount": 0})
        stubber.add_response(
            "list_objects_v2",
            {"Contents": [{"Key": clave_ayer}]},
            {"Bucket": BUCKET, "Prefix": ivr_ayer},
        )

        clave = TranscripcionesS3(cliente, BUCKET).localizar(ID, date(2026, 11, 29))

    assert clave == clave_ayer


def test_censurada_no_busca_en_ivr() -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        for prefijo in (
            f"Analysis/Voice/Redacted/2026/11/29/{ID}_analysis_redacted_",
            f"Analysis/Voice/Redacted/2026/11/28/{ID}_analysis_redacted_",
        ):
            stubber.add_response(
                "list_objects_v2",
                {"KeyCount": 0},
                {"Bucket": BUCKET, "Prefix": prefijo},
            )

        with pytest.raises(ErrorAlmacenamiento):
            TranscripcionesS3(cliente, BUCKET, censurada=True).localizar(
                ID, date(2026, 11, 29)
            )


def test_localizar_censurada_usa_el_prefijo_redacted() -> None:
    cliente = _cliente()
    prefijo = f"Analysis/Voice/Redacted/2026/11/29/{ID}_analysis_redacted_"
    clave = f"{prefijo}2026-11-29T10:00:00Z.json"
    with Stubber(cliente) as stubber:
        stubber.add_response(
            "list_objects_v2",
            {"Contents": [{"Key": clave}]},
            {"Bucket": BUCKET, "Prefix": prefijo},
        )

        encontrada = TranscripcionesS3(cliente, BUCKET, censurada=True).localizar(
            ID, date(2026, 11, 29)
        )

    assert encontrada == clave


def test_fallo_al_listar_es_error_de_almacenamiento() -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        stubber.add_client_error("list_objects_v2", service_error_code="AccessDenied")

        with pytest.raises(ErrorAlmacenamiento):
            TranscripcionesS3(cliente, BUCKET).localizar(ID, date(2026, 11, 29))


def test_sin_bucket_es_error_de_configuracion() -> None:
    with pytest.raises(ErrorConfiguracion):
        TranscripcionesS3(_cliente(), "")


def test_desde_entorno_exige_el_bucket_y_lee_la_opcion_censurada() -> None:
    with pytest.raises(ErrorConfiguracion):
        TranscripcionesS3.desde_entorno({})

    lector = TranscripcionesS3.desde_entorno(
        {"TRANSCRIPCIONES_BUCKET": BUCKET, "TRANSCRIPCION_CENSURADA": "true"}
    )

    assert lector.bucket == BUCKET
    assert lector.censurada is True
    assert json.dumps(lector.censurada) == "true"


def test_fallo_de_red_sin_codigo_tambien_es_error_de_almacenamiento() -> None:
    class _Roto:
        def get_object(self, **kwargs: Any) -> Any:
            raise EndpointConnectionError(endpoint_url="https://x")

    with pytest.raises(ErrorAlmacenamiento):
        TranscripcionesS3(_Roto(), BUCKET).leer(CLAVE)


def test_rechaza_un_objeto_que_declara_ser_demasiado_grande() -> None:
    cliente = _cliente()
    with Stubber(cliente) as stubber:
        stubber.add_response(
            "get_object",
            {"Body": _cuerpo(b"{}"), "ContentLength": MAXIMO_BYTES + 1},
        )

        with pytest.raises(TranscripcionInvalida):
            TranscripcionesS3(cliente, BUCKET).leer(CLAVE)


def test_rechaza_un_objeto_grande_aunque_declare_menos() -> None:
    cliente = _cliente()
    cuerpo = b" " * (MAXIMO_BYTES + 10)
    with Stubber(cliente) as stubber:
        stubber.add_response(
            "get_object", {"Body": _cuerpo(cuerpo), "ContentLength": 10}
        )

        with pytest.raises(TranscripcionInvalida):
            TranscripcionesS3(cliente, BUCKET).leer(CLAVE)


def test_lee_como_mucho_el_tope_mas_un_byte() -> None:
    class _Cuerpo:
        pedido: int | None = None

        def read(self, cantidad: int | None = None) -> bytes:
            self.pedido = cantidad
            return b"{}"

    cuerpo = _Cuerpo()

    class _Cliente:
        def get_object(self, **kwargs: Any) -> Any:
            return {"Body": cuerpo}

    with pytest.raises(TranscripcionInvalida):
        TranscripcionesS3(_Cliente(), BUCKET).leer(CLAVE)  # `{}` sin Transcript

    assert cuerpo.pedido == MAXIMO_BYTES + 1
