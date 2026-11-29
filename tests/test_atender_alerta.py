"""`ServicioAlerta`: alerta con protocolo llama a la persona; lo demás, al familiar."""

import logging
from dataclasses import replace
from datetime import UTC, datetime, time
from typing import Any

import pytest

from core.alerta import Alerta, ReglasAviso
from core.atender_alerta import (
    CODIGO_INACTIVIDAD_NOCTURNA,
    PERMISO_LLAMADAS,
    ServicioAlerta,
)
from core.avisar import PERMISO_AVISOS, Desenlace, Resultado, ServicioAviso
from core.destinatario import Destinatario
from core.errores import AvisoInvalido, ErrorBaseDatos, ErrorConnect
from core.lista_blanca import ListaBlanca
from core.puertos import RepositorioAlertas
from tests.dobles import CanalFalso
from tests.dobles_alerta import CanalConversacionFalso, RepositorioAlertasFalso

ALERTA_ID = "0f8fad5b-d9cb-469f-a165-70867728950e"
PERSONA_ID = "7c9e6679-7425-40de-944b-e07fc1f90ae7"
CONTACTO_ID = "3b241101-e2bb-4255-8caf-4136c566a962"
CALL_ID = "9a1c2b3d-4e5f-4a6b-8c7d-0e1f2a3b4c5d"
CALL_ID_FAMILIAR = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
MOVIL_PERSONA = "+34600000001"
TELEFONO_FAMILIAR = "+34600000003"
# 12:00 y 03:00 de Madrid (invierno, UTC+1).
MEDIODIA = datetime(2026, 11, 27, 11, 0, tzinfo=UTC)
MADRUGADA = datetime(2026, 11, 27, 2, 0, tzinfo=UTC)
REGLAS = ReglasAviso(reglas_siempre=frozenset(), antiguedad_maxima_segundos=900)
DESTINATARIO = Destinatario(
    contacto_id=CONTACTO_ID, nombre="Francisco", telefono=TELEFONO_FAMILIAR
)


def _alerta(**cambios: Any) -> Alerta:
    datos: dict[str, Any] = {
        "alert_id": ALERTA_ID,
        "person_id": PERSONA_ID,
        "rule_id": "fall_confirmed",
        "severity": "critical",
        "antiguedad_segundos": 30,
        "persona_nombre": "Carmen",
    }
    return Alerta(**{**datos, **cambios})


def _repositorio(alerta: Alerta | None = None) -> RepositorioAlertasFalso:
    alerta = alerta or _alerta()
    return RepositorioAlertasFalso(
        alertas={alerta.alert_id: alerta},
        consentimientos={(PERSONA_ID, PERMISO_AVISOS), (PERSONA_ID, PERMISO_LLAMADAS)},
        contactos={PERSONA_ID: DESTINATARIO},
        moviles={PERSONA_ID: MOVIL_PERSONA},
    )


class Montaje:
    """Servicio con todos los dobles a la vista."""

    def __init__(
        self,
        repositorio: RepositorioAlertasFalso | None = None,
        activos: frozenset[str] = frozenset({"P2", "P3", "P4"}),
        telefonos: frozenset[str] = frozenset({MOVIL_PERSONA, TELEFONO_FAMILIAR}),
        ahora: datetime = MEDIODIA,
        noche_activa: bool = True,
    ) -> None:
        self.repo = repositorio or _repositorio()
        self.canal_familiar = CanalFalso()
        self.canal_persona = CanalConversacionFalso()
        lista = ListaBlanca(telefonos=telefonos)
        aviso = ServicioAviso(
            repositorio=self.repo,
            canal=self.canal_familiar,
            lista_blanca=lista,
            reglas=REGLAS,
            nuevo_id=lambda: CALL_ID_FAMILIAR,
        )
        self.servicio = ServicioAlerta(
            repositorio=self.repo,
            canal=self.canal_persona,
            lista_blanca=lista,
            aviso=aviso,
            reglas=REGLAS,
            protocolos_activos=activos,
            ahora=lambda: ahora,
            nuevo_id=lambda: CALL_ID,
            noche_p3_activa=noche_activa,
        )

    def atender(self) -> Desenlace:
        return self.servicio.atender(ALERTA_ID)


