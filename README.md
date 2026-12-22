# vita-aws-code-callbot

Lógica en Python del callbot de VitaPlus, un servicio de cuidado de personas mayores. El callbot hace llamadas de voz con Amazon Connect: avisa a la familia ante una alerta, comprueba cómo está la persona mayor y conversa con ella. Se identifica siempre como asistente automático, no da consejos médicos y deriva al 112 ante una urgencia.

La infraestructura (plantillas SAM y guía de despliegue) está en el repo [vita-aws-infra-callbot](https://github.com/vitaplusspain-code/vita-aws-infra-callbot).

## Por dónde empiezo

| Quiero… | Documento |
|---|---|
| Integrar la web o el backend de VitaPlus | [Manual de integración](docs/manual-integracion.md) y [contrato de la API](docs/contrato-api.md) |
| Probar una llamada desde mi terminal, sin saber programar | [Guía de pruebas por terminal](docs/guia-pruebas-terminal.md) |
| Llamar a cualquier número con mi sesión SSO (administrador de AWS de VitaPlus) | [Guía de pruebas con SSO](docs/guia-pruebas-sso-administrador.md) |
| Desplegar | [`docs/DESPLIEGUE.md` del repo de infra](https://github.com/vitaplusspain-code/vita-aws-infra-callbot/blob/main/docs/DESPLIEGUE.md) |
| Importar los flujos de Connect | [Aviso](connect/flujo-aviso.md), [check-in con Lex](connect/flujo-checkin.md) y [check-in con Nova Sonic](connect/nova/flujo-checkin-nova.md) |
| Entender el escalado y las llamadas sin contestar | [Escalado al familiar](docs/escalado-familiar.md) y [llamada no contestada](docs/llamada-no-contestada.md) |
| Ver la demo | [Frontal de demo](demo/README.md) |

## Los tres carriles

| Carril | Se activa con | A quién llama | Qué hace |
|---|---|---|---|
| `comprobacion` | Alerta de caída, inactividad o salida de zona | A la persona mayor y, si procede, a su familiar | Pregunta si está bien (protocolos P2, P3 y P4) |
| `emergencia` | Alerta SOS | Al familiar de prioridad 1 | Le cuenta el caso con una voz de Polly |
| `compania` | El horario (campos `call_time` y `call_days` del perfil) | A la persona mayor | Conversa con ella |

- Los protocolos se activan con el parámetro `ProtocolosActivos` (`P2,P3,P4`). Sin él, la alerta avisa directamente al familiar.
- El aviso por llamada no contestada necesita además `FinLlamadaActiva=true` (ver [llamada no contestada](docs/llamada-no-contestada.md)).
- La conversación de compañía tiene dos modos (`ModoCheckin`): `guion` (Lex y Polly, por defecto) y `nova` (voz a voz con Nova Sonic).

## Entradas

| Entrada | Uso | Código |
|---|---|---|
| SNS, topic `vita-dev-alerts` (eu-west-1) | **Producción** de comprobación y emergencia. Lambda `vita-dev-callbot-avisar-sns`. La suscripción la crea y la filtra VitaPlus | `handlers/avisar_sns.py` |
| `POST /avisos` con `alert_id` | Hace lo mismo que la entrada SNS. Para pruebas y para integrar mientras no exista la suscripción | `handlers/lanzar_llamada.py` |
| Horario de EventBridge Scheduler | **Producción** de compañía, sin endpoint. Apagado por defecto (`CheckinEstado`) | `handlers/lanzar_checkin.py` |
| `POST /pruebas` | Demo y botón de la web: los tres carriles. Apagado por defecto (`PruebasActivas`) | `handlers/pruebas.py` |

Las demás Lambdas las invocan AWS o Connect durante la llamada o después de ella:

| Código | Quién lo invoca | Qué hace |
|---|---|---|
| `handlers/conversacion.py` | Lex | Conversación del check-in y de los protocolos |
| `handlers/fin_llamada.py` | EventBridge (fin del contacto) | Cierra llamadas sin conversación y escala |
| `handlers/datos_sesion_nova.py` | Flujo de Nova | Pasa los datos de la persona a la conversación |
| `handlers/herramientas_nova.py` | Flujo de Nova | Recoge la emergencia y la encola |
| `handlers/escalado_nova.py` | La anterior, en asíncrono | Llama al familiar |
| `handlers/extraccion.py` | Contact Lens o S3 | Resume la llamada y guarda los indicadores ([prompt](prompts/extraccion-v1.md)) |

## Estado

La versión 1.1.0 está desplegada en desarrollo y se probó el 16/12/2026: los tres carriles, una emergencia durante una conversación de compañía y la transcripción y el audio en S3. El resumen con Claude Haiku está implementado, pero no se genera hasta rellenar en la cuenta de AWS el formulario de caso de uso de Anthropic en Bedrock. Las versiones 1.1.1 y 1.1.2 solo cambian documentación y comentarios.

## Regiones

| Región | Qué hay |
|---|---|
| `eu-west-1` (Irlanda) | API, entrada por SNS, lanzador y datos (Aurora) |
| `eu-central-1` (Frankfurt) | Amazon Connect y todo lo que Connect invoca (Lex y sus Lambdas, Nova) |

## Estructura

| Carpeta | Contenido |
|---|---|
| `core/` | Lógica pura, sin AWS. Los protocolos están en `core/protocolos/` |
| `adapters/` | Lo único que habla con AWS |
| `handlers/` | Puntos de entrada de las Lambdas |
| `connect/` | Flujos de Amazon Connect (JSON y guía) y, en `nova/`, el de Nova Sonic y su prompt |
| `prompts/` | Prompt de la extracción |
| `demo/` | Frontal de demo en Streamlit y datos de ejemplo |
| `docs/` | Manuales, guías y diseño |
| `events/` | Eventos de ejemplo para `sam local invoke` |
| `scripts/` | Utilidades (rellenar el flujo de Nova) |
| `tests/` | Pruebas con pytest, sin llamadas de red |
| `simulador.py` | Conversación en texto, en local |

## Qué no se sube al repo

Teléfonos, ARN, claves, identificadores de cuenta o de Connect, ni datos de personas reales. Los valores llegan por parámetros del despliegue y variables de entorno. Las copias rellenas van en ficheros `*.local.*`, que git ignora (ver `.gitignore`).

## Entorno local

Requiere Python 3.13.

```bash
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements-dev.txt    # Windows
# .venv/bin/python -m pip install -r requirements-dev.txt      # Linux / macOS
.venv/Scripts/python -m pip install -r requirements-tools.txt  # SAM CLI, opcional
```

- `requirements.txt`: dependencias de la Lambda (las empaqueta `sam build`).
- `requirements-dev.txt`: lo anterior más pruebas y lint.
- `requirements-tools.txt`: SAM CLI, aparte porque fija sus propias versiones de boto3.

## Comprobaciones

Con el entorno virtual activado:

```bash
ruff check .
ruff format --check .
pytest --cov=core --cov=adapters --cov=handlers --cov-fail-under=80
```

Ningún test hace llamadas de red: AWS se simula con `botocore.stub.Stubber` o con dobles. El estilo es PEP 8, con ruff (configuración en `pyproject.toml`).

## Simulador de la conversación

Prueba el guion del check-in sin AWS ni red, desde la raíz del repo:

```bash
.venv/Scripts/python -m simulador                          # Carmen, trato de usted
.venv/Scripts/python -m simulador --nombre Luis --trato tu
.venv/Scripts/python -m simulador --protocolo P2           # llamada de un protocolo (P2, P3 o P4)
```

Imprime lo que diría el callbot, lee tus respuestas y, al terminar, muestra lo que se guardaría. `Ctrl+C` o el fin de la entrada salen sin error. Admite entrada por tubería (una respuesta por línea).
