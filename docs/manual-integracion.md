# Manual de integración del callbot VitaPlus

Para quien integra la web y el backend de VitaPlus con el callbot. Aquí está lo que hay que saber para disparar los tres carriles, probarlos desde la web y entender qué ocurre después. El detalle fino de `POST /avisos` (cuerpo de la demo, reintentos, entrada por SNS) está en [contrato-api.md](contrato-api.md); aquí solo se resume.

## 1. Qué hay

El callbot hace llamadas telefónicas con voz sintética. Se identifica siempre como asistente automático, no da consejos médicos y deriva al 112 ante una urgencia. Tiene **tres carriles**:

| Carril | Qué hace | Quién recibe la llamada |
|---|---|---|
| `comprobacion` | Una caída, una inactividad o una salida de zona: el callbot llama a la persona mayor para preguntarle si está bien. Si no contesta o pide ayuda, avisa a la familia. | La persona mayor y, si hace falta, su familiar. |
| `emergencia` | Un SOS: el callbot llama directamente al familiar de prioridad 1 y le cuenta el caso. | El familiar. |
| `compania` | Conversación libre con Lupe, la asistente de compañía, con transcripción y resumen. | La persona mayor. |

Los dos primeros se disparan con una alerta; el tercero, por horario.

## 2. Los tres carriles en producción

### 2.1 Comprobación y emergencia: `POST /avisos` con `alert_id`

El backend de VitaPlus guarda la alerta en la tabla de alertas abiertas y llama al callbot con su identificador. **El tipo de alerta decide el carril**; no hay que indicarlo:

| Alerta | Carril | Qué ocurre |
|---|---|---|
| SOS del reloj (`watch_alarm` con `kind=sos`) | emergencia | Llamada directa al familiar de prioridad 1. |
| Caída (`fall_confirmed`, o `watch_alarm` con `kind=fall`) | comprobación (protocolo P2) | Se llama a la persona mayor. |
| Inactividad (`inactivity`) | comprobación (protocolo P3) | Se llama a la persona mayor. |
| Salida inesperada de zona (`unexpected_exit`) | comprobación (protocolo P4) | Se llama a la persona mayor. |

Si el protocolo de una alerta no está activo, la alerta se trata como una alerta normal y avisa directamente al familiar. Los protocolos activos los fija el parámetro de despliegue **`ProtocolosActivos`**; para tener los tres carriles hay que desplegar con `ProtocolosActivos=P2,P3,P4`. El SOS no tiene protocolo: siempre va directo al familiar.

Petición:

```http
POST <AvisosUrl>
Content-Type: application/json
x-api-key: <clave>

{"alert_id": "<uuid-de-la-alerta>"}
```

Respuesta, siempre la misma pase lo que pase (así no se revela si la alerta existe, está cerrada o es antigua):

```json
{"estado": "recibido"}
```

Para que se llame, la alerta debe estar abierta y ser reciente (por defecto, hasta 900 segundos), y la persona debe haber dado su consentimiento a las llamadas de alerta. Una misma alerta no llama dos veces al mismo familiar, así que reintentar es seguro. Hay otra entrada equivalente por SNS (ver `contrato-api.md`).

### 2.2 Compañía: horario del lanzador

La compañía no se dispara por API en producción. Un lanzador (planificado cada 15 minutos) revisa los perfiles y llama a quien tiene `call_time` (hora de la llamada, hora de Madrid) y `call_days` (días de la semana) que corresponden, con la ventana de tolerancia de 30 minutos. Solo se llama a quien ha dado su consentimiento a la llamada diaria, a una persona como máximo una vez al día, y hay un tope diario de llamadas por seguridad. Para cambiar cuándo se llama a alguien, basta con cambiar `call_time` y `call_days` de su perfil.

## 3. Probar: `POST /pruebas` y el botón de la web

Para que el equipo funcional pruebe sin tocar la base ni esperar al horario, existe `POST /pruebas`. En la web de VitaPlus se monta con un botón **Llamar**, un **selector de persona** y un **selector de carril**. No hay campo para escribir un teléfono: solo se llama a personas de la base cuyo móvil esté en la lista blanca (en `emergencia`, al de su familiar de prioridad 1).

```http
POST <PruebasUrl>
Content-Type: application/json
x-api-key: <clave>

{"persona_id": "<uuid-de-la-persona>", "carril": "comprobacion"}
```

- `persona_id`: UUID de una persona de la base.
- `carril`: `comprobacion`, `emergencia` o `compania`.
- Cualquier otro campo es un 400.

Qué hace cada carril por debajo:

- `comprobacion`: crea una alerta de caída simulada y la atiende el protocolo P2 (necesita `P2` en `ProtocolosActivos`). Llama a la persona.
- `emergencia`: crea un SOS simulado y llama al familiar de prioridad 1.
- `compania`: llama a la persona ahora mismo con la conversación de Lupe. Se puede repetir el mismo día.

Respuesta correcta (`202`):

```json
{"estado": "lanzada", "carril": "emergencia", "referencia": "<alert_id o call_id>", "resultado": "<desenlace>"}
```

