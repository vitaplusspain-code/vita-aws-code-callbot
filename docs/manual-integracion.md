# Manual de integración del callbot VitaPlus

Para quien integra la web y el backend de VitaPlus con el callbot: qué llamar, qué responde y qué ocurre después. El detalle de `POST /avisos` y de la entrada por SNS está en [contrato-api.md](contrato-api.md).

Estado: la versión desplegada y probada en desarrollo es la 1.1.0. Las versiones 1.1.1 y 1.1.2 solo cambian documentación y comentarios, y no requieren redesplegar. Producción no está desplegada todavía.

## Qué endpoint uso

| Necesidad | Entrada | Qué enviar |
|---|---|---|
| Demo y botón **Llamar** de la web | `POST /pruebas` | `persona_id` y `carril` |
| Probar con una alerta concreta, o integrar mientras no exista la suscripción SNS | `POST /avisos` | `alert_id` |
| Alertas en producción (comprobación y emergencia) | SNS, topic `vita-dev-alerts` (eu-west-1) | La alerta que publica VitaPlus |
| Compañía en producción | Ninguna: no hay endpoint | Se programa con `call_time` y `call_days` del perfil |

## 1. Qué hay

El callbot hace llamadas telefónicas con voz sintética. Se identifica como asistente de inteligencia artificial, no da consejos médicos y deriva al 112 ante una urgencia. Tiene **tres carriles**:

| Carril | Qué hace | Quién recibe la llamada |
|---|---|---|
| `comprobacion` | Una caída, una inactividad o una salida de zona: llama a la persona mayor para preguntarle cómo está. Según la respuesta, avisa a la familia. | La persona mayor y, si hace falta, su familiar. |
| `emergencia` | Un SOS: llama directamente al familiar de prioridad 1 y le cuenta el caso. | El familiar. |
| `compania` | Llamada diaria a la persona mayor. Con el modo `nova`, conversación libre con Lupe (la voz de compañía), con transcripción. | La persona mayor. |

Los dos primeros se disparan con una alerta; el tercero, por horario.

## 2. Los tres carriles en producción

### 2.1 Comprobación y emergencia: SNS

El rule-engine de VitaPlus guarda la alerta en la tabla de alertas abiertas y la publica en el topic `vita-dev-alerts` (eu-west-1). La Lambda `vita-dev-callbot-avisar-sns` la recibe, toma solo el identificador y lee la alerta en la base.

El despliegue del callbot autoriza al topic a invocar la Lambda, pero **no crea la suscripción**: la crea VitaPlus, con el filtro que decida. Sin suscripción no llega ninguna alerta. El filtro debe dejar pasar todas las alertas que quieran atenderse; si solo pasa las de gravedad `critical`, las demás (por ejemplo, una inactividad que no lo sea) no llegan.

Mientras no exista la suscripción, el backend puede llamar a `POST /avisos` con `{"alert_id": "<uuid-de-la-alerta>"}`. Usa el mismo código y los mismos filtros que SNS:

```http
POST https://<api-id>.execute-api.eu-west-1.amazonaws.com/v1/avisos
Content-Type: application/json
x-api-key: <clave>

{"alert_id": "<uuid-de-la-alerta>"}
```

La respuesta es siempre la misma, pase lo que pase con la llamada (así no se revela si la alerta existe, está cerrada o es antigua):

```json
{"estado": "recibido"}
```

**El tipo de alerta decide el carril**; no hay que indicarlo:

| Alerta | Carril | Qué ocurre |
|---|---|---|
| SOS del reloj (`watch_alarm` con `kind=sos`) | emergencia | Llamada directa al familiar de prioridad 1. |
| Caída (`fall_confirmed`, o `watch_alarm` con `kind=fall`) | comprobación (protocolo P2) | Se llama a la persona mayor. |
| Inactividad (`inactivity`, ver nota) | comprobación (protocolo P3) | Se llama a la persona mayor. |
| Salida inesperada de zona (`unexpected_exit`) | comprobación (protocolo P4) | Se llama a la persona mayor. |

**Nota sobre la inactividad.** El callbot reconoce hoy el `rule_id` `inactivity`, que es provisional. Las reglas `prolonged_inactivity` y `camera_inactivity` de VitaPlus todavía no están asociadas a P3: con ellas no se llama a la persona mayor. Hay que acordar el `rule_id` definitivo antes de usar este protocolo.

