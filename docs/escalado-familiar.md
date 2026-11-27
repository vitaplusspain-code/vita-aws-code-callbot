# Escalado al familiar

Implementa el puerto `Escalador` de `core/fin_llamada.py` en `core/escalar.py` (`ServicioEscalado`) con el adaptador `adapters/aurora_escalado.py`. Lo usa `handlers/fin_llamada.py` (disparador E2) y lo usará la conversación (E1, bloque C) llamando a `ServicioEscalado.escalar` o `procesar`.

## Pasos

1. **Reclamación atómica:** `UPDATE ... SET escalated_at = now(), escalation = :nivel ... AND escalated_at IS NULL RETURNING ...`. Sin filas, alguien ya escaló.
2. Persona, consentimiento `alert_calls`, contacto de prioridad 1 y lista blanca (como `core/avisar.py`).
3. Reserva de la fila `alert_notice` con `parent_call_id` y el intento siguiente.
4. Llamada con el flujo de aviso y el texto de `FRASES_ESCALADO` (clave `codigo_texto_familiar`, o `<p2|p3|p4>_<codigo_salida>` si falta).

## Fallos

- Antes de llamar: se suelta la reclamación y se relanza.
- Al llamar: fila `failed`, se suelta la reclamación y se relanza; el reintento usa el intento siguiente (máximo 3).
- Llamada hecha pero contacto sin guardar: no se suelta nada; resultado `llamada_sin_registro`.
- Descartes (sin consentimiento, contacto o lista blanca; ya avisada): la reclamación se queda.
- Solo se escalan los propósitos de protocolo. Un check-in o un `alert_notice` devuelven `no_aplica`. Las filas con `error_code = 'inactividad_nocturna'` (solo registro) no se reclaman ni salen como pendientes.

## Interruptor

`LLAMADAS_ACTIVAS` distinto de `true`: `EscaladorDesactivado` (log `escalado_desactivado`).

## Sin verificar contra Aurora

`UPDATE ... RETURNING` por la Data API con `formatRecordsAs=JSON` y el tipo de `count(*)` en el JSON se han simulado con Stubber; hay que confirmarlos en la primera prueba real.
