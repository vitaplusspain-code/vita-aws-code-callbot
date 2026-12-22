# Flujo de Connect: check-in con Nova Sonic

Flujo `vita-dev-callbot-flujo-checkin-nova` (tipo *Inbound flow*, aunque la llamada sea saliente por API). Alternativa al [flujo con Lex](../flujo-checkin.md): aquí la voz es Nova Sonic y la conversación la dirige el agente de orquestación de Connect (`AMAZON.QinConnectIntent`).

Lo usan la compañía de `POST /pruebas` y, con `ModoCheckin=nova`, el horario diario. Su ID va en el parámetro `ConnectFlujoCheckinNovaId`. El prompt está en [`prompt-conversacion-v2.yaml`](prompt-conversacion-v2.yaml).

## Bloques, en orden

| Id | Bloque (tipo en el JSON) | Qué hace | Error |
|---|---|---|---|
| 1f | **Set logging behavior** (`UpdateFlowLoggingBehavior`) | Activa los logs del flujo en CloudWatch (`/aws/connect/vita-dev-callbot`). Sin este bloque el flujo no deja rastro. | (no admite error) |
| 2f | **Set recording and analytics behavior** (`UpdateContactRecordingAndAnalyticsBehavior`) | Graba la parte automatizada (`IVRRecordingBehavior`, toda la llamada es con el bot) y activa la analítica de Contact Lens de interacción automatizada en `es-ES`, con sentimiento y resumen. Las grabaciones van a `CallRecordings/` y las transcripciones a `Analysis/`. | Sigue a la voz (la llamada no depende de la grabación) |
| 01 | **Set voice** (`UpdateContactTextToSpeechVoice`) | Proveedor Amazon, voz **Lupe** (es-US, la única española confirmada con Nova Sonic), estilo **Generative**. | Cierre de error (10) |
| 02 | **Set language attribute** (`UpdateContactData`) | `es-ES`. **Marcador:** si el bot solo admite es-US, cambia el valor y la locale del bot. | Cierre de error (10) |
| 04 | **Connect assistant** (`CreateWisdomSession`) | Crea la sesión del asistente, necesaria para que el agente exista en la llamada. | Cierre de error |
| 10 | **Set contact attributes** (`UpdateContactData`) | `WisdomSessionArn = $.Wisdom.SessionArn`. Pasa a Lex la sesión de Q in Connect; sin él, Lex falla con «needs active session for Q In Connect». Lo añade el editor de Connect al guardar el bloque 04. | Cierre de error |
| 05 | **Invoke AWS Lambda** `vita-dev-callbot-nova-datos-sesion` | Pasa los datos del mayor al agente (sin parámetros: los handlers no leen `call_id`). Devuelve `ok`, `sin_llamada` o `error`; el flujo sigue con cualquiera. Connect la espera **3 s como mucho**: si Aurora tarda (dormida), Nova saluda sin el nombre antes que dejar silencio al descolgar. | Sigue a Lex |
| 06 | **Get customer input** (`ConnectParticipantWithLexBot`) | Bot de Lex con Nova Sonic e intent `AMAZON.QinConnectIntent`. Su Text es la única locución de Polly antes de Nova: «Hola, soy VITA, la asistente de inteligencia artificial de VitaPlus. ¿Qué tal se encuentra hoy?» Connect exige Text en este bloque. | Cierre de error |
| 07 | **Check contact attributes** (`Compare`) | Lex, *Session attributes*, clave `Tool`. `emergencia` va al 08; solo `Complete` va a la despedida (0a). Cualquier otro valor, sin coincidencia o error: cierre de error (0b), que dice el 112 y el 024 (falla cerrado). | Cierre de error |
| 08 | **Invoke AWS Lambda** `vita-dev-callbot-nova-herramientas` | `accion=emergencia`. La Lambda ya no toca Aurora: valida, encola el escalado en `vita-dev-callbot-nova-escalado` (asíncrona) y contesta `en_curso` en unos 100 ms. Después, un **Check contact attributes** sobre `$.External.resultado`: `en_curso` (o `avisado`, que ya no se devuelve pero se acepta por compatibilidad) va al 09; en otro caso (`no_aplica`, `error`) o si la Lambda falla, a un Play prompt con solo el 112 y el 024. | Mensaje sin familia |
| 09 | **Play prompt** (emergencia, solo si `en_curso`) | Texto fijo, de usted: «Estamos avisando a su familia. Llame ahora al 112. Si piensa en hacerse daño, llame al 024. Hasta luego.» No promete que la familia ya haya sido avisada: el aviso sigue en segundo plano. | Cuelga |
| 0a | **Play prompt** (despedida) | «Gracias por hablar conmigo. Si necesita ayuda urgente, llame al 112. Hasta luego.» | Cuelga |
| 0b | **Play prompt** (cierre de error) | El mismo texto de error de `flujo-checkin.json`. | Cuelga |
| 0c | **Disconnect** | Cuelga. | |
| 0d | **Check contact attributes** (`Compare`) | Sobre `$.External.resultado` (tras la herramienta, id 08): solo `en_curso` (y `avisado`, por compatibilidad) va al 09. Cualquier otro valor (`no_aplica`, `error`...), la salida por defecto y `NoMatchingCondition` van al 0e. | Al 0e |
| 0e | **Play prompt** (emergencia sin aviso confirmado) | «Por favor, cuelgue y llame ahora al 112. Si piensa en hacerse daño, llame al 024. Hasta luego.» No dice que se haya avisado. También lo usa el error o el timeout de la Lambda del 08. | Cuelga |

