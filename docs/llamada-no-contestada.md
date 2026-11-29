# Llamada no contestada (fin de llamada)

Estado: implementado y probado en local; **sin desplegar. Después de la demo.**

## Problema

Nadie escribe `outcome = 'no_answer'` / `'busy'` ni `ended_at` cuando la persona no coge el teléfono o cuelga sin hablar. Los protocolos de VitaPlus (caída, inactividad, geocerca) piden «no responde → escalado urgente al familiar», así que hay que saber cuándo una llamada saliente acabó sin conversación.

## Evento elegido

`Connect Customer Contact Event` (antes `Amazon Connect Contact Event`) de EventBridge, `detail.eventType = DISCONNECTED`. Es regional: lo publica la región de la instancia (Frankfurt). Campos que usamos: `contactId`, `channel`, `initiationMethod`, `connectedToSystemTimestamp`, `disconnectTimestamp` y, si viene, `disconnectReason`.

- `StartOutboundVoiceContact` da `initiationMethod = API` (no `OUTBOUND`, que es el CCP de un agente). El código acepta ambos.
- Según la doc, en llamadas salientes el `DISCONNECTED` cubre: intento fallido, intento conectado pero sin descolgar, o tono SIT.
- `connectedToSystemTimestamp`: para `API`/`OUTBOUND` es «cuando el extremo del cliente responde». Es la señal que separa «no contestó» de «contestó».
- `disconnectReason` está documentado en el evento solo para campañas salientes. Los motivos de voz (`TELECOM_BUSY`, `TELECOM_UNANSWERED`...) están en el registro del contacto y en `DescribeContact`, no en el evento. Se tolera que venga y se usa si está.
- `customerVoiceActivity` mide el saludo del cliente (inicio y fin). No se usa: no distingue «habló» de «contestó y colgó».

## Mapeo a `outcome`

1. Si `disconnectReason` viene y es de red, manda: `TELECOM_BUSY` a `busy`; `TELECOM_UNANSWERED`, `TELECOM_TIMEOUT`, `TELECOM_ORIGINATOR_CANCEL` a `no_answer`; `TELECOM_NUMBER_INVALID`, `TELECOM_POTENTIAL_BLOCKING`, `TELECOM_PROBLEM`, `OUTBOUND_*`, `EXPIRED` a `failed`.
2. Si no, con `connectedToSystemTimestamp` a `answered`; sin él a `no_answer`.
3. `busy` y `failed` por red solo se distinguen si el evento trae el motivo. Sin él, un ocupado se guarda como `no_answer` (se escala igual).

Propósitos: se admiten `checkin`, `alert_notice` y los cuatro de protocolo de la migración 0015 (`protocol_fall`, `protocol_inactivity`, `protocol_geofence`, `protocol_watch`). Un propósito desconocido no se cierra: el evento se ignora con un warning (sin relanzar, para no reintentar en bucle). La rama se despliega **después de la 0015**: la consulta lee `protocol_exit` y `escalated_at`.

«Contestó y colgó sin hablar»: Connect lo da por `answered`. Para el check-in el callbot lo detecta aparte: `answered_at` sigue `NULL` (la conversación lo marca en su primer turno guardado). Se escala igualmente (`sin_conversacion = true`). En los avisos a familiares nadie escribe `answered_at`, así que allí no vale como señal y `answered` no escala.

## Idempotencia

`SELECT` de la llamada con `connect_contact_id = :c AND ended_at IS NULL` y después `UPDATE ... WHERE id = :call_id AND connect_contact_id = :c AND ended_at IS NULL`. Solo escribe `ended_at` (la fecha del evento, o `now()`) y `outcome`.

- Una llamada que cerró la conversación (`answered`) o el lanzador (`failed`) no se pisa.
- Carrera con la conversación: si ella cierra entre el `SELECT` y el `UPDATE`, el `UPDATE` toca 0 filas y no se escala.
- Reintento tras fallo de la base: repite las dos sentencias sin daño.
- Cerrar y escalar van separados. Si el escalador falla tras cerrar, la Lambda relanza, EventBridge reenvía el evento, `cerrar` ya no cambia nada y entonces se consulta `pendiente_escalado`: llamada ya cerrada de ese contacto, de protocolo o check-in, con `escalated_at IS NULL`, y se vuelve a evaluar el escalado (estado `reescalada`). No se cubren los `alert_notice`.
- Contactos que no son nuestros (otras llamadas de la instancia): 0 filas, `sin_cambios`.

## Gancho de escalado

Puerto `Escalador` en `core/fin_llamada.py` (`escalar(Escalada)`). Hoy lo implementa `EscaladorRegistro`, que solo escribe en el log propósito y resultado, sin `call_id` ni nombres. El motor de protocolos lo sustituirá por el aviso urgente al familiar. Se escala con `no_answer`, `busy`, `failed` y con `answered` sin conversación (solo check-in).