Los protocolos activos los fija el parámetro de despliegue `ProtocolosActivos` (vacío por defecto). Para tener comprobación hay que desplegar con `ProtocolosActivos=P2,P3,P4`. Sin protocolo activo, la alerta avisa directamente al familiar, y solo si es `critical` o su regla está en `ReglasSiempre`. El SOS no tiene protocolo: siempre va al familiar.

Para que se llame:

- La alerta está abierta y es reciente (por defecto, hasta 900 segundos).
- Comprobación: la persona ha consentido las llamadas (`calls`). Si no, o si no tiene móvil o falla la llamada, se avisa directamente al familiar.
- Aviso al familiar: la persona ha consentido los avisos a la familia (`alert_calls`) y hay un familiar de prioridad 1.
- El teléfono está en la lista blanca (apartado 8).

Una misma alerta no llama dos veces, aunque llegue repetida o por las dos entradas.

### 2.2 Compañía: horario del lanzador

La compañía no tiene endpoint en producción. Un lanzador, cada 15 minutos, llama a quien le toca según su perfil:

- `call_time`: hora de la llamada, en hora de Madrid. Sin ella no se llama. Hay una ventana de 30 minutos.
- `call_days`: días de la semana (1 = lunes ... 7 = domingo). Vacío, todos.

Solo se llama a quien tiene el perfil activo y ha consentido las llamadas (`calls`), como máximo una vez al día, y hay un tope diario de 50 llamadas. Para cambiar cuándo se llama a alguien, se cambian `call_time` y `call_days`.

El horario se despliega apagado (`CheckinEstado=DISABLED`). La conversación depende de `ModoCheckin`: con `guion` (por defecto) es un cuestionario guiado; con `nova`, la conversación libre con Lupe. Confirma con el equipo del callbot qué modo tiene el entorno.

## 3. Probar: `POST /pruebas` y el botón de la web

`POST /pruebas` permite probar sin esperar a una alerta real ni al horario. En la web se monta con un botón **Llamar**, un **selector de persona** y un **selector de carril**. No hay campo para escribir un teléfono: solo se llama a personas de la base cuyo móvil esté en la lista blanca (en `emergencia`, el de su familiar de prioridad 1).

```http
POST https://<api-id>.execute-api.eu-west-1.amazonaws.com/v1/pruebas
Content-Type: application/json
x-api-key: <clave>

{"persona_id": "<uuid-de-la-persona>", "carril": "comprobacion"}
```

- `persona_id`: UUID de una persona de la base.
- `carril`: `comprobacion`, `emergencia` o `compania`.
- Cualquier otro campo es un 400.

Qué hace cada carril:

- `comprobacion`: crea una alerta de caída simulada y la atiende el protocolo P2 (necesita `P2` en `ProtocolosActivos`).
- `emergencia`: crea un SOS simulado y avisa al familiar de prioridad 1.
- `compania`: llama ahora mismo con la conversación de Lupe, sea cual sea `ModoCheckin`. Se puede repetir el mismo día. No comprueba el consentimiento de llamadas: úsalo solo con personas de prueba.

Las alertas simuladas se quedan en la tabla de alertas abiertas, con `"simulada": true` en `detail`. El callbot no las cierra.

### 3.1 Respuesta `202`: no garantiza una llamada

```json
{"estado": "lanzada", "carril": "emergencia", "referencia": "<alert_id o call_id>", "resultado": "llamada"}
```

`referencia` es el identificador de la alerta simulada (`comprobacion` y `emergencia`) o de la llamada (`compania`). **Mira siempre `resultado`**: `estado` vale `lanzada` aunque no se haya pedido ninguna llamada.

| Carril | `resultado` | ¿Se ha pedido la llamada? | Qué mostrar en la web |
|---|---|---|---|
| `comprobacion` | `protocolo_llamada`, `protocolo_llamada_sin_registro` | Sí, a la persona mayor. | «Llamando a la persona». |
| `comprobacion` | `llamada`, `llamada_sin_registro` | Sí, pero directamente al familiar. | «No se ha podido llamar a la persona; llamando a su familiar». |
| `comprobacion` | `protocolo_ya_reservada` | No. | «No se ha pedido la llamada». |
| `emergencia` | `llamada`, `llamada_sin_registro` | Sí, al familiar. | «Llamando al familiar». |
| `comprobacion`, `emergencia` | `sin_consentimiento` | No. | «La persona no ha consentido los avisos a su familia». |
| `comprobacion`, `emergencia` | `sin_contacto` | No. | «No hay familiar al que avisar». |
| `comprobacion`, `emergencia` | `fuera_lista_blanca` | No. | «El teléfono del familiar no está autorizado». |
| `comprobacion`, `emergencia` | `ya_avisada`, `no_abierta`, `antigua` | No. | «No se ha pedido la llamada». |
| `compania` | `llamada`, `llamada_sin_registro` | Sí, a la persona mayor. | «Llamando a la persona». |

