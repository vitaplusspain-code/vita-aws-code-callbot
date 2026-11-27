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

## E2: qué escala y reclamación viva o huérfana

- Con `protocol_exit` guardado, E2 lee del catálogo (`core/protocolos/`) el nivel y la clave del texto de esa salida (si escala `none`, no escala). Sin salida: `family_urgent` y `no_response`. Una salida que el catálogo no conoce se trata como urgente (log `fin_llamada_salida_desconocida`, sin datos). Así, si E1 falló o se difirió, el aviso no se pierde; si E1 sí escaló, la reclamación evita el doble aviso.
- Si la reclamación es rechazada, E2 comprueba si el aviso ya salió (fila hija `alert_notice` con `connect_contact_id` y sin `failed`): entonces termina bien. Si no salió y la reclamación tiene menos de `CADUCIDAD_RECLAMACION_S` (60 s), lanza `EscaladoEnCurso` y Lambda reintenta (2 veces, ~1 y ~2 min). Si es más vieja, la retoma con un `UPDATE` atómico (`SQL_RETOMAR`) y escala. E1 nunca retoma.
- Una reserva `alert_notice` sin contacto ni resultado y de más de 60 s cuenta como fallida al contar intentos (el tope de 3 se mantiene).
- `escalation` solo lo escribe la reclamación, junto con `escalated_at` (la restricción `callbot_call_escalated_at_check` de la 0015 lo exige); la salida del protocolo guarda `protocol_exit` y las banderas, no `escalation`.

## Interruptor

`LLAMADAS_ACTIVAS` distinto de `true`: `EscaladorDesactivado` (log `escalado_desactivado`).

## Sin verificar contra Aurora

`UPDATE ... RETURNING` por la Data API con `formatRecordsAs=JSON` y el tipo de `count(*)` en el JSON se han simulado con Stubber; hay que confirmarlos en la primera prueba real.