### Nivel de escalado y escalador real

`Escalada` lleva `nivel` (`family` / `family_urgent`) y `codigo_salida` (`no_response` aquí), para que el motor de protocolos use el mismo puerto.

- Llamada de protocolo sin `protocol_exit`: siempre `family_urgent` (no hubo conversación, da igual lo que diga Connect).
- Check-in sin conversación, o `no_answer`, `busy`, `failed`: `family`. Aviso a familiar contestado: nada.
- **El escalador real (bloque E) debe reclamar de forma atómica:** `UPDATE callbot.callbot_call SET escalated_at = now() WHERE id = :id AND escalated_at IS NULL`, y escalar solo si toca 1 fila. Así una reentrega del evento, o dos Lambdas, no avisan dos veces. `EscaladorRegistro` no reclama, por eso un evento repetido vuelve a registrar.
- Defensa en profundidad: la Lambda exige `CONNECT_INSTANCE_ARN` y compara el `instanceArn` del evento; sin variable falla cerrado y evento de otra instancia se ignora.
- Con `FinLlamadaActiva=false` la regla está `DISABLED`: los eventos no se procesan y no se pueden recuperar después.

## Dónde vive

- Regla de EventBridge y Lambda `vita-dev-callbot-fin-llamada` en **Frankfurt** (`template-frankfurt.yaml`), junto a Connect, escribiendo en Aurora de Irlanda por Data API como `vita-dev-callbot-conversacion`. Con `FinLlamadaActiva=false` (por defecto) la regla queda `DISABLED` y la Lambda no escribe.
- Código: `core/fin_llamada.py`, `adapters/aurora_fin_llamada.py`, `handlers/fin_llamada.py`, eventos en `events/fin-llamada-*.json`.

## Riesgos

- **No confirmado en la doc:** que un `DISCONNECTED` de una llamada `API` sin descolgar llegue sin `connectedToSystemTimestamp` (la doc lo implica para `API`, no lo muestra con un ejemplo). Hay que verlo con una llamada real a un móvil que no se coja.
- Buzón de voz: contesta una máquina, hay conexión, sale `answered`. La detección de buzón (AMD) está documentada solo para campañas.
- Si el evento no trae motivo, `busy` y `failed` se confunden con `no_answer`. `DescribeContact` (`DisconnectReason`, `ConnectedToSystemTimestamp`) lo resolvería con un permiso `connect:DescribeContact` más y una llamada entre regiones; queda para una segunda fase, tras ver qué trae el evento real.
- Los eventos son «al menos una vez»: puede llegar duplicado. Cubierto por la idempotencia.
- El evento puede llegar antes de que el lanzador guarde `connect_contact_id` (si Connect cuelga muy rápido): entonces no hay fila y el evento se pierde como `sin_cambios`. Los reintentos de la regla (3, 1 h) no lo cubren, porque la Lambda responde bien. Mitigar en el motor de protocolos: llamadas con `ended_at IS NULL` pasado un plazo se tratan como no respondidas.
- Privacidad: el evento no se registra; los logs llevan solo el estado.

## Permisos que pedir a Jaime

El rol común `vita-dev-callbot-lambda` y el stack de Frankfurt necesitan:

- `events:PutRule`, `events:PutTargets`, `events:DeleteRule`, `events:RemoveTargets`, `events:DescribeRule`, `events:TagResource` sobre `arn:aws:events:eu-central-1:*:rule/vita-dev-callbot-*` (regla en el bus por defecto).
- `lambda:AddPermission` / `RemovePermission` sobre `vita-dev-callbot-fin-llamada` (la plantilla ya usa permisos así para Lex).
- Crear/borrar la función y el grupo de logs con el prefijo, como la de conversación.
- Cola de errores: `sqs:CreateQueue`, `SetQueueAttributes`, `TagQueue`, `DeleteQueue` y `GetQueueAttributes` sobre `vita-dev-callbot-*` en eu-central-1.
- `rds-data` desde Frankfurt sobre el clúster de Irlanda (ya pedido para la conversación) y `UPDATE (ended_at, outcome)` en `callbot_call`: ya concedido.
- Segunda fase, solo si se usa `DescribeContact`: `connect:DescribeContact` sobre la instancia.

## Fuentes

- Contact events: https://docs.aws.amazon.com/connect/latest/adminguide/contact-events.html
- Contact record (`DisconnectReason`, `ConnectedToSystemTimestamp`): https://docs.aws.amazon.com/connect/latest/adminguide/ctr-data-model.html
- DescribeContact: https://docs.aws.amazon.com/connect/latest/APIReference/API_DescribeContact.html
- Contact (API): https://docs.aws.amazon.com/connect/latest/APIReference/API_Contact.html