def test_el_doble_cumple_el_puerto() -> None:
    assert isinstance(_repositorio(), RepositorioAlertas)


# --- Camino feliz --------------------------------------------------------------


def test_caida_llama_a_la_persona_y_no_al_familiar() -> None:
    m = Montaje()

    desenlace = m.atender()

    assert desenlace == Desenlace(
        Resultado.PROTOCOLO_LLAMADA, contact_id="contacto-conversacion"
    )
    assert m.canal_persona.llamadas == [(MOVIL_PERSONA, CALL_ID)]
    assert m.canal_familiar.llamadas == []
    assert m.repo.recibidas == [ALERTA_ID]


def test_la_reserva_lleva_proposito_alerta_y_movil() -> None:
    m = Montaje()

    m.atender()

    (reserva,) = m.repo.reservas_protocolo
    assert reserva.call_id == CALL_ID
    assert reserva.proposito == "protocol_fall"
    assert reserva.alerta.rule_id == "fall_confirmed"
    assert reserva.alerta.severity == "critical"
    assert reserva.telefono == MOVIL_PERSONA
    assert reserva.version_guion
    assert m.repo.reservas == []  # nada de aviso al familiar


def test_el_contacto_se_guarda_en_la_fila() -> None:
    m = Montaje()

    m.atender()

    assert m.repo.contactos_registrados == [(CALL_ID, "contacto-conversacion")]


@pytest.mark.parametrize(
    ("rule_id", "detalle", "proposito"),
    [
        ("fall_confirmed", None, "protocol_fall"),
        ("watch_alarm", "fall", "protocol_fall"),
        ("inactivity", None, "protocol_inactivity"),
        ("unexpected_exit", None, "protocol_geofence"),
    ],
)
def test_cada_regla_usa_su_protocolo(
    rule_id: str, detalle: str | None, proposito: str
) -> None:
    alerta = _alerta(rule_id=rule_id, tipo_alerta=detalle, severity="high")
    m = Montaje(_repositorio(alerta))

    desenlace = m.atender()

    assert desenlace.resultado is Resultado.PROTOCOLO_LLAMADA
    assert m.repo.reservas_protocolo[0].proposito == proposito


def test_la_gravedad_no_importa_en_las_reglas_con_protocolo() -> None:
    m = Montaje(_repositorio(_alerta(severity="low")))

    assert m.atender().resultado is Resultado.PROTOCOLO_LLAMADA


# --- Alertas sin protocolo -----------------------------------------------------


def test_sos_va_directo_al_familiar_como_hoy() -> None:
    alerta = _alerta(rule_id="watch_alarm", tipo_alerta="sos")
    m = Montaje(_repositorio(alerta))

    desenlace = m.atender()

    assert desenlace.resultado is Resultado.LLAMADA
    assert len(m.canal_familiar.llamadas) == 1
    assert m.canal_persona.llamadas == []
    assert m.repo.reservas_protocolo == []
    assert m.repo.recibidas == [ALERTA_ID]  # una sola recepción


def test_regla_desconocida_no_critica_se_descarta_como_hoy() -> None:
    m = Montaje(_repositorio(_alerta(rule_id="otra", severity="low")))

    assert m.atender().resultado is Resultado.NO_GRAVE
    assert m.canal_familiar.llamadas == []


def test_protocolo_no_activo_va_directo() -> None:
    m = Montaje(activos=frozenset({"P3"}))

    assert m.atender().resultado is Resultado.LLAMADA
    assert m.canal_persona.llamadas == []


def test_sin_protocolos_activos_todo_va_directo() -> None:
    m = Montaje(activos=frozenset())

    assert m.atender().resultado is Resultado.LLAMADA


# --- Entrada y alertas no abiertas --------------------------------------------


def test_id_invalido_no_toca_nada() -> None:
    m = Montaje()

    with pytest.raises(AvisoInvalido):
        m.servicio.atender("no-es-uuid")

    assert m.repo.recibidas == []


