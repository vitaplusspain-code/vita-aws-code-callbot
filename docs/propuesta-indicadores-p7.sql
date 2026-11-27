-- Propuesta: indicadores nuevos del guion checkin-v2 (protocolo P7, conversacion basica).
-- Para que el principal lo mueva a vita-aws-infra-callbot/docs/bbdd/ (este repo no toca infra).
-- Mismo estilo que datos-prueba-mvp.sql. `animo_semana` se queda en el catalogo (ya no
-- se pregunta, pero hay datos). `risk_signal.kind` es texto libre: `needs_help` (incidente
-- leve o peticion de ayuda sin urgencia) no necesita cambio de esquema; el callbot la guarda
-- con action_taken = 'noted' (las urgencias llevan 'emergency_message').

INSERT INTO callbot.callbot_indicator (code, description, value_type, allowed_values, frequency_days) VALUES ('sueno', 'Como dice que ha dormido ultimamente', 'enum', CAST(ARRAY['bien', 'regular', 'mal'] AS text[]), NULL) ON CONFLICT DO NOTHING;

INSERT INTO callbot.callbot_indicator (code, description, value_type, allowed_values, frequency_days) VALUES ('incidente', 'Si dice que ha tenido un susto, una caida o necesita ayuda', 'enum', CAST(ARRAY['si', 'no'] AS text[]), NULL) ON CONFLICT DO NOTHING;

INSERT INTO callbot.callbot_indicator (code, description, value_type, allowed_values, frequency_days) VALUES ('incidente_detalle', 'Que dice que ha pasado (susto, caida o ayuda que necesita), resumido', 'text', NULL, NULL) ON CONFLICT DO NOTHING;

INSERT INTO callbot.callbot_indicator (code, description, value_type, allowed_values, frequency_days) VALUES ('comida_cantidad', 'Matiz de cantidad si dice que ha comido poco', 'enum', CAST(ARRAY['poco', 'normal', 'mucho'] AS text[]), NULL) ON CONFLICT DO NOTHING;

INSERT INTO callbot.callbot_indicator (code, description, value_type, allowed_values, frequency_days) VALUES ('soledad', 'Si expresa soledad (sola, nadie la llama o la visita)', 'enum', CAST(ARRAY['si', 'no'] AS text[]), NULL) ON CONFLICT DO NOTHING;

-- Arbol de seguimiento (decision 51): motivo en texto libre si contesta regular o mal.
INSERT INTO callbot.callbot_indicator (code, description, value_type, allowed_values, frequency_days) VALUES ('animo_motivo', 'Que dice que le pasa si no esta bien, resumido', 'text', NULL, NULL) ON CONFLICT DO NOTHING;

INSERT INTO callbot.callbot_indicator (code, description, value_type, allowed_values, frequency_days) VALUES ('sueno_motivo', 'Que dice que no le deja descansar, resumido', 'text', NULL, NULL) ON CONFLICT DO NOTHING;