`referencia` es el identificador de la alerta simulada (en `comprobacion` y `emergencia`) o de la llamada (en `compania`). `202` significa que la llamada se ha pedido, no que alguien haya contestado.

Ejemplo de error (`409`):

```json
{"error": {"codigo": "llamada_en_curso", "mensaje": "La persona ya tiene una llamada en curso."}}
```

Programa la web contra el `codigo`, no contra el `mensaje`.

Para probar por terminal: el equipo funcional usa [guia-pruebas-terminal.md](guia-pruebas-terminal.md), con `POST /pruebas` y la clave. El administrador de AWS puede además llamar a cualquier número con su SSO, directamente contra Connect: [guia-pruebas-sso-administrador.md](guia-pruebas-sso-administrador.md).

## 4. URLs y clave

- **URLs:** no se escriben a mano en ninguna parte: salen de los outputs del despliegue (`AvisosUrl` y `PruebasUrl`, en los outputs de la plantilla `template.yaml`). Son dos rutas de la misma API.
- **Clave:** cabecera `x-api-key`. La entrega Francisco aparte, por un canal privado; nunca va en un repositorio ni en este manual. Es la misma clave para `/avisos` y `/pruebas` dentro de un entorno. **Usa una clave por entorno** (desarrollo y producción). Haz las llamadas desde el servidor de la web, no desde el navegador: una clave en el JavaScript del cliente la ve cualquiera.

## 5. Límites

- 1 petición por segundo.
- **20 peticiones al día por clave, compartidas entre `/avisos` y `/pruebas`.** Cada petición cuenta, salga bien o mal, y cada ruta gasta del mismo cupo. Es una decisión consciente y no se sube: si las pruebas funcionales gastan el cupo, los avisos reales del mismo entorno se quedan sin él (429). Por eso `/pruebas` se apaga en producción.
- Pasado el cupo, API Gateway responde `429` hasta el día siguiente.

## 6. Errores

Los errores del callbot tienen siempre la forma `{"error": {"codigo": "...", "mensaje": "..."}}`. El `mensaje` es un texto fijo por código y nunca repite datos de la petición.

### 6.1 `POST /pruebas`

| HTTP | `codigo` | `mensaje` | Cuándo | ¿Reintentar? |
|---|---|---|---|---|
| 400 | `aviso_invalido` | La solicitud no es válida. | Cuerpo ausente, que no es JSON, campos que faltan o sobran, un `persona_id` que no es UUID o un `carril` desconocido. | No: corrige la petición. |
| 400 | `persona_no_encontrada` | La persona indicada no existe. | El `persona_id` no está en la base. | No. |
| 403 | `telefono_no_permitido` | No se permite llamar a ese teléfono. | El móvil que sonaría no está en la lista blanca. | No: avisa al equipo del callbot. |
| 409 | `carril_no_disponible` | Ese carril no se puede probar ahora. | `comprobacion` sin `P2` activo, o no hay a quién llamar en ese carril (sin móvil o sin familiar de prioridad 1). | No hasta que se arregle la configuración o los datos. |
| 409 | `llamada_en_curso` | La persona ya tiene una llamada en curso. | Hay una llamada abierta y reciente con esa persona. | Más tarde, cuando termine. |
| 409 | `compania_ya_hecha_hoy` | Ya hay una llamada de compañía hoy. | El índice del check-in del día rechaza la fila (solo si no está aplicada la migración 0017). | No ese día. |
| 503 | `llamadas_desactivadas` | El servicio de llamadas no está activo. | El interruptor general de llamadas está apagado. | Más tarde. |
| 503 | `pruebas_desactivadas` | Las pruebas no están activas. | `PruebasActivas` es `false` (siempre en producción). | No. |
| 500 | `error_base_datos` | No se pudo completar la operación. | Falló la base de datos. | Sí, con prudencia. |
| 500 | `error_connect` | No se pudo iniciar la llamada. | Amazon Connect ha fallado o no ha respondido a tiempo. | No automáticamente: puede que la llamada se haya hecho. |
| 500 | `error_configuracion` | El servicio no está bien configurado. | Falta configuración en el despliegue. | No: avisa al equipo del callbot. |
| 500 | `error_interno` | Error interno. | Cualquier fallo inesperado. | No automáticamente. |

### 6.2 `POST /avisos`

Con `alert_id` solo se ven en la práctica estos códigos; los de la demo (`persona_id` y `caso`) están en `contrato-api.md`.

| HTTP | `codigo` | Cuándo |
|---|---|---|
| 400 | `aviso_invalido` | Cuerpo ausente, que no es JSON, de más de 1024 bytes, con campos de más o con un `alert_id` que no es UUID. |
| 503 | `llamadas_desactivadas` | El interruptor general de llamadas está apagado. |
| 500 | `error_configuracion` | Falta configuración en el despliegue. |
| 500 | `error_interno` | Cualquier fallo inesperado. |

El resto de desenlaces (alerta cerrada, antigua, sin consentimiento, ya avisada, fallo al llamar) **no** se distinguen: la respuesta es el `202 {"estado": "recibido"}` de siempre y el motivo queda solo en los registros internos.

