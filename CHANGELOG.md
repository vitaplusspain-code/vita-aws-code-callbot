# Changelog

## 1.1.2 (2026-12-22)

Hotfix de comentarios sobre la 1.1.1. No cambia la lógica: no hay que redesplegar. Pareja de `vita-aws-infra-callbot` 1.1.2.

- **Comentarios:** se nombran roles (VitaPlus, administrador de AWS) en lugar de personas, sin rutas internas.
- **Tests:** uno nuevo evita que vuelvan a aparecer.

## 1.1.1 (2026-12-22)

Hotfix de documentación sobre la 1.1.0. No cambia el código de las Lambdas ni las plantillas: no hay que redesplegar. Pareja de `vita-aws-infra-callbot` 1.1.1.

- **Manual de integración y contrato de la API:** tabla «Qué endpoint uso»; en producción las alertas entran por SNS, y `POST /avisos` queda para pruebas y para integrar mientras no exista la suscripción. Tabla de valores de `resultado` del `202` de `/pruebas`, ejemplo de llamada desde el servidor y cómo obtener la URL y la clave.
- **Correcciones:** el resumen de las llamadas aún no se genera, la transcripción y el audio sí se guardan en S3, el saludo de cada tipo de llamada, la lista blanca en producción y el `rule_id` provisional de la inactividad.
- **Guías de pruebas:** comando `Llamar <persona> <carril>`, que avisa si no se ha pedido la llamada, y sección para que el administrador obtenga la URL y la clave con SSO.
- **README y documentos técnicos:** al día con la 1.1.0.
- **Tests:** comprueban que el manual, el contrato y la guía de terminal coinciden con el código.

## 1.1.0 (2026-12-16)

Conversación libre con Nova Sonic y cierre de la fase de pruebas del MVP. Pareja de `vita-aws-infra-callbot` 1.1.0.

- **Conversación libre con Lupe (Nova Sonic en Amazon Connect):** flujo `connect/nova/`, modo de check-in `nova` y datos de la persona (nombre, trato, gustos y rutinas) escritos en la sesión del agente al empezar la llamada.
- **Prompt v2 con guardarraíles:** se identifica como asistente, respeta el trato, no da consejos médicos ni dosis (frase fija), deriva al 112 o al 024 y no cambia de papel aunque se lo pidan.
- **Emergencia en segundo plano:** la herramienta `emergencia` encola `nova-escalado`, que despierta Aurora, reintenta y llama al familiar de prioridad 1 con un `ClientToken` estable (sin llamadas duplicadas). El flujo solo dice que se avisa a la familia cuando el aviso está en curso.
- **Resumen al colgar:** Contact Lens dispara la extracción, que resume la llamada con Claude Haiku (Bedrock) y la guarda en `callbot_checkin`. Requiere el formulario de caso de uso de Anthropic en la cuenta.
- **`POST /pruebas`:** prueba los tres carriles (`comprobacion`, `emergencia` y `compania`) con la clave de la API, solo con personas de la base cuyo móvil está en la lista blanca.
- **Datos de la demo:** Gabriela como familiar de prioridad 1 y Dolores como persona mayor nueva (`demo/correccion-gabriela-1-1-0.sql`).
- **Documentación:** `docs/manual-integracion.md`, `docs/guia-pruebas-terminal.md` y `docs/guia-pruebas-sso-administrador.md`.

## 1.0.1 (2026-12-09)

Hotfix sobre la 1.0.0. Pareja de `vita-aws-infra-callbot` 1.0.1.

- **Sin límites de hora en el MVP (decisión 60):** el lanzador del check-in llama a cualquier hora y P3 también llama a la persona de noche. Las horas siguen siendo configurables (`FRANJA_HORA_INICIO`, `FRANJA_HORA_FIN`, `NOCHE_P3_ACTIVA`, `INICIO_NOCHE` y `FIN_NOCHE`) para volver a ponerlas en producción.
- **Falla cerrado:** una hora presente pero inválida, o un inicio no menor que el fin, deja la franja de producción (09:00 a 20:45) en lugar de las 24 h, y una `NOCHE_P3_ACTIVA` inválida respeta la noche. Se anota como error en el log.
- **Demo:** las personas en reposo tienen `call_time` vacío (no se llaman a ninguna hora), el recuadro «Qué funciona hoy y qué falta» y el hito 2 pasa a llamarse «Llamada del abuelit@».

## 1.0.0 (2026-11-29)

Cierre de la fase 1 (MVP). Pareja de `vita-aws-infra-callbot` 1.0.0.

- **Hito 1, avisos de alerta:** SOS y caída llegan por `POST /avisos` o por el topic SNS y Amazon Connect llama al familiar con una voz de Polly.
- **Hito 2, check-in P7 v2:** conversación diaria con el mayor (ánimo, sueño, incidentes y comida), con repreguntas, propuesta de actividad y guardado de observaciones y señales de riesgo en Aurora.
- **Protocolos P2, P3 y P4:** el aviso de alerta pasa antes por una conversación con la persona, con escalado al familiar (E1 y E2) y validación humana. Se activan con `ProtocolosActivos`; vacío, el aviso es directo.
- **Fin de llamada:** el estado final de cada llamada se registra y la llamada no contestada se detecta para escalar (`FinLlamadaActiva`).
- **Frontal de demo en Streamlit** (`demo/`): lanza avisos y check-ins y muestra el estado de la llamada y de los protocolos.
- **Guardarraíles:** el mensaje se identifica como asistente automático, no da consejos médicos y deriva al 112 ante urgencia. Lista blanca de teléfonos e interruptor `LlamadasActivas`.
