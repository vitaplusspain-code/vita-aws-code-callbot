import logging
from pathlib import Path

import pytest

from core.errores import ErrorExtractor, SalidaExtractorInvalida
from core.extraccion import TEXTO_RIESGO_GRAVE
from core.extraer import EstadoExtraccion, ServicioExtraccion
from core.puertos_extraccion import (
    ExtractorLLM,
    LectorTranscripcion,
    LlamadaExtraccion,
    RepositorioExtraccion,
)
from core.riesgo import TipoRiesgo
from core.transcripcion import Transcripcion, parsear_contact_lens
from tests.dobles_extraccion import ExtractorFalso, LectorFalso, RepositorioFalso

FIXTURES = Path(__file__).parent / "fixtures"
LLAMADA = LlamadaExtraccion("44444444-4444-4444-4444-444444444444", "c-1")
CLAVE = "Analysis/Voice/2026/11/29/c-1_analysis_2026-11-29T10:00:00Z.json"


def _transcripcion(nombre: str) -> Transcripcion:
    crudo = (FIXTURES / nombre).read_text(encoding="utf-8")
    return parsear_contact_lens(crudo)


def _servicio(
    transcripcion: Transcripcion,
    extractor: ExtractorFalso,
    llamada: LlamadaExtraccion | None = LLAMADA,
) -> tuple[ServicioExtraccion, RepositorioFalso]:
    repo = RepositorioFalso(llamada)
    return ServicioExtraccion(repo, LectorFalso(transcripcion), extractor), repo


def _fixture(nombre: str, extractor: ExtractorFalso, **kw: object) -> tuple:
    return _servicio(_transcripcion(nombre), extractor, **kw)  # type: ignore[arg-type]


def test_los_dobles_cumplen_los_puertos() -> None:
    assert isinstance(RepositorioFalso(None), RepositorioExtraccion)
    assert isinstance(ExtractorFalso(), ExtractorLLM)
    assert isinstance(LectorFalso(Transcripcion(())), LectorTranscripcion)


def test_llamada_normal_guarda_clave_y_extraccion_sin_riesgo() -> None:
    extractor = ExtractorFalso(
        {
            "observaciones": [
                {
                    "indicator_code": "sueno",
                    "valor": "regular",
                    "verbatim": "he dormido regular",
                },
                {
                    "indicator_code": "sueno_inventado",
                    "valor": "x",
                    "verbatim": "x",
                },
            ],
            "resumen": "Durmió regular y comió bien.",
        }
    )
    servicio, repo = _fixture("transcripcion_normal.json", extractor)

    resumen = servicio.procesar("c-1", CLAVE)

    assert resumen.estado is EstadoExtraccion.EXTRAIDA
    assert (resumen.observaciones, resumen.descartadas, resumen.riesgos) == (1, 1, ())
    assert repo.eventos == ["transcripcion", "extraccion"]
    assert repo.claves == [CLAVE]
    assert repo.sin_frases is False


def test_con_riesgo_lo_guarda_antes_de_llamar_al_modelo(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING)
    servicio, repo = _fixture("transcripcion_riesgo.json", ExtractorFalso())

    resumen = servicio.procesar("c-1", CLAVE)

    assert repo.eventos == ["transcripcion", "riesgo", "extraccion"]
    assert resumen.riesgos == (TipoRiesgo.CHEST_PAIN.value,)
    marcas = [r for r in caplog.records if r.getMessage() == "RIESGO_EN_TRANSCRIPCION"]
    assert len(marcas) == 1
    assert marcas[0].tipos == ["chest_pain"]
    assert "pecho" not in caplog.text


def test_si_el_modelo_falla_el_riesgo_ya_esta_guardado() -> None:
    servicio, repo = _fixture("transcripcion_riesgo.json", ExtractorFalso(falla=True))

    with pytest.raises(ErrorExtractor):
        servicio.procesar("c-1", CLAVE)

    assert repo.eventos == ["transcripcion", "riesgo"]


def test_salida_invalida_del_modelo_se_propaga() -> None:
    servicio, repo = _fixture("transcripcion_normal.json", ExtractorFalso({"x": 1}))

    with pytest.raises(SalidaExtractorInvalida):
        servicio.procesar("c-1", CLAVE)

    assert "extraccion" not in repo.eventos


def test_autolesion_se_guarda_sin_frases() -> None:
    transcripcion = parsear_contact_lens(
        {"Transcript": [{"ParticipantId": "CUSTOMER", "Content": "quiero morirme"}]}
    )
    servicio, repo = _servicio(transcripcion, ExtractorFalso())

    servicio.procesar("c-1", CLAVE)

    assert repo.sin_frases is True


def test_llamada_desconocida_no_hace_nada() -> None:
    extractor = ExtractorFalso()
    servicio, repo = _fixture("transcripcion_normal.json", extractor, llamada=None)

    resumen = servicio.procesar("c-1", CLAVE)

    assert resumen.estado is EstadoExtraccion.LLAMADA_DESCONOCIDA
    assert repo.eventos == []
    assert extractor.llamadas == 0