Trata cualquier otro valor como «no se ha pedido la llamada». El sufijo `_sin_registro` significa que la llamada se ha pedido, pero no se pudo anotar en la base.

Pedir una llamada no significa que alguien haya contestado.

### 3.2 Errores

```json
{"error": {"codigo": "llamada_en_curso", "mensaje": "La persona ya tiene una llamada en curso."}}
```

Programa la web contra el `codigo`, no contra el `mensaje`. La lista está en el apartado 6.

**La primera petición tras un rato sin uso** puede dar `500 error_base_datos`: la base de desarrollo estaba en pausa. Espera 30 segundos y repite.

### 3.3 Ejemplo desde el servidor

La llamada sale del servidor de la web, nunca del navegador. La URL y la clave van en variables de entorno. Usa un tiempo de espera de 30 segundos. Ejemplo en Python, sin dependencias:

```python
import json
import os
import urllib.error
import urllib.request


def lanzar_prueba(persona_id: str, carril: str) -> tuple[int, dict]:
    peticion = urllib.request.Request(
        os.environ["CALLBOT_PRUEBAS_URL"],
        data=json.dumps({"persona_id": persona_id, "carril": carril}).encode(),
        headers={
            "Content-Type": "application/json",
            "x-api-key": os.environ["CALLBOT_API_KEY"],
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(peticion, timeout=30) as respuesta:
            return respuesta.status, json.load(respuesta)
    except urllib.error.HTTPError as error:
        return error.code, json.load(error)
```

Si vence el tiempo de espera o se corta la conexión, la función lanza una excepción. No repitas la petición sola: puede que la llamada ya esté en marcha.

Para probar a mano: el equipo funcional usa [guia-pruebas-terminal.md](guia-pruebas-terminal.md). El administrador de AWS puede además llamar directamente contra Connect con su SSO: [guia-pruebas-sso-administrador.md](guia-pruebas-sso-administrador.md).

## 4. URLs y clave

Son dos rutas de la misma API:

- `https://<api-id>.execute-api.eu-west-1.amazonaws.com/v1/pruebas`
- `https://<api-id>.execute-api.eu-west-1.amazonaws.com/v1/avisos`

Las URL completas son los outputs `PruebasUrl` y `AvisosUrl` del stack `vita-dev-callbot-avisos`. El administrador de AWS de VitaPlus las obtiene así:

```bash
aws cloudformation describe-stacks --stack-name vita-dev-callbot-avisos --region eu-west-1 --query "Stacks[0].Outputs"
```

La clave va en la cabecera `x-api-key`. Se llama `vita-dev-callbot-avisos-web-v2` y es la misma para las dos rutas. Se lee con el valor del output `AvisosApiKeyId`:

```bash
aws apigateway get-api-key --api-key <AvisosApiKeyId> --include-value --region eu-west-1 --query value --output text
```

No la guardes en un repositorio ni la envíes al navegador. Usa una clave distinta por entorno.

## 5. Límites

- 1 petición por segundo.
- **20 peticiones al día por clave, compartidas entre `/avisos` y `/pruebas`.** Cada petición que llega al callbot cuenta, salga bien o mal. Si las pruebas gastan el cupo, `/avisos` se queda sin él (429). La entrada por SNS no consume este cupo.
- Pasado el cupo, API Gateway responde `429` hasta el día siguiente.

## 6. Errores

Los errores del callbot tienen la forma `{"error": {"codigo": "...", "mensaje": "..."}}`. El `mensaje` es un texto fijo por código y nunca repite datos de la petición.

### 6.1 `POST /pruebas`