def test_alerta_no_abierta() -> None:
    m = Montaje(RepositorioAlertasFalso())

    assert m.atender().resultado is Resultado.NO_ABIERTA
    assert m.repo.recibidas == [ALERTA_ID]


def test_alerta_antigua_no_llama_a_nadie() -> None:
    m = Montaje(_repositorio(_alerta(antiguedad_segundos=901)))

    assert m.atender().resultado is Resultado.ANTIGUA
    assert m.canal_persona.llamadas == []
    assert m.canal_familiar.llamadas == []


def test_alerta_justo_en_el_limite_de_antiguedad_llama() -> None:
    m = Montaje(_repositorio(_alerta(antiguedad_segundos=900)))

    assert m.atender().resultado is Resultado.PROTOCOLO_LLAMADA


# --- Descartes: aviso directo al familiar --------------------------------------


def test_sin_consentimiento_calls_avisa_al_familiar() -> None:
    repo = _repositorio()
    repo.consentimientos.discard((PERSONA_ID, PERMISO_LLAMADAS))
    m = Montaje(repo)

    desenlace = m.atender()

    assert desenlace.resultado is Resultado.LLAMADA
    assert desenlace.motivo_directo == "sin_consentimiento_llamadas"
    assert m.canal_persona.llamadas == []
    assert m.canal_familiar.llamadas[0][0] == TELEFONO_FAMILIAR
    assert m.repo.reservas_protocolo == []


def test_sin_movil_avisa_al_familiar() -> None:
    repo = _repositorio()
    repo.moviles.clear()
    m = Montaje(repo)

    desenlace = m.atender()

    assert desenlace.resultado is Resultado.LLAMADA
    assert desenlace.motivo_directo == "sin_movil"
    assert m.canal_persona.llamadas == []


def test_movil_fuera_de_la_lista_blanca_avisa_al_familiar() -> None:
    m = Montaje(telefonos=frozenset({TELEFONO_FAMILIAR}))

    desenlace = m.atender()

    assert desenlace.resultado is Resultado.LLAMADA
    assert desenlace.motivo_directo == "fuera_lista_blanca"
    assert m.canal_persona.llamadas == []
    assert m.repo.reservas_protocolo == []


def test_el_aviso_directo_aplica_sus_propios_filtros() -> None:
    """Sin `alert_calls`, el aviso directo no sale (como hoy)."""
    repo = _repositorio()
    repo.moviles.clear()
    repo.consentimientos.discard((PERSONA_ID, PERMISO_AVISOS))
    m = Montaje(repo)

    assert m.atender().resultado is Resultado.SIN_CONSENTIMIENTO


def test_el_aviso_directo_de_una_regla_con_protocolo_ignora_la_gravedad() -> None:
    alerta = _alerta(rule_id="inactivity", severity="medium")
    repo = _repositorio(alerta)
    repo.moviles.clear()
    m = Montaje(repo)

    desenlace = m.atender()

    assert desenlace.resultado is Resultado.LLAMADA
    assert m.canal_familiar.llamadas != []


def test_fallo_del_canal_marca_la_fila_y_avisa_al_familiar() -> None:
    m = Montaje()
    m.canal_persona.error = ErrorConnect("fallo")

    desenlace = m.atender()

    assert desenlace.resultado is Resultado.LLAMADA
    assert desenlace.motivo_directo == "fallo_canal"
    assert m.repo.fallos == [(CALL_ID, ErrorConnect.codigo)]
    assert m.repo.contactos_registrados == [(CALL_ID_FAMILIAR, "contacto-1")]


def test_error_inesperado_del_canal_marca_la_fila_y_avisa_al_familiar(
    caplog: pytest.LogCaptureFixture,
) -> None:
    m = Montaje()
    m.canal_persona.error = RuntimeError("bug con datos +34600000001")

    with caplog.at_level(logging.ERROR):
        desenlace = m.atender()

    assert desenlace.resultado is Resultado.LLAMADA
    assert desenlace.motivo_directo == "error_inesperado"
    assert m.repo.fallos == [(CALL_ID, "error_interno")]
    assert "+34600000001" not in caplog.text
    assert "bug" not in caplog.text


