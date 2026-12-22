# Escalado al familiar

Cuando una llamada a la persona mayor lo requiere, el callbot llama a su familiar de prioridad 1. La lógica está en `core/escalar.py` (`ServicioEscalado`), con el adaptador `adapters/aurora_escalado.py`.

## Términos

| Término | Significado |
|---|---|
| Protocolo | Llamada a la persona por una alerta: P2 (caída), P3 (inactividad), P4 (salida de zona) |
| E1 | Escalado desde la propia conversación, en su turno final |
| E2 | Escalado al recibir el fin de llamada (ver [llamada no contestada](llamada-no-contestada.md)); recoge lo que E1 no hizo |
| Reclamación | Marca atómica en la llamada (`escalated_at`) para avisar una sola vez |
| P7 | Guion fijo del check-in diario |

## Quién lo usa

| Origen | Lambda | Cuándo |
|---|---|---|
| Protocolo, E1 | `vita-dev-callbot-conversacion` | La conversación acaba en una salida que avisa |
| Protocolo, E2 | `vita-dev-callbot-fin-llamada` | No hubo respuesta, o E1 no llegó a avisar. Requiere `FinLlamadaActiva=true` |
| Check-in con Nova | `vita-dev-callbot-nova-escalado` | La persona cuenta algo grave durante la conversación |

## Pasos

1. **Reclamación atómica:** `UPDATE ... SET escalated_at = now(), escalation = :nivel ... AND escalated_at IS NULL RETURNING ...`. Sin filas, alguien ya escaló.
2. Persona, consentimiento `alert_calls`, contacto de prioridad 1 y lista blanca.
3. Reserva de la fila `alert_notice`, hija de la llamada (`parent_call_id`), con el número de intento.
4. Llamada con el flujo de aviso y el texto de `FRASES_ESCALADO` (`core/motivos.py`).

## Fallos

- Antes de llamar: se suelta la reclamación y se relanza el error.
- Al llamar: fila `failed`, se suelta la reclamación y se relanza. El reintento usa el intento siguiente (máximo 3).
- Llamada hecha, pero contacto sin guardar: no se suelta nada (`llamada_sin_registro`).
- Sin consentimiento, sin contacto, fuera de la lista blanca o ya avisada: la reclamación se queda.

## Protocolos: qué escala

- Solo se escalan los propósitos de protocolo. Un check-in del guion (P7) o un `alert_notice` devuelven `no_aplica`.
- Las filas con `error_code = 'inactividad_nocturna'` (solo registro) no se reclaman.
- Con salida guardada (`protocol_exit`), E2 toma del catálogo (`core/protocolos/`) el nivel y el texto. Si esa salida no escala, no llama. Sin salida: urgente y `no_response`. Una salida desconocida se trata como urgente.
- Si la reclamación se rechaza, E2 comprueba si el aviso ya salió. Si no salió y la reclamación tiene menos de 60 s (`CADUCIDAD_RECLAMACION_S`), lanza `EscaladoEnCurso` y Lambda reintenta. Si es más antigua, la retoma con un `UPDATE` atómico. E1 nunca retoma.
- Una reserva sin contacto ni resultado de más de 60 s cuenta como intento fallido.

## Check-in con Nova (sin alerta)

Un check-in con Nova puede escalar con `ServicioEscalado.escalar_checkin(call_id, motivo)`. Durante la llamada, `vita-dev-callbot-nova-herramientas` encola la emergencia y `vita-dev-callbot-nova-escalado` la ejecuta en segundo plano.

- **El código decide, el modelo informa.** `motivo` es `riesgo`, `ayuda`, `caida` o `malestar` (`riesgo` y `caida` son urgentes). Otro valor no toca la base ni llama.
- `call_id` sale de la base a partir del contacto, nunca de los argumentos del modelo.
- Usa la misma reclamación, lista blanca, consentimiento e intentos.
- La fila hija es un `alert_notice` sin alerta. Requiere la migración `0016` del repo de infra.
- **Ventana:** se reclama una llamada en curso y de menos de 6 horas. Si ya terminó, solo dentro de las 6 horas siguientes.

La extracción posterior (`vita-dev-callbot-nova-extraccion`) no escala: si detecta riesgo en la transcripción, lo registra en `callbot_risk_signal` y en el log.

## Interruptor

Solo se llama con `LlamadasActivas=true`, en cada plantilla (`template-frankfurt.yaml` y `template-nova.yaml`). Si no, se anota en el log (`escalado_desactivado`).

## Estado de las pruebas

La emergencia durante un check-in con Nova, con llamada al familiar, se probó en desarrollo el 16/12/2026. Los caminos E2 y de reintento están cubiertos con tests y AWS simulado.

## Limitaciones conocidas

- Si se avisó por un motivo no urgente y después aparece uno urgente en la misma llamada, no se vuelve a avisar.
- Los motivos se refieren a lo que pasa ahora, no a hechos pasados que la persona cuente.
