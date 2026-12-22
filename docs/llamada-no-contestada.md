# Llamada no contestada (fin de llamada)

Estado: implementado y con tests. **Se activa con el parámetro `FinLlamadaActiva`** de `template-frankfurt.yaml`, que por defecto es `false`. Con `false` no se crea ningún recurso de esta función. El repo no indica el valor desplegado en cada entorno.

## Problema

Si la persona no coge el teléfono, o cuelga sin hablar, la conversación nunca empieza y nadie cierra la fila de la llamada (`outcome`, `ended_at`). Los protocolos de caída, inactividad y salida de zona necesitan saberlo: si no responde, hay que avisar a la familia.

## Evento elegido

`Connect Customer Contact Event` (antes `Amazon Connect Contact Event`) de EventBridge, con `detail.eventType = DISCONNECTED`. Es regional: lo publica la región de la instancia (Frankfurt). Campos que usamos: `contactId`, `instanceArn`, `channel`, `initiationMethod`, `connectedToSystemTimestamp`, `disconnectTimestamp` y, si viene, `disconnectReason`.

- `StartOutboundVoiceContact` da `initiationMethod = API` (`OUTBOUND` es el de un agente). El código acepta ambos.
- Según la documentación, en llamadas salientes `DISCONNECTED` cubre el intento fallido, el conectado sin descolgar y el tono SIT.
- `connectedToSystemTimestamp`: para `API` y `OUTBOUND` es «cuando el extremo del cliente responde». Separa «no contestó» de «contestó».
- `disconnectReason` está documentado en el evento solo para campañas salientes. Los motivos de voz (`TELECOM_BUSY`, `TELECOM_UNANSWERED`…) están en el registro del contacto y en `DescribeContact`. Si viene en el evento, se usa.
- `customerVoiceActivity` mide el saludo del cliente y no se usa: no distingue «habló» de «contestó y colgó».

## Mapeo a `outcome`

1. Si `disconnectReason` viene y es de red, manda: `TELECOM_BUSY` es `busy`; `TELECOM_UNANSWERED`, `TELECOM_TIMEOUT` y `TELECOM_ORIGINATOR_CANCEL` son `no_answer`; `TELECOM_NUMBER_INVALID`, `TELECOM_POTENTIAL_BLOCKING`, `TELECOM_PROBLEM`, `OUTBOUND_*` y `EXPIRED` son `failed`.
2. Si no, con `connectedToSystemTimestamp` es `answered`; sin él, `no_answer`.
3. Sin motivo en el evento, un ocupado se guarda como `no_answer` (se escala igual).

Propósitos de llamada admitidos: `checkin`, `alert_notice` y los cuatro de protocolo (`protocol_fall`, `protocol_inactivity`, `protocol_geofence`, `protocol_watch`). Un propósito desconocido no se cierra: se ignora el evento con un aviso en el log. Requiere la migración `0015`.

«Contestó y colgó sin hablar»: Connect lo da por `answered`. En las llamadas a la persona mayor se detecta porque `answered_at` sigue vacío (la conversación lo marca en su primer turno). En los avisos a familiares nadie escribe `answered_at`, así que allí no sirve como señal.

## Idempotencia

`SELECT` de la llamada con `connect_contact_id = :c AND ended_at IS NULL` y después `UPDATE ... WHERE id = :call_id AND connect_contact_id = :c AND ended_at IS NULL`. Solo escribe `ended_at` y `outcome`.

- Una llamada que cerró la conversación (`answered`) o el lanzador (`failed`) no se pisa.
- Si la conversación cierra entre el `SELECT` y el `UPDATE`, este no toca ninguna fila y no se escala.
- Cerrar y escalar van separados. Si el escalado falla después de cerrar, la Lambda relanza el error y Lambda reintenta. En el reintento se busca la llamada ya cerrada con el escalado pendiente (`escalated_at IS NULL`) y se vuelve a evaluar. No se cubren los `alert_notice`.
- Los contactos ajenos (otras llamadas de la instancia) no cambian nada.

