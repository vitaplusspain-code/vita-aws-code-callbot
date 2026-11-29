import logging

import pytest
from pydantic import ValidationError

from core.alerta import Alerta, ReglasAviso, es_grave, es_reciente
from core.errores import ErrorConfiguracion

ALERTA_ID = "0f8fad5b-d9cb-469f-a165-70867728950e"
PERSONA_ID = "7c9e6679-7425-40de-944b-e07fc1f90ae7"


@pytest.fixture(autouse=True)
def _logs_del_core_hacia_caplog(monkeypatch: pytest.MonkeyPatch) -> None:
    """El handler de Lambda redirige el logger `core`; aquí vuelve a `logging`."""
    nucleo = logging.getLogger("core")
    monkeypatch.setattr(nucleo, "handlers", [])
    monkeypatch.setattr(nucleo, "propagate", True)


def _alerta(**cambios: object) -> Alerta:
    datos: dict[str, object] = {
        "alert_id": ALERTA_ID,
        "person_id": PERSONA_ID,
        "rule_id": "fall.detected",
        "severity": "critical",
        "antiguedad_segundos": 60,
        "persona_nombre": "Carmen",
    }
    return Alerta.model_validate(datos | cambios)


REGLAS = ReglasAviso(reglas_siempre=frozenset({"sos"}), antiguedad_maxima_segundos=3600)


def test_alerta_valida_se_construye() -> None:
    alerta = _alerta()

    assert alerta.alert_id == ALERTA_ID
    assert alerta.severity == "critical"


@pytest.mark.parametrize("severidad", ["info", "low", "medium", "high", "critical"])
def test_alerta_acepta_las_severidades_de_la_tabla_de_llamadas(severidad: str) -> None:
    assert _alerta(severity=severidad).severity == severidad


@pytest.mark.parametrize(
    ("recibida", "esperada"),
    [
        (" High ", "high"),
        ("CRITICAL", "critical"),
        ("  Low  ", "low"),
        ("Info", "info"),
    ],
)
def test_alerta_normaliza_mayusculas_y_espacios_de_la_severidad(
    recibida: str, esperada: str, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING, logger="core.alerta"):
        alerta = _alerta(severity=recibida)

    assert alerta.severity == esperada
    assert caplog.records == []


@pytest.mark.parametrize("recibida", ["urgent", "", "   ", None, 3, "alta-gravedad"])
def test_severidad_desconocida_se_trata_como_critical_y_avisa_sin_el_valor(
    recibida: object, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING, logger="core.alerta"):
        alerta = _alerta(severity=recibida)

    assert alerta.severity == "critical"
    (registro,) = caplog.records
    assert registro.levelno == logging.WARNING
    assert registro.getMessage() == "severidad_desconocida"
    texto = caplog.text
    assert "Carmen" not in texto
    assert ALERTA_ID not in texto
    if isinstance(recibida, str) and recibida.strip():
        assert recibida not in texto


def test_alerta_con_severidad_desconocida_es_grave_y_reciente() -> None:
    alerta = _alerta(severity="urgent", rule_id="otra")

    assert es_grave(alerta, REGLAS)
    assert es_reciente(alerta, REGLAS)


def test_alerta_con_campo_extra_es_invalida() -> None:
    with pytest.raises(ValidationError):
        _alerta(notes="secreto")


def test_el_error_de_la_alerta_no_incluye_el_nombre() -> None:
    with pytest.raises(ValidationError) as info:
        _alerta(persona_nombre="Secreto​")

    assert "Secreto" not in str(info.value)


def test_el_nombre_no_sale_en_la_representacion() -> None:
    assert "Carmen" not in repr(_alerta())


def test_alerta_critica_es_grave() -> None:
    assert es_grave(_alerta(severity="critical", rule_id="otra"), REGLAS)


def test_alerta_no_critica_de_una_regla_que_siempre_avisa_es_grave() -> None:
    assert es_grave(_alerta(severity="high", rule_id="sos"), REGLAS)


def test_alerta_no_critica_de_otra_regla_no_es_grave() -> None:
    assert not es_grave(_alerta(severity="high", rule_id="otra"), REGLAS)


@pytest.mark.parametrize("segundos", [-5, 0, 3599, 3600])
def test_alerta_dentro_del_limite_es_reciente(segundos: int) -> None:
    assert es_reciente(_alerta(antiguedad_segundos=segundos), REGLAS)


def test_alerta_por_encima_del_limite_no_es_reciente() -> None:
    assert not es_reciente(_alerta(antiguedad_segundos=3601), REGLAS)


@pytest.mark.parametrize("segundos", [0, -1])
def test_reglas_con_limite_no_positivo_son_un_error_de_configuracion(
    segundos: int,
) -> None:
    with pytest.raises(ErrorConfiguracion):
        ReglasAviso(reglas_siempre=frozenset(), antiguedad_maxima_segundos=segundos)


def test_reglas_normalizan_a_frozenset() -> None:
    reglas = ReglasAviso(
        reglas_siempre={"sos"},  # type: ignore[arg-type]
        antiguedad_maxima_segundos=60,
    )

    assert reglas.reglas_siempre == frozenset({"sos"})
    assert isinstance(reglas.reglas_siempre, frozenset)


@pytest.mark.parametrize("regla", ["", " sos", "s​os"])
def test_reglas_con_una_regla_invalida_son_un_error_de_configuracion(
    regla: str,
) -> None:
    with pytest.raises(ErrorConfiguracion) as info:
        ReglasAviso(reglas_siempre=frozenset({regla}), antiguedad_maxima_segundos=60)

    assert info.value.__context__ is None


def test_alerta_sin_tipo_lo_deja_a_none() -> None:
    assert _alerta().tipo_alerta is None


@pytest.mark.parametrize("tipo", ["sos", "fall"])
def test_alerta_admite_los_tipos_de_la_lista_blanca(tipo: str) -> None:
    assert _alerta(tipo_alerta=tipo).tipo_alerta == tipo


@pytest.mark.parametrize("tipo", ["otra", "SOS", " sos", "", 7, ["sos"], {"a": 1}])
def test_alerta_descarta_un_tipo_fuera_de_la_lista_sin_registrarlo(
    tipo: object, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.DEBUG):
        alerta = _alerta(tipo_alerta=tipo)

    assert alerta.tipo_alerta is None
    assert caplog.records == []
    assert repr(tipo) not in caplog.text
