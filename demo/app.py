"""Frontal de demo del callbot (Streamlit). La lógica está en `acciones.py`."""

import os
import time
from typing import Any

import streamlit as st
from acciones import (
    TIPO_AUTOLESION,
    Demo,
    ErrorDemo,
    EstadoLlamada,
    EstadoProtocolo,
    FichaNova,
    Turno,
    cargar_config,
    crear_demo,
    llamada_lanzada,
    protocolo_terminado,
)
from personas import PERSONAS, Persona, fichas_de, persona_por_etiqueta
from protocolos import (
    HITO_AVISO,
    HITO_COMPANIA,
    HITOS,
    Protocolo,
    protocolo_por_hito,
    texto_escalado,
    texto_salida,
)

REFRESCO_S = 3
ENFRIAMIENTO_S = 60
SONDEO_MAXIMO_S = 600
# Hito 1: el flujo de aviso de Connect no guarda el resultado, así que pasado
# este tiempo se deja de sondear y se da la llamada por lanzada.
SONDEO_AVISO_S = 60
# Sin fila de protocolo pasado este tiempo, el despliegue avisa directamente.
ESPERA_MODO_DIRECTO_S = 60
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
AVISO_MODO_DIRECTO = (
    "El despliegue está en modo de aviso directo (ProtocolosActivos vacío)."
)
AVISO_TRANSCRIPCION_PENDIENTE = "La transcripción tarda unos minutos en estar lista."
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
    st.session_state.pop("aviso_visto", None)
    st.session_state["seguimiento"] = None
    st.session_state["terminado"] = False
    if hito == HITO_AVISO:
        resultado = _demo().avisar_urgente(persona, tipo)
        st.session_state["alert_id"] = resultado.alert_id
        _seguir(persona, hito)
        _avisar("success", "Aviso enviado: el familiar va a recibir la llamada.")
        return
    protocolo = protocolo_por_hito(hito)
    if protocolo is not None:
        resultado = _demo().lanzar_protocolo(persona, protocolo.codigo)
        st.session_state["alert_id"] = resultado.alert_id
        _seguir(persona, hito)
        _avisar(
            "success",
            f"Alerta enviada: se va a llamar a {persona.nombre_mayor}.",
        )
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


def _literal(frase: object) -> None:
    """Frase literal de la persona: texto plano, nunca markdown (enlaces, imágenes)."""
    if frase:
        st.text(f"«{frase}»")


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


def _pasado(limite_s: float) -> bool:
    """True si desde que se lanzó el seguimiento han pasado más de `limite_s`."""
    return time.monotonic() - st.session_state["inicio_sondeo"] > limite_s


def _sondeo_caducado(hito: str) -> bool:
    return _pasado(_limite_sondeo(hito))


def _hay_autolesion(senales: list[dict[str, Any]]) -> bool:
    return any(fila.get("kind") == TIPO_AUTOLESION for fila in senales)


def _pintar_turnos(turnos: list[Turno]) -> None:
    """Transcripción por turnos (texto plano, nunca markdown)."""
    for turno in turnos:
        st.text(f"{'Mayor' if turno.es_mayor else 'VITA'}: {turno.texto}")
    if not turnos:
        st.caption("La transcripción está vacía.")


def _transcripcion(ficha: FichaNova, *, listo: bool) -> bool:
    """Desplegable «Transcripción»; False si aún no está en S3."""
    clave = ficha.clave_transcripcion
    turnos = None
    if listo and clave:
        turnos = _demo().transcripcion(clave)
    if turnos is None:
        return False
    with st.expander("Transcripción"):
        _pintar_turnos(turnos)
    return True


def _guardado_nova(
    ficha: FichaNova, senales: list[dict[str, Any]], *, listo: bool
) -> None:
    """Resumen, temas y transcripción de la conversación libre con Nova."""
    if ficha.resumen:
        st.info(ficha.resumen)
    if ficha.explicacion:
        st.caption(ficha.explicacion)
    if ficha.temas:
        st.markdown("**Temas de seguimiento**")
        for tema in ficha.temas:
            st.write(f"- {tema}")
    # Con autolesión la transcripción también llevaría la frase: no se enseña.
    mostrar = not _hay_autolesion(senales) and _demo().transcripcion_disponible
    transcrita = mostrar and _transcripcion(ficha, listo=listo)
    if not ficha.resumen or (mostrar and not transcrita):
        st.info(AVISO_TRANSCRIPCION_PENDIENTE)
        st.button("Refrescar", key="refrescar_nova")


def _guardado(call_id: str, *, terminada: bool = False) -> tuple[int, bool]:
    """Enseña lo guardado en la llamada; devuelve (observaciones, hay resumen)."""
    observaciones = _demo().observaciones(call_id)
    senales = _demo().senales_de_riesgo(call_id)
    ficha = _demo().ficha_nova(call_id)
    resumen = ficha.resumen if ficha else _demo().resumen(call_id)
    sin_frase = ficha is not None and _hay_autolesion(senales)
    izquierda, derecha = st.columns(2)
    with izquierda:
        st.markdown("**Observaciones**")
        for fila in observaciones:
            st.write(f"`{fila.get('indicator_code')}` → {_valor(fila)}")
            if not sin_frase:
                _literal(fila.get("verbatim"))
        if not observaciones:
            st.caption("Todavía nada.")
    with derecha:
        st.markdown("**Señales de riesgo**")
        for fila in senales:
            st.warning(f"Señal de riesgo: {fila.get('kind')}")
            if not sin_frase:
                _literal(fila.get("verbatim"))
        if not senales:
            st.caption("Ninguna.")
    if ficha is not None:
        _guardado_nova(ficha, senales, listo=terminada or bool(resumen))
    elif resumen:
        st.info(resumen)
    return len(observaciones), bool(resumen)