| HTTP | `codigo` | `mensaje` | Cuándo | ¿Reintentar? |
|---|---|---|---|---|
| 400 | `aviso_invalido` | La solicitud no es válida. | Cuerpo ausente, que no es JSON o de más de 1024 bytes, campos que faltan o sobran, `persona_id` que no es UUID o `carril` desconocido. | No: corrige la petición. |
| 400 | `persona_no_encontrada` | La persona indicada no existe. | El `persona_id` no está en la base. | No. |
| 403 | `telefono_no_permitido` | No se permite llamar a ese teléfono. | El móvil que sonaría no está en la lista blanca. | No: avisa al equipo del callbot. |
| 409 | `carril_no_disponible` | Ese carril no se puede probar ahora. | `comprobacion` sin `P2` activo, o no hay a quién llamar (sin móvil o sin familiar de prioridad 1). | No hasta que se arreglen la configuración o los datos. |
| 409 | `llamada_en_curso` | La persona ya tiene una llamada en curso. | Hay una llamada abierta de los últimos 10 minutos. | Más tarde. |
| 409 | `compania_ya_hecha_hoy` | Ya hay una llamada de compañía hoy. | Solo si falta la migración 0017 en la base. | No ese día. |
| 503 | `llamadas_desactivadas` | El servicio de llamadas no está activo. | El interruptor general de llamadas está apagado. | Más tarde. |
| 503 | `pruebas_desactivadas` | Las pruebas no están activas. | `PruebasActivas` es `false` (así va en producción). | No. |
| 500 | `error_base_datos` | No se pudo completar la operación. | Falló la base de datos, o estaba en pausa. | Sí, pasados 30 segundos. |
| 500 | `error_connect` | No se pudo iniciar la llamada. | Amazon Connect ha fallado o no ha respondido a tiempo. | No automáticamente: puede que la llamada se haya hecho. |
| 500 | `error_configuracion` | El servicio no está bien configurado. | Falta configuración en el despliegue. | No: avisa al equipo del callbot. |
| 500 | `error_interno` | Error interno. | Cualquier fallo inesperado. | No automáticamente. |

### 6.2 `POST /avisos`

Con `alert_id` se ven estos códigos; los de la demo antigua (`persona_id` y `caso`) están en `contrato-api.md`.

| HTTP | `codigo` | Cuándo |
|---|---|---|
| 400 | `aviso_invalido` | Cuerpo ausente, que no es JSON, de más de 1024 bytes, con campos de más o con un `alert_id` que no es UUID. |
| 503 | `llamadas_desactivadas` | El interruptor general de llamadas está apagado. |
| 500 | `error_base_datos` | Falló la base de datos antes de llamar. Se puede reintentar. |
| 500 | `error_configuracion` | Falta configuración en el despliegue. |
| 500 | `error_interno` | Cualquier fallo inesperado. |

El resto de desenlaces (alerta cerrada, antigua, sin consentimiento, ya avisada, fallo al llamar) **no** se distinguen: la respuesta es el `202 {"estado": "recibido"}` de siempre y el motivo queda en los registros internos.

### 6.3 Errores de API Gateway (ambas rutas)

Llegan con otro formato (`{"message": "..."}`):

| HTTP | Cuándo |
|---|---|
| 403 | Falta la cabecera `x-api-key` o la clave no es válida (`Forbidden`). |
| 429 | Se ha superado el límite por segundo o el cupo diario. |
| 502 / 504 | El callbot no ha respondido bien o a tiempo. |

## 7. Qué oye cada persona

### 7.1 El familiar

La llamada empieza así: «Hola, buenas. Soy VITA, la asistente de inteligencia artificial de VitaPlus, y te llamo con un aviso para <familiar>. Si eres tú, pulsa 1, por favor.» Solo si pulsa 1 se lee el motivo. Pulsando 1 otra vez se repite.

En un SOS oye: «Tu familiar <persona> acaba de pulsar el botón de emergencia de su reloj», con la recomendación de hablar con la persona cuanto antes y de llamar al 112 si cree que es una urgencia.

Tras una comprobación, el mensaje dice el motivo, por ejemplo: «Hemos llamado a <persona> porque se ha detectado una posible caída y nos ha dicho que no puede levantarse», también con el 112.

### 7.2 La persona mayor en una comprobación

Primero oye: «Hola, soy VITA, la asistente de inteligencia artificial de VitaPlus. ¿Me oyes bien?» Después, el caso y la primera pregunta, con su trato (tú o usted); en una caída: «Gracias, <persona>. Hemos detectado una posible caída. ¿Se ha caído?»

Según las respuestas, se avisa al familiar de prioridad 1 o no. Si la persona está bien, no se avisa.

El aviso cuando la persona **no contesta** necesita el parámetro `FinLlamadaActiva=true` en el despliegue de Frankfurt (apagado por defecto). Confirma con el equipo del callbot que está encendido antes de contar con él.

