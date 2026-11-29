"""Pantalla de las llamadas `nova-v1`: ficha y transcripción.

Recibe `st` como parámetro para probarse sin Streamlit. Lo que genera el modelo
(resumen, explicación, temas) y la transcripción se pintan solo con `st.text`:
nunca como markdown, para que no se interpreten enlaces ni imágenes.
"""

from typing import Any

from acciones import Demo, FichaNova, Turno

MAX_TURNOS = 200
CLAVE_CACHE = "transcripciones"
AVISO_TRANSCRIPCION_PENDIENTE = "La transcripción tarda unos minutos en estar lista."


def _turnos_en_cache(st: Any, demo: Demo, clave: str) -> list[Turno] | None:
    """Transcripción ya leída (por clave) o leída ahora; None si no está en S3."""
    cache = st.session_state.setdefault(CLAVE_CACHE, {})
    if clave not in cache:
        turnos = demo.transcripcion(clave)
        if turnos is None:
            return None
        cache[clave] = turnos
    return cache[clave]


def pintar_turnos(st: Any, turnos: list[Turno]) -> None:
    """Como mucho `MAX_TURNOS` turnos por turnos (Mayor / VITA), en texto plano."""
    for turno in turnos[:MAX_TURNOS]:
        st.text(f"{'Mayor' if turno.es_mayor else 'VITA'}: {turno.texto}")
    if len(turnos) > MAX_TURNOS:
        st.caption(f"Se enseñan los primeros {MAX_TURNOS} de {len(turnos)} turnos.")
    if not turnos:
        st.caption("La transcripción está vacía.")


def _transcripcion(st: Any, demo: Demo, ficha: FichaNova, *, listo: bool) -> bool:
    """Desplegable «Transcripción»; False si aún no se puede enseñar."""
    clave = ficha.clave_transcripcion
    if not (listo and clave):
        return False
    turnos = _turnos_en_cache(st, demo, clave)
    if turnos is None:
        return False
    with st.expander("Transcripción"):
        pintar_turnos(st, turnos)
    return True


def pintar_ficha(st: Any, demo: Demo, ficha: FichaNova, *, listo: bool) -> None:
    """Resumen, temas y transcripción; con autolesión, sin transcripción."""
    if ficha.resumen:
        st.text(ficha.resumen)
    if ficha.explicacion:
        st.text(ficha.explicacion)
    if ficha.temas:
        st.markdown("**Temas de seguimiento**")
        for tema in ficha.temas:
            st.text(f"- {tema}")
    # La transcripción llevaría la frase de autolesión: no se enseña.
    mostrar = not ficha.autolesion and demo.transcripcion_disponible
    transcrita = mostrar and _transcripcion(st, demo, ficha, listo=listo)
    if not ficha.resumen or (mostrar and not transcrita):
        st.info(AVISO_TRANSCRIPCION_PENDIENTE)
        st.button("Refrescar", key="refrescar_nova")