def _guardado_carril(call_id: str) -> None:
    """Observaciones (con la frase literal) y señales de riesgo de la persona."""
    for fila in _demo().observaciones(call_id):
        st.write(f"`{fila.get('indicator_code')}` → {_valor(fila)}")
        _literal(fila.get("verbatim"))
    for fila in _demo().senales_de_riesgo(call_id):
        st.warning(f"Señal de riesgo: {fila.get('kind')}")
        _literal(fila.get("verbatim"))


def _carril_persona(persona: Persona, estado: EstadoProtocolo | None) -> None:
    """Carril «Llamada a {persona}»: estado, respuestas, salida y avisos."""
    st.markdown(f"**Llamada a {persona.nombre_mayor}**")
    if estado is None:
        st.status("Esperando a que se registre la llamada…", state="running")
        return
    etiqueta, situacion = FASES[estado.llamada.fase]
    with st.status(etiqueta, state=situacion, expanded=True):
        _guardado_carril(estado.llamada.call_id)
        st.metric("Salida", texto_salida(estado.proposito, estado.salida))
        st.metric("Aviso decidido", texto_escalado(estado.escalado))
        if estado.validacion_humana:
            st.warning("Validación humana: la hace el familiar.")
        if estado.emergencias:
            st.error(
                "Emergencias recomendadas (112). No se llama: solo queda registrado."
            )
        if estado.llamada.codigo_error:
            st.error(f"Código de error: {estado.llamada.codigo_error}")


def _carril_familiar(persona: Persona, familiar: EstadoLlamada | None) -> bool:
    """Carril «Aviso a {familiar}»; devuelve True si la llamada ya se da por lanzada."""
    st.markdown(f"**Aviso a {persona.nombre_familiar}**")
    if familiar is None:
        st.caption("Todavía no hay aviso al familiar.")
        return False
    visto = st.session_state.setdefault("aviso_visto", time.monotonic())
    lanzada = llamada_lanzada(
        es_aviso=True,
        estado=familiar,
        caducado=time.monotonic() - visto > SONDEO_AVISO_S,
    )
    etiqueta, situacion = LLAMADA_LANZADA if lanzada else FASES[familiar.fase]
    with st.status(etiqueta, state=situacion, expanded=True):
        if lanzada:
            st.caption(AVISO_SIN_RESULTADO)
        if familiar.codigo_error:
            st.error(f"Código de error: {familiar.codigo_error}")
    return lanzada


def _pintar_protocolo(persona: Persona, protocolo: Protocolo) -> bool:
    """Dibuja los dos carriles; devuelve True si ya no hay nada que seguir."""
    alert_id = st.session_state["alert_id"]
    try:
        estado = _demo().estado_protocolo(alert_id)
        madre = estado.llamada.call_id if estado else None
        familiar = _demo().estado_aviso_familiar(alert_id, madre)
        # Sin fila de protocolo al minuto: el despliegue avisa directamente.
        directo = estado is None and _pasado(ESPERA_MODO_DIRECTO_S)
        if directo:
            st.warning(AVISO_MODO_DIRECTO)
        izquierda, derecha = st.columns(2)
        with izquierda:
            _carril_persona(persona, estado)
        with derecha:
            lanzada = _carril_familiar(persona, familiar)
    except ErrorDemo as error:
        st.error(str(error))
        return False
    if estado is None:
        return directo and lanzada
    return protocolo_terminado(estado, lanzada)


def _pintar_estado() -> bool:
    """Dibuja el estado de la llamada; devuelve True si ya no hay nada que seguir."""
    etiqueta, hito = st.session_state["seguimiento"]
    persona = persona_por_etiqueta(etiqueta)
    protocolo = protocolo_por_hito(hito)
    if protocolo is not None:
        return _pintar_protocolo(persona, protocolo)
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
                observaciones, hay_resumen = _guardado(
                    estado.call_id, terminada=estado.fase in FASES_FINALES
                )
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
    hito = derecha.selectbox("Hito", list(HITOS))
    persona = persona_por_etiqueta(etiqueta)
    _pintar_fichas(persona)
    st.caption(HITOS[hito])
    tipo = "sos"
    if hito == HITO_AVISO:
        eleccion = st.radio("¿Qué ha pasado?", list(TIPOS), horizontal=True)
        tipo = TIPOS[eleccion]
        st.caption(
            f"Se avisará a {persona.nombre_familiar}, "
            f"familiar de {persona.nombre_mayor}."
        )
    elif protocolo_por_hito(hito) is not None:
        st.caption(
            f"Se llamará a {persona.nombre_mayor} y, si hace falta, se avisará a "
            f"{persona.nombre_familiar}."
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
