"""Ficha y transcripción de las llamadas `nova-v1` del frontal de demo."""

import io
import json
from typing import Any

import acciones
import boto3
import pytest
from acciones import Config, Demo, ErrorDemo, FichaNova, Turno, cargar_config
from botocore.exceptions import ClientError
from botocore.response import StreamingBody
from botocore.stub import Stubber
from vista_nova import MAX_TURNOS, pintar_ficha

CALL_ID = "11111111-1111-4111-8111-111111111111"
BUCKET = "bucket-transcripciones-test"
CLAVE = "Analysis/Voice/2026/11/29/abc_analysis.json"
ENTORNO = {
    "CALLBOT_API_URL": "https://api.example.test/v1",
    "CALLBOT_API_KEY": "clave",
    "DB_CLUSTER_ARN": "arn:aws:rds:eu-west-1:1:cluster:x",
    "DB_SECRET_ARN": "arn:aws:secretsmanager:eu-west-1:1:secret:y",
    "DB_NAME": "base",
    "LANZADOR_FUNCION": "lanzador",
    "AWS_REGION": "eu-west-1",
    "AWS_PROFILE": "perfil",
}
CONTACT_LENS = {
    "Participants": [
        {"ParticipantId": "p1", "ParticipantRole": "AGENT"},
        {"ParticipantId": "p2", "ParticipantRole": "CUSTOMER"},
    ],
    "Transcript": [
        {"ParticipantId": "p1", "Content": "Hola, soy VITA."},
        {"ParticipantId": "p2", "Content": "Hola, estoy bien."},
        {"ParticipantId": "p1", "Content": ""},
        {"ParticipantId": "SYSTEM", "Content": "Aviso del sistema."},
    ],
}


def _config(**extra: str) -> Config:
    return cargar_config({**ENTORNO, **extra})


def _demo(*, con_bucket: bool = True) -> tuple[Demo, Stubber, Stubber]:
    sesion = boto3.Session(region_name="eu-west-1")
    rds, s3 = sesion.client("rds-data"), sesion.client("s3")
    config = _config(TRANSCRIPCIONES_BUCKET=BUCKET if con_bucket else "")
    demo = Demo(config, rds, sesion.client("lambda"), s3=s3 if con_bucket else None)
    return demo, Stubber(rds), Stubber(s3)


def _filas(stub: Stubber, filas: list[dict[str, Any]]) -> None:
    stub.add_response(
        "execute_statement",
        {"numberOfRecordsUpdated": 0, "formattedRecords": json.dumps(filas)},
    )


def _objeto(stub: Stubber, cuerpo: bytes) -> None:
    stub.add_response(
        "get_object",
        {"Body": StreamingBody(io.BytesIO(cuerpo), len(cuerpo))},
        {"Bucket": BUCKET, "Key": CLAVE},
    )


def _error_s3(stub: Stubber, codigo: str) -> None:
    stub.add_client_error("get_object", service_error_code=codigo)


# -- Configuración -----------------------------------------------------------


def test_el_bucket_es_opcional_y_se_lee_del_entorno() -> None:
    assert _config().bucket_transcripciones == ""
    assert _config(TRANSCRIPCIONES_BUCKET=f" {BUCKET} ").bucket_transcripciones == (
        BUCKET
    )
    assert "TRANSCRIPCIONES_BUCKET" not in acciones.VARIABLES_OBLIGATORIAS


def test_sin_bucket_la_transcripcion_no_esta_disponible() -> None:
    demo, _, _ = _demo(con_bucket=False)

    assert demo.transcripcion_disponible is False
    with pytest.raises(ErrorDemo):
        demo.transcripcion(CLAVE)


# -- Ficha -------------------------------------------------------------------