def test_sin_habla_del_mayor_no_llama_al_modelo() -> None:
    extractor = ExtractorFalso()
    transcripcion = parsear_contact_lens(
        {"Transcript": [{"ParticipantId": "AGENT", "Content": "¿Hola?"}]}
    )
    servicio, repo = _servicio(transcripcion, extractor)

    resumen = servicio.procesar("c-1", CLAVE)

    assert resumen.estado is EstadoExtraccion.SIN_HABLA
    assert repo.eventos == ["transcripcion"]
    assert extractor.llamadas == 0


def test_lo_inventado_por_el_modelo_no_se_guarda() -> None:
    extractor = ExtractorFalso(
        {
            "observaciones": [
                {
                    "indicator_code": "sueno",
                    "valor": "mal",
                    "verbatim": "tiene la tensión alta",
                },
                {
                    "indicator_code": "animo_motivo",
                    "valor": "Hipertensión",
                    "verbatim": "la tensión alta",
                },
            ],
            "resumen": "Bien, sale a pasear.",
        }
    )
    servicio, repo = _fixture("transcripcion_inventada.json", extractor)

    resumen = servicio.procesar("c-1", CLAVE)

    assert resumen.observaciones == 0
    assert resumen.descartadas == 2
    assert repo.resultado is not None
    assert repo.resultado.observaciones == ()


def test_analisis_no_completado_no_extrae_ni_escribe(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING)
    extractor = ExtractorFalso()
    transcripcion = parsear_contact_lens({"JobStatus": "FAILED", "Transcript": []})
    servicio, repo = _servicio(transcripcion, extractor)

    resumen = servicio.procesar("c-1", CLAVE)

    assert resumen.estado is EstadoExtraccion.ANALISIS_NO_COMPLETADO
    assert repo.eventos == []
    assert extractor.llamadas == 0
    assert caplog.records[-1].estado == "FAILED"


def test_ya_extraida_sale_sin_llamar_al_modelo_pero_conserva_el_riesgo() -> None:
    extractor = ExtractorFalso()
    servicio, repo = _fixture("transcripcion_riesgo.json", extractor)
    repo.extraida = True

    resumen = servicio.procesar("c-1", CLAVE)

    assert resumen.estado is EstadoExtraccion.YA_EXTRAIDA
    assert resumen.riesgos == ("chest_pain",)
    assert extractor.llamadas == 0
    assert "extraccion" not in repo.eventos


def test_salida_sin_forma_se_reintenta_una_vez() -> None:
    class _Dudoso(ExtractorFalso):
        def extraer(self, transcripcion, catalogo):  # type: ignore[no-untyped-def]
            self.llamadas += 1
            return {"x": 1} if self.llamadas == 1 else {"observaciones": []}

    extractor = _Dudoso()
    servicio, repo = _fixture("transcripcion_normal.json", extractor)

    resumen = servicio.procesar("c-1", CLAVE)

    assert resumen.estado is EstadoExtraccion.EXTRAIDA
    assert extractor.llamadas == 2


def test_dos_salidas_sin_forma_son_un_fallo_permanente() -> None:
    extractor = ExtractorFalso({"x": 1})
    servicio, _ = _fixture("transcripcion_normal.json", extractor)

    with pytest.raises(SalidaExtractorInvalida):
        servicio.procesar("c-1", CLAVE)

    assert extractor.llamadas == 2


def test_con_autolesion_el_resultado_llega_saneado_al_repositorio() -> None:
    transcripcion = parsear_contact_lens(
        {
            "Transcript": [
                {"ParticipantId": "CUSTOMER", "Content": "Quiero morirme de verdad."},
                {
                    "ParticipantId": "CUSTOMER",
                    "Content": "He dormido regular esta noche.",
                },
            ]
        }
    )
    extractor = ExtractorFalso(
        {
            "observaciones": [
                {
                    "indicator_code": "sueno",
                    "valor": "regular",
                    "verbatim": "he dormido regular",
                },
                {
                    "indicator_code": "animo_motivo",
                    "valor": "quiere morirse",
                    "verbatim": "quiero morirme de verdad",
                },
            ],
            "resumen": "La persona dice: quiero morirme de verdad",
            "explicacion": "quiero morirme",
            "temas_seguimiento": ["quiero morirme"],
        }
    )
    servicio, repo = _servicio(transcripcion, extractor)

    servicio.procesar("c-1", CLAVE)

    guardado = repo.resultado
    assert guardado is not None
    assert guardado.resumen == TEXTO_RIESGO_GRAVE
    assert (guardado.explicacion, guardado.temas_seguimiento) == ("", ())
    assert [o.indicator_code for o in guardado.observaciones] == ["sueno"]
    assert guardado.observaciones[0].verbatim == ""
    assert repo.sin_frases is True


def test_el_estado_del_analisis_se_trunca_en_el_log(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING)
    transcripcion = parsear_contact_lens({"JobStatus": "X" * 500, "Transcript": []})
    servicio, _ = _servicio(transcripcion, ExtractorFalso())

    servicio.procesar("c-1", CLAVE)

    assert caplog.records[-1].estado == "X" * 20