**Subir el flujo desde Windows:** el script [`scripts/rellenar_flujo_nova.py`](../../scripts/rellenar_flujo_nova.py) escribe la copia rellena en JSON ASCII (tildes como `\u00e9`), para que `--content file://` no la corrompa. Aun así, pon antes `$env:AWS_CLI_FILE_ENCODING = "UTF-8"`.

## Marcadores a sustituir al importar

- `SUSTITUIR_ARN_ASISTENTE_WISDOM`: ARN del asistente (dominio de agentes de IA).
- `SUSTITUIR_ARN_LAMBDA_NOVA_DATOS_SESION` y `SUSTITUIR_ARN_LAMBDA_NOVA_HERRAMIENTAS`: ARN de las dos Lambdas (asociadas a la instancia).
- `SUSTITUIR_ARN_ALIAS_BOT_NOVA`: ARN del alias del bot («Use in flow and flow modules» y etiqueta `AmazonConnectEnabled=True`).

Sustituye en una **copia local** (`connect/nova/flujo-checkin-nova.local.json`, que git ignora con `connect/**/*.local.json`) y no guardes ARN en el repo.

## Importar y publicar

1. Requisitos (detalle en los apartados 15 y 16 de `docs/DESPLIEGUE.md` del repo de infra): Connect Customer activado, dominio de agentes de IA, bot creado en la web de administración con Nova Sonic y `AMAZON.QinConnectIntent`, agente por defecto «Self Service», Lambdas asociadas.
2. **Routing, Flows**: crea un *Inbound flow* `vita-dev-callbot-flujo-checkin-nova` (o abre el existente).
3. Junto a **Save**, **Import (beta)** y elige la copia sustituida.
4. Revisa lo de la lista siguiente, guarda y publica.
5. Copia el identificador del flujo (final del ARN, en **Details**): es `ConnectFlujoCheckinNovaId`.
6. Las posiciones de los bloques pueden salir amontonadas; es solo cosmético.

## Qué revisar al importar

El flujo se probó en desarrollo el 16/12/2026. Si se importa en otra instancia o se cambia, revisa:

- **Bloque del asistente:** `CreateWisdomSession` necesita detrás el bloque 10, que pasa la sesión a Lex.
- **Condición de Lex:** Connect compara con el **nombre** del intent (`ConversacionNova`), no con su tipo (`AMAZON.QinConnectIntent`). La salida por defecto va al mismo bloque 07, así que un cambio de nombre no la manda al error.
- **Voz:** Lupe, estilo Generative. Es es-US; el idioma del contacto es es-ES.
- **Atributo `Tool`** (`$.Lex.SessionAttributes.Tool`): tiene que llegar al flujo; si no, se va al cierre de error.
- **Parámetros de las Lambdas** (`accion`) y valor `en_curso` de `resultado` en `$.External`: deben coincidir con lo que devuelven los handlers.
- El guardarraíl de Bedrock puede no aplicarse al texto hablado: los guardarraíles van también en el prompt y en este flujo.
