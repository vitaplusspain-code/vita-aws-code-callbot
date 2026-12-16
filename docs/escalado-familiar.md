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

## Check-in de Nova (sin alerta)

Un check-in de Nova puede escalar con `ServicioEscalado.escalar_checkin(call_id, motivo, *, desde_fin_llamada=False) -> ResultadoEscalado`. La usan la Lambda de herramientas (E1, durante la llamada) y la extracción (E2, tras colgar, con `desde_fin_llamada=True`).

- **El código decide, el modelo informa.** `motivo` es uno de `MotivoCheckin` (`riesgo`, `ayuda`, `caida`, `malestar`); cualquier otro valor devuelve `motivo_no_valido` sin tocar la base ni llamar. El nivel sale de `MOTIVOS_CHECKIN` (`riesgo` y `caida` urgentes) y el texto de `FRASES_ESCALADO["p7_<motivo>"]`.
- `call_id` sale de la base (por `connect_contact_id`), nunca de los argumentos del modelo.
- Reutiliza la reclamación atómica, la caducidad y retoma de E2, la lista blanca, el consentimiento `alert_calls` y los intentos (máx. 3), con `checkin=True` en el repositorio (`purpose = 'checkin'`).
- La fila hija es un `alert_notice` sin `alert_id`, regla ni severidad, con `parent_call_id`. Exige la migración **0016** del repo de infra; el índice único `(parent_call_id, alert_contact_id, attempt)` impide dos avisos por la misma llamada y intento.
- `escalar(Escalada)` con un `checkin` sigue siendo `no_aplica` (el guion P7 no escala).
- **Ventana (la aplica el SQL de la reclamación):** E1 solo reclama una llamada aún en curso (`ended_at IS NULL`) y de menos de `VENTANA_CHECKIN_S` (6 h); E2 solo una que terminó hace menos de 6 h (la transcripción llega tarde). Fuera de ella no se escala (`ya_escalada`).

### Limitaciones conocidas

- Si E1 avisó con un motivo no urgente y E2 detecta después uno urgente, no se vuelve a avisar (la reclamación ya está hecha), como en los protocolos.
- Los motivos se refieren a lo que pasa ahora, no a hechos pasados: la extracción no debe escalar por algo que la persona cuenta como ya ocurrido.
