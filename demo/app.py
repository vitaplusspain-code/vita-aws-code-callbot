"""Frontal de demo del callbot (Streamlit). La lógica está en `acciones.py`."""

import os
import time
from typing import Any

import streamlit as st
from acciones import (
    Demo,
    ErrorDemo,
    EstadoLlamada,
    cargar_config,
    crear_demo,
    llamada_lanzada,
)
from personas import PERSONAS, Persona, fichas_de, persona_por_etiqueta

REFRESCO_S = 3
ENFRIAMIENTO_S = 60
SONDEO_MAXIMO_S = 600
# Hito 1: el flujo de aviso de Connect no guarda el resultado, así que pasado
# este tiempo se deja de sondear y se da la llamada por lanzada.
SONDEO_AVISO_S = 60
HITO_AVISO = "Hito 1 · Aviso urgente al familiar"
HITO_COMPANIA = "Hito 2 · Llamada de compañía"
EXPLICACION = {
    HITO_AVISO: "El reloj detecta un SOS o una caída y llamamos al familiar "
    "para contárselo.",
    HITO_COMPANIA: "Llamamos a la persona mayor, charla con ella y guardamos "
    "cómo está.",
}
TIPOS = {"SOS": "sos", "Caída": "fall"}
FASES = {
    "marcando": ("Marcando…", "running"),
    "en_curso": ("Llamada en curso", "running"),
    "terminada": ("Llamada terminada", "complete"),
    "sin_respuesta": ("Nadie ha contestado", "error"),
    "fallida": ("La llamada ha fallado", "error"),
    "sin_cerrar": ("Sin resultado registrado", "error"),
}
FASES_FINALES = ("terminada", "sin_respuesta", "fallida", "sin_cerrar")
LLAMADA_LANZADA = ("Llamada realizada", "complete")
# No se dice «con éxito»: el flujo de aviso aún no guarda si contestó o pulsó 1.
AVISO_SIN_RESULTADO = (
    "El teléfono del familiar ha sonado. Si contestó y pulsó 1 se verá aquí "
    "en una próxima versión."
)


@st.cache_resource
def _demo() -> Demo:
    return crear_demo(cargar_config(os.environ))


def _lanzar(persona: Persona, hito: str, tipo: str) -> None:
    """Pulsa «Llamar»: lanza el hito y guarda en sesión lo que hay que seguir."""
    st.session_state.pop("alert_id", None)
    st.session_state["seguimiento"] = None
    st.session_state["terminado"] = False
    if hito == HITO_AVISO:
        resultado = _demo().avisar_urgente(persona, tipo)
        st.session_state["alert_id"] = resultado.alert_id
        _seguir(persona, hito)
        _avisar("success", "Aviso enviado: el familiar va a recibir la llamada.")
        return
    resultado = _demo().llamar_compania(persona)
    if resultado.lanzada:
        _seguir(persona, hito)
        _avisar("success", resultado.mensaje)
    else:
        _avisar("warning" if resultado.fuera_de_franja else "error", resultado.mensaje)


def _avisar(nivel: str, texto: str) -> None:
    """Guarda el mensaje del resultado para enseñarlo tras recargar la pantalla."""
    st.session_state["mensaje"] = (nivel, texto)


def _seguir(persona: Persona, hito: str) -> None:
    st.session_state["seguimiento"] = (persona.etiqueta, hito)
    st.session_state["inicio_sondeo"] = time.monotonic()


def _valor(fila: dict[str, Any]) -> object:
    """Primer valor presente de la observación (el 0 también cuenta)."""
    for clave in ("value_code", "value_number", "value_text"):
        if fila.get(clave) is not None:
            return fila[clave]
    return ""


def _metricas(
    estado: EstadoLlamada, hito: str, observaciones: int, etiqueta_fase: str
) -> None:
    """Estado; duración y «Datos guardados» solo en el hito 2 (el 1 no registra)."""
    if hito == HITO_AVISO:
        st.metric("Estado", etiqueta_fase)
        return
    columnas = st.columns(3)
    columnas[0].metric("Estado", etiqueta_fase)
    duracion = f"{estado.duracion_s} s" if estado.duracion_s is not None else "—"
    columnas[1].metric("Duración", duracion)
    columnas[2].metric("Datos guardados", observaciones)


def _limite_sondeo(hito: str) -> int:
    return SONDEO_AVISO_S if hito == HITO_AVISO else SONDEO_MAXIMO_S


def _sondeo_caducado(hito: str) -> bool:
    return time.monotonic() - st.session_state["inicio_sondeo"] > _limite_sondeo(hito)


def _guardado(call_id: str) -> tuple[int, bool]:
    """Enseña lo guardado en la llamada; devuelve (observaciones, hay resumen)."""
    observaciones = _demo().observaciones(call_id)
    senales = _demo().senales_de_riesgo(call_id)
    resumen = _demo().resumen(call_id)
    izquierda, derecha = st.columns(2)
    with izquierda:
        st.markdown("**Observaciones**")
        for fila in observaciones:
            st.write(f"`{fila.get('indicator_code')}` → {_valor(fila)}")
            if fila.get("verbatim"):
                st.caption(f"«{fila['verbatim']}»")
        if not observaciones:
            st.caption("Todavía nada.")
    with derecha:
        st.markdown("**Señales de riesgo**")
        for fila in senales:
            st.warning(f"{fila.get('kind')}: «{fila.get('verbatim')}»")
        if not senales:
            st.caption("Ninguna.")
    if resumen:
        st.info(resumen)
    return len(observaciones), bool(resumen)