def test_si_no_se_puede_marcar_el_fallo_igualmente_avisa_al_familiar() -> None:
    m = Montaje()
    m.canal_persona.error = ErrorConnect("fallo")
    m.repo.fallar_al_registrar_fallo = ErrorBaseDatos("x")

    assert m.atender().resultado is Resultado.LLAMADA


def test_si_no_se_puede_reservar_avisa_al_familiar() -> None:
    """Por ejemplo, la migración 0015 sin aplicar: la caída no se pierde."""
    m = Montaje()
    m.repo.fallar_al_reservar_protocolo = ErrorBaseDatos("check")

    desenlace = m.atender()

    assert desenlace.resultado is Resultado.LLAMADA
    assert desenlace.motivo_directo == "fallo_reserva"
    assert m.canal_persona.llamadas == []


def test_si_aurora_falla_antes_de_decidir_se_propaga() -> None:
    m = Montaje()
    m.repo.fallar_al_leer_alerta = ErrorBaseDatos("x")

    with pytest.raises(ErrorBaseDatos):
        m.atender()


def test_contacto_sin_registro_tras_llamar() -> None:
    m = Montaje()
    m.repo.fallar_al_registrar_contacto = ErrorBaseDatos("x")

    desenlace = m.atender()

    assert desenlace == Desenlace(
        Resultado.PROTOCOLO_LLAMADA_SIN_REGISTRO, contact_id="contacto-conversacion"
    )
    assert m.canal_familiar.llamadas == []


# --- Doble entrega -------------------------------------------------------------


def test_doble_entrega_llama_una_sola_vez() -> None:
    m = Montaje()

    primera = m.atender()
    segunda = m.atender()

    assert primera.resultado is Resultado.PROTOCOLO_LLAMADA
    assert segunda.resultado is Resultado.PROTOCOLO_YA_RESERVADA
    assert len(m.canal_persona.llamadas) == 1
    assert m.canal_familiar.llamadas == []


# --- Horario nocturno ----------------------------------------------------------


@pytest.mark.parametrize(
    ("rule_id", "detalle"),
    [("fall_confirmed", None), ("watch_alarm", "fall"), ("unexpected_exit", None)],
)
def test_de_noche_caida_y_geocerca_llaman_a_la_persona(
    rule_id: str, detalle: str | None
) -> None:
    alerta = _alerta(rule_id=rule_id, tipo_alerta=detalle)
    m = Montaje(_repositorio(alerta), ahora=MADRUGADA)

    assert m.atender().resultado is Resultado.PROTOCOLO_LLAMADA


def test_de_noche_la_inactividad_solo_se_registra(
    caplog: pytest.LogCaptureFixture,
) -> None:
    alerta = _alerta(rule_id="inactivity", severity="high")
    m = Montaje(_repositorio(alerta), ahora=MADRUGADA)

    with caplog.at_level(logging.INFO):
        desenlace = m.atender()

    assert desenlace.resultado is Resultado.INACTIVIDAD_NOCTURNA
    assert m.canal_persona.llamadas == []
    assert m.canal_familiar.llamadas == []
    assert m.repo.reservas == []
    (reserva,) = m.repo.reservas_protocolo
    assert reserva.proposito == "protocol_inactivity"
    assert m.repo.fallos == [(CALL_ID, CODIGO_INACTIVIDAD_NOCTURNA)]
    assert "inactividad_nocturna_registrada" in caplog.text
    assert MOVIL_PERSONA not in caplog.text


def test_de_noche_la_inactividad_sin_movil_solo_deja_el_log(
    caplog: pytest.LogCaptureFixture,
) -> None:
    alerta = _alerta(rule_id="inactivity", severity="high")
    repo = _repositorio(alerta)
    repo.moviles.clear()
    m = Montaje(repo, ahora=MADRUGADA)

    with caplog.at_level(logging.INFO):
        desenlace = m.atender()

    assert desenlace.resultado is Resultado.INACTIVIDAD_NOCTURNA
    assert m.repo.reservas_protocolo == []
    assert m.canal_familiar.llamadas == []
    assert "inactividad_nocturna_registrada" in caplog.text