### 7.3 La persona mayor en una llamada de compañía

| Modo | Saludo |
|---|---|
| `nova` (Lupe) | «Hola, soy VITA, la asistente de inteligencia artificial de VitaPlus. ¿Qué tal se encuentra hoy?» |
| `guion` | «Hola, soy VITA, la asistente de inteligencia artificial de VitaPlus. ¿Me oyes bien?», y después «Qué bien oírle, <persona>. Le llamo para saber qué tal está», con la primera pregunta. |

### 7.4 Emergencia durante la conversación con Lupe

Si la persona cuenta algo grave (una caída de la que no se levanta, falta de aire, dolor en el pecho, el brazo o la mandíbula...), la conversación termina con un texto fijo:

- Si el aviso a la familia está en marcha: «Estamos avisando a su familia. Llame ahora al 112. Si piensa en hacerse daño, llame al 024. Hasta luego.»
- Si no se ha podido poner en marcha: «Por favor, cuelgue y llame ahora al 112. Si piensa en hacerse daño, llame al 024. Hasta luego.»

El aviso se hace **en segundo plano**: al familiar de prioridad 1 le llega una llamada urgente con el motivo. No se le promete a la persona que la familia ya esté avisada. El aviso tiene reintentos limitados.

## 8. Qué cambia en producción

| Qué | Valor en producción |
|---|---|
| `PruebasActivas` | `false`: `/pruebas` sigue desplegada y responde `503 pruebas_desactivadas`. Oculta o desactiva el botón. |
| `ProtocolosActivos` | `P2,P3,P4`. |
| Suscripción SNS | La crea VitaPlus (apartado 2.1). |
| Clave | Una propia; no se reutiliza la de desarrollo. |
| Horario de compañía | Franja de producción (de 09:00 a 20:45) y `NocheP3Activa=true`. |
| Compañía | `CheckinEstado=ENABLED` y el `ModoCheckin` que se decida. |

**Lista blanca.** En la versión actual solo se llama a los teléfonos del parámetro `ListaBlanca`; vacío, no se llama a nadie. No hay una opción para desactivarla. Antes de producción hay que decidir cómo se gestiona para los números reales.

El cupo de 20 peticiones al día solo afecta a la API. Si las alertas van a entrar por `/avisos`, hay que revisar si basta.

## 9. Transcripciones y resúmenes

Solo el carril de compañía en modo `nova` (conversación libre) tiene transcripción.

**Se guarda hoy** (comprobado el 16/12/2026), en el bucket de Frankfurt indicado en el parámetro `TranscripcionesBucket`:

| Qué | Prefijo |
|---|---|
| Transcripción (JSON de Contact Lens) | `Analysis/Voice/ivr/AAAA/MM/DD/` |
| Audio de la llamada | `CallRecordings/ivr/AAAA/MM/DD/` |

**El resumen todavía no se genera.** La función está implementada (Claude Haiku en Amazon Bedrock), pero falta rellenar el formulario de caso de uso de Anthropic en Bedrock. Lo hace el administrador de AWS de VitaPlus, una vez por cuenta. La llamada no se ve afectada.

Cuando se genere, quedará en Aurora, esquema `callbot`:

| Tabla | Contenido |
|---|---|
| `callbot_checkin` | Una fila por llamada (`call_id`, `person_id`): `summary` (hasta 4000 caracteres), `explanation` en JSON y `follow_up_topics`. |
| `callbot_risk_signal` | Señales de riesgo: `kind`, la frase literal (`verbatim`), `action_taken` y `detected_at`. |
| `callbot_observation` | Observaciones estructuradas. |
| `callbot_call` | La llamada: resultado, horas, escalado y la clave de la transcripción (`transcript_s3_key`). |

Las señales de riesgo y `transcript_s3_key` se guardan antes de llamar al modelo, así que no dependen del formulario.

## 10. Lista rápida para integrar

1. Obtén las URL y la clave (apartado 4).
2. Web de pruebas: botón y selectores contra `POST /pruebas`. Muestra el `resultado` de cada `202` y el `codigo` de cada error.
3. Producción: suscribe `vita-dev-callbot-avisar-sns` al topic de alertas. Hasta entonces, `POST /avisos {"alert_id": "..."}` desde el servidor.
4. Trata el `202` de `/avisos` como «recibido», no como «llamado».
5. Reintenta solo donde este manual dice que es seguro y cuenta con el cupo diario.