## Escalado

La Lambda usa el puerto `Escalador` de `core/fin_llamada.py`, que construye `handlers/escalado.py`:

- Con `LlamadasActivas=true`, `ServicioEscalado` llama al familiar (ver [escalado al familiar](escalado-familiar.md)).
- Con cualquier otro valor, `EscaladorDesactivado` solo lo anota en el log (`escalado_desactivado`).

Solo las llamadas de protocolo generan un aviso. Si no hubo conversación, el nivel es urgente (`family_urgent`, código `no_response`). Un check-in sin contestar se cierra, pero no llama a la familia. Un aviso a familiar sin contestar tampoco genera otro.

La Lambda exige `CONNECT_INSTANCE_ARN` y descarta los eventos de otra instancia. Los eventos ocurridos con la función apagada no se procesan después.

## Dónde vive

- Regla de EventBridge y Lambda `vita-dev-callbot-fin-llamada`, en Frankfurt (`template-frankfurt.yaml`). Escribe en Aurora (Irlanda) por Data API.
- Los recursos solo se crean con `ConnectInstanceId` relleno y `FinLlamadaActiva=true`.
- La regla reintenta la entrega 3 veces durante 1 hora. Lo que no se entrega queda en la cola `vita-dev-callbot-fin-llamada-dlq` (14 días).
- Código: `core/fin_llamada.py`, `adapters/aurora_fin_llamada.py`, `handlers/fin_llamada.py`; eventos de ejemplo en `events/fin-llamada-*.json`.
- Activación paso a paso: apartado 12 de `docs/DESPLIEGUE.md` del repo de infra.

## Riesgos y límites

- **No confirmado en la documentación de AWS:** que el `DISCONNECTED` de una llamada `API` sin descolgar llegue sin `connectedToSystemTimestamp`. Hay que comprobarlo con una llamada real que no se coja.
- Buzón de voz: contesta una máquina y sale `answered`. La detección de contestador está documentada solo para campañas.
- Sin motivo en el evento, `busy` y `failed` se confunden con `no_answer`. `DescribeContact` lo resolvería, con un permiso `connect:DescribeContact` más.
- Los eventos llegan «al menos una vez»: pueden duplicarse. Lo cubre la idempotencia.
- Si el evento llega antes de que el lanzador guarde `connect_contact_id`, no encuentra la fila y se pierde. Los reintentos no lo cubren, porque la Lambda responde bien.
- Si fallan también los reintentos de la función, el evento se descarta: la cola solo recoge fallos de entrega.
- Privacidad: el evento no se registra; los logs llevan solo el estado.

## Permisos necesarios

Antes de poner `FinLlamadaActiva=true`, el administrador de AWS de VitaPlus debe confirmar estos permisos en eu-central-1:

- Para desplegar: `events:PutRule`, `PutTargets`, `DeleteRule`, `RemoveTargets`, `DescribeRule` y `TagResource` sobre `rule/vita-dev-callbot-*`.
- Para desplegar: `lambda:AddPermission` y `RemovePermission` sobre `vita-dev-callbot-fin-llamada`, y crear o borrar la función y su grupo de logs.
- Para desplegar: `sqs:CreateQueue`, `SetQueueAttributes`, `TagQueue`, `DeleteQueue` y `GetQueueAttributes` sobre `vita-dev-callbot-*`.
- Para el rol común `vita-dev-callbot-lambda`: Data API (`rds-data`) sobre el clúster de Irlanda y `UPDATE (ended_at, outcome)` en `callbot_call`.

## Fuentes

- Contact events: https://docs.aws.amazon.com/connect/latest/adminguide/contact-events.html
- Contact record (`DisconnectReason`, `ConnectedToSystemTimestamp`): https://docs.aws.amazon.com/connect/latest/adminguide/ctr-data-model.html
- DescribeContact: https://docs.aws.amazon.com/connect/latest/APIReference/API_DescribeContact.html
- Contact (API): https://docs.aws.amazon.com/connect/latest/APIReference/API_Contact.html