### 6.3 Errores de API Gateway (ambas rutas)

Los devuelve API Gateway antes de llegar al callbot, con otro formato (`{"message": "..."}`):

| HTTP | Cuándo |
|---|---|
| 403 | Falta la cabecera `x-api-key` o la clave no es válida (`Forbidden`). |
| 429 | Se ha superado el límite por segundo o el cupo diario compartido. |
| 502 / 504 | El callbot no ha respondido bien o a tiempo. |

## 7. Qué ve y oye la familia

Todas las llamadas empiezan con el mismo saludo: «Hola, buenas. Soy VITA, la asistente de inteligencia artificial de VitaPlus, y te llamo con un aviso para <familiar>. Si eres tú, pulsa 1, por favor.» Tras pulsar 1 se lee el motivo. Pulsando 1 de nuevo se repite.

| Carril | Quién y qué |
|---|---|
| Emergencia (SOS) | Al familiar de prioridad 1: «Tu familiar <persona> acaba de pulsar el botón de emergencia de su reloj», con la recomendación de hablar con la persona cuanto antes y de llamar al 112 si cree que es una urgencia. |
| Comprobación | Primero suena el teléfono de la persona mayor, con su trato (tú o usted): le preguntan si está bien. Si pide ayuda, dice que no puede levantarse, no se encuentra bien o no contesta, se llama al familiar de prioridad 1 con un mensaje que dice el motivo («Hemos llamado a <persona> porque se ha detectado una posible caída y nos ha dicho que no puede levantarse»), con la misma recomendación del 112. Según la gravedad, el mensaje es más o menos urgente. Si la persona dice que está bien, no se avisa a nadie. |
| Compañía | La persona mayor charla con Lupe. Al colgar se genera un resumen para la familia (apartado 9). |
| Emergencia detectada por Lupe en la conversación | Si la persona cuenta algo grave (una caída de la que no se levanta, dolor fuerte, falta de aire, dolor de pecho, brazo o mandíbula...), Lupe le dice que va a avisar a su familiar y cuelga con un mensaje fijo: «Estamos avisando a su familia. Si es grave, llame ahora al 112», más el 024 si piensa en hacerse daño. El aviso se hace **en segundo plano**, después de colgar: al familiar de prioridad 1 le llega una llamada con el motivo, como en una comprobación urgente. No se promete a la persona que la familia ya haya sido avisada; el aviso tiene reintentos acotados y una alarma si falla. |

## 8. Qué cambia en producción

- **`PruebasActivas=false`.** `/pruebas` sigue desplegada, pero responde `503 pruebas_desactivadas`. El botón de la web debe desaparecer o quedar desactivado.
- **Sin lista blanca.** En desarrollo solo se llama a unos pocos móviles de prueba; en producción se deja de limitar y se llama a los números reales de la base. Antes de quitarla se confirma que cada familiar ha dado su consentimiento.
- **Una clave por entorno.** No se reutiliza la de desarrollo.
- **`ProtocolosActivos=P2,P3,P4`** para que convivan los carriles de comprobación y emergencia.
- El lanzador de compañía usa la franja horaria de producción (por ejemplo, de 9:00 a 20:45) en vez de la abierta de las pruebas.
- Si se mantiene el cupo de 20 peticiones al día, hay que valorar si basta para el volumen real de alertas; subirlo es un cambio en el plan de uso de la API.

## 9. Transcripciones y resúmenes

Solo hay transcripción y resumen en el carril de compañía (conversación libre).

- **Transcripciones:** Contact Lens deja el JSON de cada llamada en el bucket de transcripciones (el parámetro `TranscripcionesBucket` del despliegue), bajo el prefijo `Analysis/Voice/`. Si además se guarda el audio es algo que hay que comprobar en la consola de Connect.
- **Resúmenes:** los genera una Lambda de extracción al colgar y quedan en Aurora, esquema `callbot`:
  - `callbot_checkin`: una fila por llamada (`call_id`, `person_id`) con el `summary` (hasta 4000 caracteres), la `explanation` en JSON y los temas para la próxima vez (`follow_up_topics`).
  - `callbot_risk_signal`: las señales de riesgo detectadas (`kind`, la frase literal en `verbatim`, la `action_taken` y cuándo, `detected_at`), una por tipo y llamada.
  - Las observaciones estructuradas están en `callbot_observation`, y la llamada en sí (resultado, horas, escalado) en `callbot_call`.

Para sacar los resúmenes de una persona basta una consulta sobre `callbot_checkin` por `person_id`, ordenada por `created_at`.

## 10. Lista rápida para integrar

1. Pide a Francisco la clave y los outputs `AvisosUrl` y `PruebasUrl` de tu entorno.
2. Producción: cuando se guarde una alerta, `POST /avisos {"alert_id": "..."}` desde el servidor. Trata cualquier `202` como «recibido».
3. Web de pruebas: botón y selectores contra `POST /pruebas`; muestra el `codigo` de los errores.
4. Programa los reintentos solo donde el manual dice que es seguro, y cuenta con el cupo diario compartido.
