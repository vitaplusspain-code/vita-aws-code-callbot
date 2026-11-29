# Flujo de Connect: check-in con Nova Sonic

Flujo `vita-dev-callbot-flujo-checkin-nova` (tipo *Inbound flow*, aunque la llamada sea saliente por API). Alternativa al flujo con Lex clásico (`connect/flujo-checkin.json`): aquí la voz es Nova Sonic y el «cerebro» es el agente de orquestación de Connect (`AMAZON.QinConnectIntent`).

## Bloques, en orden

| # | Bloque (tipo en el JSON) | Qué hace | Error |
|---|---|---|---|
| 1 | **Set voice** (`UpdateContactTextToSpeechVoice`) | Proveedor Amazon, voz **Lupe** (es-US, la única española confirmada con Nova Sonic), estilo **Generative**. | Cierre de error (11) |
| 2 | **Set language attribute** (`UpdateContactData`) | `es-ES`. **Marcador:** si el bot solo admite es-US, cambia el valor y la locale del bot. | Cierre de error (11) |
| 3 | **Play prompt** (`MessageParticipant`) | «Hola, soy VITA, la asistente de inteligencia artificial de VitaPlus.» (decisión 9). | Cierre de error |
| 4 | **Connect assistant** (`CreateWisdomSession`) | Crea la sesión del asistente, necesaria para que el agente exista en la llamada. | Cierre de error |
| 5 | **Invoke AWS Lambda** `vita-dev-callbot-nova-datos-sesion` | Pasa los datos del mayor al agente (sin parámetros: los handlers no leen `call_id`). Devuelve `ok`, `sin_llamada` o `error`; el flujo sigue con cualquiera. | Sigue a Lex |
| 6 | **Get customer input** (`ConnectParticipantWithLexBot`) | Bot de Lex con Nova Sonic e intent `AMAZON.QinConnectIntent`. Sin saludo propio. | Cierre de error |
| 7 | **Check contact attributes** (`Compare`) | Lex, *Session attributes*, clave `Tool`. `emergencia` va al 8; solo `Complete` va a la despedida (10). Cualquier otro valor, sin coincidencia o error: cierre de error (11), que dice el 112 y el 024 (falla cerrado). | Cierre de error |
| 8 | **Invoke AWS Lambda** `vita-dev-callbot-nova-herramientas` | `accion=emergencia`. Después, un **Check contact attributes** sobre `$.External.resultado`: solo si es `avisado` se va al 9; en otro caso o si la Lambda falla, a un Play prompt con solo el 112 y el 024. | Mensaje sin familia |
| 9 | **Play prompt** (emergencia, solo si `avisado`) | Texto fijo, de usted: cuelgue y llame ahora al 112; si piensa en hacerse daño, al 024; «Avisamos a su familia». | Cuelga |
| 10 | **Play prompt** (despedida) | «Gracias por hablar conmigo. Si necesita ayuda urgente, llame al 112. Hasta luego.» | Cuelga |
| 11 | **Play prompt** (cierre de error) | El mismo texto de error de `flujo-checkin.json`. | Cuelga |
| 12 | **Disconnect** | Cuelga. | |

## Marcadores a sustituir al importar

- `SUSTITUIR_ARN_ASISTENTE_WISDOM`: ARN del asistente (dominio de agentes de IA).
- `SUSTITUIR_ARN_LAMBDA_NOVA_DATOS_SESION` y `SUSTITUIR_ARN_LAMBDA_NOVA_HERRAMIENTAS`: ARN de las dos Lambdas (asociadas a la instancia).
- `SUSTITUIR_ARN_ALIAS_BOT_NOVA`: ARN del alias del bot («Use in flow and flow modules» y etiqueta `AmazonConnectEnabled=True`).

Sustituye en una **copia local** (`connect/nova/flujo-checkin-nova.local.json`, que git ignora con `connect/**/*.local.json`) y no guardes ARN en el repo.

## Importar y publicar

1. Requisitos: Connect Customer activado, dominio de agentes de IA, bot creado en la web de administración con Nova Sonic y `AMAZON.QinConnectIntent`, agente por defecto «Self Service», Lambdas asociadas.
2. **Routing, Flows**: crea un *Inbound flow* `vita-dev-callbot-flujo-checkin-nova` (o abre el existente).
3. Junto a **Save**, **Import (beta)** y elige la copia sustituida.
4. Revisa lo de la lista siguiente, guarda y publica.
5. Copia el identificador del flujo (final del ARN, en **Details**) para el lanzador.
6. Las posiciones de los bloques pueden salir amontonadas; es solo cosmético.

## Lo que NO consta en la documentación (revisar al importar)

- **Formato exacto del bloque del asistente (Wisdom).** Se usó `CreateWisdomSession` con `WisdomAssistantArn` por analogía; no está verificado. Si lo rechaza, crea el bloque **Connect assistant** a mano y vuelve a exportar.
- **Formato de `AMAZON.QinConnectIntent`** en `ConnectParticipantWithLexBot`: aquí va como condición `Equals` sobre el intent; revísalo.
- **Voz:** `TextToSpeechEngine = generative` y `TextToSpeechStyle = Generative` son suposición (el flujo actual solo usa `neural` y `None`).
- **Idioma es-ES** con Nova Sonic: Lupe es es-US y no hay voz es-ES.
- **Atributo `Tool`** (`$.Lex.SessionAttributes.Tool`): comprueba que llega al flujo.
- **Lambda de datos en llamada saliente:** no consta que `UpdateSessionData` funcione en un contacto saliente.
- **Parámetros de las Lambdas** (`accion`) y valor `avisado` de `resultado` en `$.External`: deben coincidir con lo que devuelven los handlers.
- El guardarraíl de Bedrock puede no aplicarse al texto hablado: los guardarraíles van también en el prompt y en este flujo.
