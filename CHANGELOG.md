# Changelog

## 1.0.1 (sin publicar)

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