def test_ficha_nova_lee_resumen_explicacion_temas_y_clave() -> None:
    demo, rds, _ = _demo()
    _filas(
        rds,
        [
            {
                "transcript_s3_key": CLAVE,
                "summary": "Ha dormido bien.",
                "explanation": json.dumps({"texto": "Lo dijo ella."}),
                "follow_up_topics": ["sueño", "visita de la nieta"],
                "es_nova": True,
                "autolesion": False,
            }
        ],
    )

    with rds:
        ficha = demo.ficha_nova(CALL_ID)

    assert ficha is not None
    assert ficha.autolesion is False
    assert ficha.resumen == "Ha dormido bien."
    assert ficha.explicacion == "Lo dijo ella."
    assert ficha.temas == ("sueño", "visita de la nieta")
    assert ficha.clave_transcripcion == CLAVE


def test_ficha_nova_acepta_jsonb_ya_decodificado_y_temas_en_texto() -> None:
    demo, rds, _ = _demo()
    _filas(
        rds,
        [
            {
                "summary": None,
                "explanation": {"texto": "Explicación"},
                "follow_up_topics": json.dumps(["a", "", 3, "b"]),
                "es_nova": True,
            }
        ],
    )

    with rds:
        ficha = demo.ficha_nova(CALL_ID)

    assert ficha is not None
    assert ficha.resumen is None
    assert ficha.explicacion == "Explicación"
    assert ficha.temas == ("a", "b")
    assert ficha.clave_transcripcion is None


def test_ficha_nova_envia_el_call_id_como_uuid_y_pregunta_por_nova_v1() -> None:
    demo, rds, _ = _demo()
    esperado = {
        "resourceArn": ENTORNO["DB_CLUSTER_ARN"],
        "secretArn": ENTORNO["DB_SECRET_ARN"],
        "database": "base",
        "sql": acciones._SQL_FICHA_NOVA,
        "parameters": [
            {
                "name": "call_id",
                "value": {"stringValue": CALL_ID},
                "typeHint": "UUID",
            }
        ],
        "formatRecordsAs": "JSON",
    }
    rds.add_response(
        "execute_statement",
        {"numberOfRecordsUpdated": 0, "formattedRecords": "[]"},
        esperado,
    )

    with rds:
        assert demo.ficha_nova(CALL_ID) is None

    assert "'nova-v1'" in acciones._SQL_FICHA_NOVA
    assert "'transcript_review'" in acciones._SQL_FICHA_NOVA


@pytest.mark.parametrize(
    "filas",
    [[], [{"summary": "x", "es_nova": False}], [{"summary": "x"}]],
)
def test_ficha_nova_es_none_si_la_llamada_no_es_nova(
    filas: list[dict[str, Any]],
) -> None:
    demo, rds, _ = _demo()
    _filas(rds, filas)

    with rds:
        assert demo.ficha_nova(CALL_ID) is None


# -- Transcripción -----------------------------------------------------------


def test_transcripcion_pinta_turnos_y_solo_customer_es_el_mayor() -> None:
    demo, _, s3 = _demo()
    _objeto(s3, json.dumps(CONTACT_LENS).encode())

    with s3:
        turnos = demo.transcripcion(CLAVE)

    assert turnos == [
        Turno(es_mayor=False, texto="Hola, soy VITA."),
        Turno(es_mayor=True, texto="Hola, estoy bien."),
        Turno(es_mayor=False, texto="Aviso del sistema."),
    ]


def test_transcripcion_usa_el_rol_del_propio_turno_si_no_hay_participants() -> None:
    demo, _, s3 = _demo()
    documento = {
        "Transcript": [
            {"ParticipantId": "CUSTOMER", "Content": "Buenas"},
            {"ParticipantId": "AGENT", "Content": "Hola"},
            {"ParticipantId": "x", "ParticipantRole": "CUSTOMER", "Content": "Sí"},
        ]
    }
    _objeto(s3, json.dumps(documento).encode())

    with s3:
        turnos = demo.transcripcion(CLAVE)

    assert [t.es_mayor for t in turnos or []] == [True, False, True]