def test_de_noche_la_inactividad_duplicada_no_marca_dos_veces() -> None:
    alerta = _alerta(rule_id="inactivity", severity="high")
    m = Montaje(_repositorio(alerta), ahora=MADRUGADA)

    m.atender()
    m.atender()

    assert len(m.repo.fallos) == 1


def test_de_noche_la_inactividad_antigua_se_descarta_sin_registrar() -> None:
    alerta = _alerta(rule_id="inactivity", antiguedad_segundos=5000)
    m = Montaje(_repositorio(alerta), ahora=MADRUGADA)

    assert m.atender().resultado is Resultado.ANTIGUA
    assert m.repo.reservas_protocolo == []


def test_de_dia_la_inactividad_llama() -> None:
    alerta = _alerta(rule_id="inactivity", severity="high")
    m = Montaje(_repositorio(alerta), ahora=MEDIODIA)

    assert m.atender().resultado is Resultado.PROTOCOLO_LLAMADA


def test_de_noche_si_falla_registrar_la_inactividad_no_despierta_a_nadie() -> None:
    alerta = _alerta(rule_id="inactivity", severity="high")
    m = Montaje(_repositorio(alerta), ahora=MADRUGADA)
    m.repo.fallar_al_registrar_fallo = ErrorBaseDatos("x")

    assert m.atender().resultado is Resultado.INACTIVIDAD_NOCTURNA
    assert m.canal_familiar.llamadas == []


def test_con_inicio_de_noche_movido_la_inactividad_a_las_22_todavia_llama() -> None:
    alerta = _alerta(rule_id="inactivity", severity="high")
    m = Montaje(_repositorio(alerta), ahora=datetime(2026, 11, 27, 21, 0, tzinfo=UTC))
    m.servicio = replace(m.servicio, inicio_noche=time(23, 0))

    assert m.atender().resultado is Resultado.PROTOCOLO_LLAMADA


def test_con_la_regla_de_noche_activa_el_fin_configurado_manda() -> None:
    alerta = _alerta(rule_id="inactivity", severity="high")
    # 06:00 de Madrid, con la noche acabando a las 07:00.
    m = Montaje(_repositorio(alerta), ahora=datetime(2026, 11, 27, 5, 0, tzinfo=UTC))
    m.servicio = replace(m.servicio, fin_noche=time(7, 0))

    assert m.atender().resultado is Resultado.INACTIVIDAD_NOCTURNA


def test_el_servicio_por_defecto_no_tiene_regla_de_noche_en_el_mvp() -> None:
    alerta = _alerta(rule_id="inactivity", severity="high")
    m = Montaje(_repositorio(alerta), ahora=MADRUGADA)
    m.servicio = replace(m.servicio, noche_p3_activa=False)
    por_defecto = ServicioAlerta(
        repositorio=m.repo,
        canal=m.canal_persona,
        lista_blanca=m.servicio.lista_blanca,
        aviso=m.servicio.aviso,
        reglas=REGLAS,
        protocolos_activos=frozenset({"P2", "P3", "P4"}),
        ahora=lambda: MADRUGADA,
        nuevo_id=lambda: CALL_ID,
    )

    assert por_defecto.noche_p3_activa is False
    assert por_defecto.atender(ALERTA_ID).resultado is Resultado.PROTOCOLO_LLAMADA


def test_con_noche_desactivada_la_inactividad_de_madrugada_llama_a_la_persona() -> None:
    alerta = _alerta(rule_id="inactivity", severity="high")
    m = Montaje(_repositorio(alerta), ahora=MADRUGADA, noche_activa=False)

    desenlace = m.atender()

    assert desenlace.resultado is Resultado.PROTOCOLO_LLAMADA
    assert len(m.canal_persona.llamadas) == 1


def test_con_inicio_de_noche_por_defecto_la_inactividad_a_las_22_se_registra() -> None:
    alerta = _alerta(rule_id="inactivity", severity="high")
    m = Montaje(_repositorio(alerta), ahora=datetime(2026, 11, 27, 21, 0, tzinfo=UTC))

    assert m.atender().resultado is Resultado.INACTIVIDAD_NOCTURNA