def _pintar_estado() -> bool:
    """Dibuja el estado de la llamada; devuelve True si ya no hay nada que seguir."""
    etiqueta, hito = st.session_state["seguimiento"]
    persona = persona_por_etiqueta(etiqueta)
    try:
        estado = _demo().estado_llamada(
            persona, alert_id=st.session_state.get("alert_id")
        )
        # Hito 1: sin resultado registrado, pasado el plazo se da por lanzada.
        lanzada = llamada_lanzada(
            es_aviso=hito == HITO_AVISO,
            estado=estado,
            caducado=_sondeo_caducado(hito),
        )
        if estado is None and not lanzada:
            st.status("Esperando a que se registre la llamada…", state="running")
            return False
        if estado is None:
            with st.status(LLAMADA_LANZADA[0], state=LLAMADA_LANZADA[1]):
                st.caption(AVISO_SIN_RESULTADO)
            return True
        etiqueta_fase, situacion = LLAMADA_LANZADA if lanzada else FASES[estado.fase]
        with st.status(etiqueta_fase, state=situacion, expanded=True):
            observaciones, hay_resumen = 0, True
            if hito == HITO_COMPANIA:
                observaciones, hay_resumen = _guardado(estado.call_id)
            _metricas(estado, hito, observaciones, etiqueta_fase)
            if lanzada:
                st.caption(AVISO_SIN_RESULTADO)
            if estado.codigo_error:
                st.error(f"Código de error: {estado.codigo_error}")
    except ErrorDemo as error:
        st.error(str(error))
        return False
    return lanzada or (estado.fase in FASES_FINALES and hay_resumen)


def _sondeo(*, vivo: bool) -> None:
    """Pinta el estado; al terminar (o al caducar el plazo del hito) para."""
    if not st.session_state.get("seguimiento"):
        return
    final = _pintar_estado()
    caducado = _sondeo_caducado(st.session_state["seguimiento"][1])
    if vivo and (final or caducado):
        st.session_state["terminado"] = True
        st.rerun()


@st.fragment(run_every=REFRESCO_S)
def _estado_vivo() -> None:
    _sondeo(vivo=True)


@st.fragment
def _estado_final() -> None:
    _sondeo(vivo=False)


@st.fragment(run_every=5)
def _vigilar_enfriamiento() -> None:
    """Cuando acaba el enfriamiento, reabre la pantalla para activar el botón."""
    if time.time() >= st.session_state.get("bloqueado_hasta", 0):
        st.rerun()


def _pintar_fichas(persona: Persona) -> None:
    """Dos fichas lado a lado: la persona mayor y su familiar."""
    for columna, ficha in zip(st.columns(2), fichas_de(persona), strict=True):
        with columna, st.container(border=True):
            # Nombre encima del icono. Todo sale de `fichas_de` (textos fijos).
            st.markdown(
                "<div style='text-align:center'>"
                f"<div style='font-size:1.4rem;font-weight:700'>{ficha.nombre}</div>"
                f"<div style='font-size:4rem'>{ficha.icono}</div></div>",
                unsafe_allow_html=True,
            )
            st.caption(ficha.papel)


def main() -> None:
    """Pantalla única de la demo."""
    st.set_page_config(page_title="Callbot VitaPlus · Demo", page_icon="📞")
    st.title("📞 Callbot VitaPlus · Demo")
    st.warning("Demo con datos inventados. Solo se llama a los móviles de la demo.")
    try:
        _demo()
    except ErrorDemo as error:
        st.error(str(error))
        st.stop()
    izquierda, derecha = st.columns(2)
    etiqueta = izquierda.selectbox("¿A quién llamamos?", [p.etiqueta for p in PERSONAS])
    hito = derecha.selectbox("Hito", list(EXPLICACION))
    persona = persona_por_etiqueta(etiqueta)
    _pintar_fichas(persona)
    st.caption(EXPLICACION[hito])
    tipo = "sos"
    if hito == HITO_AVISO:
        eleccion = st.radio("¿Qué ha pasado?", list(TIPOS), horizontal=True)
        tipo = TIPOS[eleccion]
        st.caption(
            f"Se avisará a {persona.nombre_familiar}, "
            f"familiar de {persona.nombre_mayor}."
        )
    else:
        st.caption(f"Hablará con {persona.nombre_mayor}.")
    st.caption(
        "Quien conteste no debe dar datos reales: la demo usa personas inventadas."
    )
    bloqueado = time.time() < st.session_state.get("bloqueado_hasta", 0)
    if st.button("Llamar", type="primary", disabled=bloqueado):
        # Bloqueado durante la acción y ENFRIAMIENTO_S después.
        st.session_state["bloqueado_hasta"] = time.time() + 2 * ENFRIAMIENTO_S
        try:
            with st.spinner("Lanzando…"):
                _lanzar(persona, hito, tipo)
        except ErrorDemo as error:
            _avisar("error", str(error))
        st.session_state["bloqueado_hasta"] = time.time() + ENFRIAMIENTO_S
        st.rerun()  # redibuja el botón ya deshabilitado
    if "mensaje" in st.session_state:
        nivel, texto = st.session_state["mensaje"]
        getattr(st, nivel)(texto)
    if bloqueado:
        st.caption("Espera un minuto antes de volver a llamar.")
        _vigilar_enfriamiento()
    if st.session_state.get("terminado"):
        _estado_final()
    else:
        _estado_vivo()


main()