def test_transcripcion_aun_no_extraida_devuelve_none() -> None:
    demo, _, s3 = _demo()
    _error_s3(s3, "NoSuchKey")

    with s3:
        assert demo.transcripcion(CLAVE) is None


def test_transcripcion_con_acceso_denegado_no_filtra_el_bucket() -> None:
    demo, _, s3 = _demo()
    _error_s3(s3, "AccessDenied")

    with s3, pytest.raises(ErrorDemo) as error:
        demo.transcripcion(CLAVE)

    assert BUCKET not in str(error.value)
    assert CLAVE not in str(error.value)
    assert "AccessDenied" in str(error.value)


@pytest.mark.parametrize(
    "cuerpo",
    [b"no es json", json.dumps([1, 2]).encode()],
)
def test_transcripcion_ilegible_o_inesperada_da_error_claro(cuerpo: bytes) -> None:
    demo, _, s3 = _demo()
    _objeto(s3, cuerpo)

    with s3, pytest.raises(ErrorDemo):
        demo.transcripcion(CLAVE)


def test_transcripcion_demasiado_grande_se_rechaza(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(acciones, "MAX_BYTES_TRANSCRIPCION", 10)
    demo, _, s3 = _demo()
    _objeto(s3, b"x" * 50)

    with s3, pytest.raises(ErrorDemo, match="grande"):
        demo.transcripcion(CLAVE)


def test_transcripcion_vacia_devuelve_lista_vacia() -> None:
    demo, _, s3 = _demo()
    _objeto(s3, b"{}")

    with s3:
        assert demo.transcripcion(CLAVE) == []


def test_error_de_cliente_es_un_client_error_de_botocore() -> None:
    # Guarda del propio test: el stub de S3 lanza ClientError con ese código.
    _, _, s3 = _demo()
    _error_s3(s3, "NoSuchKey")
    with s3, pytest.raises(ClientError):
        s3.client.get_object(Bucket=BUCKET, Key=CLAVE)


# -- D1: autolesión, falla cerrado ---------------------------------------------


@pytest.mark.parametrize(
    ("valor", "esperado"), [(True, True), (False, False), (None, True), ("t", True)]
)
def test_autolesion_solo_es_false_si_la_base_lo_dice(
    valor: Any, esperado: bool
) -> None:
    demo, rds, _ = _demo()
    fila = {"es_nova": True, "summary": "x", "autolesion": valor}
    _filas(rds, [fila])

    with rds:
        ficha = demo.ficha_nova(CALL_ID)

    assert ficha is not None
    assert ficha.autolesion is esperado


def test_sin_la_columna_autolesion_se_considera_que_la_hay() -> None:
    demo, rds, _ = _demo()
    _filas(rds, [{"es_nova": True}])

    with rds:
        ficha = demo.ficha_nova(CALL_ID)

    assert ficha is not None
    assert ficha.autolesion is True
    assert "kind = 'self_harm'" in acciones._SQL_FICHA_NOVA


# -- D3: validación de la clave -------------------------------------------------


@pytest.mark.parametrize(
    "clave",
    [
        "",
        "otra/Analysis/Voice/a.json",
        "Analysis/Voice/a.txt",
        "Analysis/Voice/../secreto.json",
        "Analysis/Voice/a..b.json",
        "analysis/voice/a.json",
        "Analysis/Chat/a.json",
    ],
)
def test_clave_invalida_no_toca_s3(clave: str) -> None:
    demo, _, s3 = _demo()

    with s3, pytest.raises(ErrorDemo) as error:  # sin respuestas encoladas
        demo.transcripcion(clave)

    assert str(error.value) == "La clave de la transcripción no es válida."
    assert clave not in str(error.value) or clave == ""


# -- D2 y D4: pantalla ------------------------------------------------------------


class StFalso:
    """Registra qué método de Streamlit se usa con qué texto."""

    def __init__(self) -> None:
        self.session_state: dict[str, Any] = {}
        self.llamadas: list[tuple[str, str]] = []

    def _anota(self, nombre: str, texto: str = "", **_: Any) -> None:
        self.llamadas.append((nombre, texto))

    def __getattr__(self, nombre: str) -> Any:
        if nombre in ("text", "markdown", "info", "caption", "write", "button"):
            return lambda texto="", **kw: self._anota(nombre, texto, **kw)
        raise AttributeError(nombre)

    def expander(self, titulo: str) -> "StFalso":
        self._anota("expander", titulo)
        return self

    def __enter__(self) -> "StFalso":
        return self

    def __exit__(self, *_: object) -> None:
        return None

    def textos(self, metodo: str) -> list[str]:
        return [t for m, t in self.llamadas if m == metodo]


IMAGEN = "![](http://x/y.png)"


def _ficha(**cambios: Any) -> FichaNova:
    base: dict[str, Any] = {
        "resumen": f"Resumen {IMAGEN}",
        "explicacion": f"Explica [clic](http://x) {IMAGEN}",
        "temas": (f"tema {IMAGEN}",),
        "clave_transcripcion": CLAVE,
        "autolesion": False,
    }
    return FichaNova(**{**base, **cambios})


def test_el_texto_del_modelo_se_pinta_en_texto_plano_nunca_como_markdown() -> None:
    demo, _, s3 = _demo()
    st = StFalso()
    documento = {"Transcript": [{"ParticipantId": "CUSTOMER", "Content": IMAGEN}]}
    _objeto(s3, json.dumps(documento).encode())

    with s3:
        pintar_ficha(st, demo, _ficha(), listo=True)

    planos = st.textos("text")
    assert f"Resumen {IMAGEN}" in planos
    assert f"Explica [clic](http://x) {IMAGEN}" in planos
    assert f"- tema {IMAGEN}" in planos
    assert f"Mayor: {IMAGEN}" in planos
    for metodo in ("markdown", "info", "caption", "write"):
        assert not any("http://x" in t for t in st.textos(metodo))


def test_con_autolesion_no_se_lee_ni_se_enseña_la_transcripcion() -> None:
    demo, _, s3 = _demo()
    st = StFalso()

    with s3:  # sin respuestas encoladas: leer de S3 fallaría
        pintar_ficha(st, demo, _ficha(autolesion=True), listo=True)

    assert not any(m == "expander" for m, _ in st.llamadas)
    assert not any("Mayor" in t for t in st.textos("text"))


def test_transcripcion_pendiente_avisa_y_ofrece_refrescar() -> None:
    demo, _, s3 = _demo()
    st = StFalso()
    _error_s3(s3, "NoSuchKey")

    with s3:
        pintar_ficha(st, demo, _ficha(), listo=True)

    assert "La transcripción tarda unos minutos en estar lista." in st.textos("info")
    assert "Refrescar" in st.textos("button")
    assert not st.session_state["transcripciones"]


def test_pinta_como_mucho_200_turnos_y_avisa() -> None:
    demo, _, s3 = _demo()
    st = StFalso()
    turnos = [{"ParticipantId": "AGENT", "Content": f"t{i}"} for i in range(250)]
    _objeto(s3, json.dumps({"Transcript": turnos}).encode())

    with s3:
        pintar_ficha(st, demo, _ficha(), listo=True)

    pintados = [t for t in st.textos("text") if t.startswith("VITA: ")]
    assert len(pintados) == MAX_TURNOS == 200
    assert any("200 de 250" in t for t in st.textos("caption"))


def test_la_transcripcion_leida_se_guarda_en_sesion_por_clave() -> None:
    demo, _, s3 = _demo()
    st = StFalso()
    _objeto(s3, json.dumps(CONTACT_LENS).encode())  # una sola respuesta

    with s3:
        pintar_ficha(st, demo, _ficha(), listo=True)
        pintar_ficha(st, demo, _ficha(), listo=True)  # sin segunda lectura

    assert list(st.session_state["transcripciones"]) == [CLAVE]
    assert st.textos("text").count("Mayor: Hola, estoy bien.") == 2
