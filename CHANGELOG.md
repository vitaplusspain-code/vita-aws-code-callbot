# Changelog

## 1.0.0 (sin publicar)

Cierre de la fase 1 (MVP). Pareja de `vita-aws-infra-callbot` 1.0.0.

- **Hito 1, avisos de alerta:** SOS y caída llegan por `POST /avisos` o por el topic SNS y Amazon Connect llama al familiar con una voz de Polly.
- **Hito 2, check-in P7 v2:** conversación diaria con el mayor (ánimo, sueño, incidentes y comida), con repreguntas, propuesta de actividad y guardado de observaciones y señales de riesgo en Aurora.
- **Protocolos P2, P3 y P4:** el aviso de alerta pasa antes por una conversación con la persona, con escalado al familiar (E1 y E2) y validación humana. Se activan con `ProtocolosActivos`; vacío, el aviso es directo.
- **Fin de llamada:** el estado final de cada llamada se registra y la llamada no contestada se detecta para escalar (`FinLlamadaActiva`).
- **Frontal de demo en Streamlit** (`demo/`): lanza avisos y check-ins y muestra el estado de la llamada y de los protocolos.
- **Guardarraíles:** el mensaje se identifica como asistente automático, no da consejos médicos y deriva al 112 ante urgencia. Lista blanca de teléfonos e interruptor `LlamadasActivas`.
