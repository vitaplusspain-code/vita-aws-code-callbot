-- datos-demo.sql
-- Datos INVENTADOS para el frontal de demo (demo/app.py) en el esquema callbot.
-- Cuatro personas mayores inventadas; los familiares son las 4 personas reales de la demo.
-- Se carga despues de 0013_callbot_esquema.sql y de la migracion que anade
-- callbot_open_alert.detail, con scripts/aplicar_sql.py (ver demo/README.md).
--
-- Este fichero NO lleva datos reales. Antes de cargarlo, haz una copia
-- datos-demo.local.sql (ignorada por git) y sustituye con "Reemplazar todo" los
-- huecos (las comillas ya estan puestas). Si queda alguno, aplicar_sql.py se niega
-- a ejecutar (--dry-run los lista):
--   <MOVIL_FRANCISCO>  movil de Fran (formato +34...), en Carmen y en Fran.
--   <MOVIL_TOMAS>      movil de Tomas, en Antonio y en Tomas.
--   <MOVIL_JAIME>      movil de Jaime, en Remedios y en Jaime.
--   <MOVIL_GABRIELA>  movil de Gabriela, en Dolores y como contacto de todas.
-- Los cuatro deben estar en ListaBlanca y sus duenos haber dado el OK.
--
-- Ids fijos (coinciden con demo/personas.py):
--   mayores   d3e00000-0000-4000-8000-0000000000{11,12,13,14}  Carmen, Antonio, Remedios, Dolores
--   familiares d3e00000-0000-4000-8000-0000000000{21,22,23,24} Fran, Tomas, Jaime, Gabriela
-- Gabriela es el contacto de aviso de prioridad 1 de todas las personas (hito 1,
-- emergencias); Fran, Tomas y Jaime son de prioridad 2 y comparten movil con su
-- persona mayor. Dolores (14, de usted) tiene el movil de Gabriela.
--
-- ATENCION: NO recargar datos-demo.sql sobre la base actual (ya cargada con la demo
-- anterior): los ON CONFLICT DO NOTHING taparian los cambios (Gabriela no entraria
-- en prioridad 1). Usa correccion-gabriela-1-1-0.sql.
-- Reaplicable: ON CONFLICT DO NOTHING (o WHERE NOT EXISTS en el consentimiento).
-- Si cambias un movil despues de cargarlo, no se actualiza: borra esas filas antes.
-- Todas las personas arrancan en reposo: call_time NULL (el lanzador no llama a quien no tiene hora):
-- nadie recibe llamadas por si solo; el frontal pone la hora de la elegida en
-- "ahora" y deja las demas en reposo.
-- Sin cast con dos puntos dobles (la Data API los lee como parametro): CAST.

-- Personas mayores.
INSERT INTO callbot.callbot_person (id, given_name, family_name, timezone, admin_account_id) VALUES (CAST('d3e00000-0000-4000-8000-000000000011' AS uuid), 'Carmen', 'Demo (demo)', 'Europe/Madrid', CAST('d3e00000-0000-4000-8000-000000000021' AS uuid)) ON CONFLICT DO NOTHING;

INSERT INTO callbot.callbot_person (id, given_name, family_name, timezone, admin_account_id) VALUES (CAST('d3e00000-0000-4000-8000-000000000012' AS uuid), 'Antonio', 'Demo (demo)', 'Europe/Madrid', CAST('d3e00000-0000-4000-8000-000000000022' AS uuid)) ON CONFLICT DO NOTHING;

INSERT INTO callbot.callbot_person (id, given_name, family_name, timezone, admin_account_id) VALUES (CAST('d3e00000-0000-4000-8000-000000000013' AS uuid), 'Remedios', 'Demo (demo)', 'Europe/Madrid', CAST('d3e00000-0000-4000-8000-000000000023' AS uuid)) ON CONFLICT DO NOTHING;

INSERT INTO callbot.callbot_person (id, given_name, family_name, timezone, admin_account_id) VALUES (CAST('d3e00000-0000-4000-8000-000000000014' AS uuid), 'Dolores', 'Demo (demo)', 'Europe/Madrid', CAST('d3e00000-0000-4000-8000-000000000024' AS uuid)) ON CONFLICT DO NOTHING;

-- Familiares (cuentas de demo; la voz lee display_name tal cual).
INSERT INTO callbot.callbot_contact (account_id, display_name, person_id, role) VALUES (CAST('d3e00000-0000-4000-8000-000000000021' AS uuid), 'Fran', CAST('d3e00000-0000-4000-8000-000000000011' AS uuid), 'family') ON CONFLICT DO NOTHING;

INSERT INTO callbot.callbot_contact (account_id, display_name, person_id, role) VALUES (CAST('d3e00000-0000-4000-8000-000000000022' AS uuid), 'Tomás', CAST('d3e00000-0000-4000-8000-000000000012' AS uuid), 'family') ON CONFLICT DO NOTHING;

INSERT INTO callbot.callbot_contact (account_id, display_name, person_id, role) VALUES (CAST('d3e00000-0000-4000-8000-000000000023' AS uuid), 'Jaime', CAST('d3e00000-0000-4000-8000-000000000013' AS uuid), 'family') ON CONFLICT DO NOTHING;

INSERT INTO callbot.callbot_contact (account_id, display_name, person_id, role) VALUES (CAST('d3e00000-0000-4000-8000-000000000024' AS uuid), 'Gabriela', CAST('d3e00000-0000-4000-8000-000000000011' AS uuid), 'family') ON CONFLICT DO NOTHING;

INSERT INTO callbot.callbot_contact (account_id, display_name, person_id, role) VALUES (CAST('d3e00000-0000-4000-8000-000000000024' AS uuid), 'Gabriela', CAST('d3e00000-0000-4000-8000-000000000012' AS uuid), 'family') ON CONFLICT DO NOTHING;

INSERT INTO callbot.callbot_contact (account_id, display_name, person_id, role) VALUES (CAST('d3e00000-0000-4000-8000-000000000024' AS uuid), 'Gabriela', CAST('d3e00000-0000-4000-8000-000000000013' AS uuid), 'family') ON CONFLICT DO NOTHING;

INSERT INTO callbot.callbot_contact (account_id, display_name, person_id, role) VALUES (CAST('d3e00000-0000-4000-8000-000000000024' AS uuid), 'Gabriela', CAST('d3e00000-0000-4000-8000-000000000014' AS uuid), 'family') ON CONFLICT DO NOTHING;

-- Resumen diario de hoy, distinto en cada carril: Carmen activa, Antonio con poca
-- actividad y mucho tiempo inactivo, Remedios sale a pasear.
INSERT INTO callbot.callbot_daily_summary (person_id, day, steps, outings, away_minutes, inactive_minutes, sleep_minutes, coverage_hours, updated_at) VALUES (CAST('d3e00000-0000-4000-8000-000000000011' AS uuid), CAST(now() AT TIME ZONE 'Europe/Madrid' AS date), 5200, 2, 80, 180, 450, 14.5, now()) ON CONFLICT DO NOTHING;

INSERT INTO callbot.callbot_daily_summary (person_id, day, steps, outings, away_minutes, inactive_minutes, sleep_minutes, coverage_hours, updated_at) VALUES (CAST('d3e00000-0000-4000-8000-000000000012' AS uuid), CAST(now() AT TIME ZONE 'Europe/Madrid' AS date), 600, 0, 0, 480, 330, 12.0, now()) ON CONFLICT DO NOTHING;

INSERT INTO callbot.callbot_daily_summary (person_id, day, steps, outings, away_minutes, inactive_minutes, sleep_minutes, coverage_hours, updated_at) VALUES (CAST('d3e00000-0000-4000-8000-000000000013' AS uuid), CAST(now() AT TIME ZONE 'Europe/Madrid' AS date), 3400, 1, 45, 300, 400, 14.0, now()) ON CONFLICT DO NOTHING;

INSERT INTO callbot.callbot_daily_summary (person_id, day, steps, outings, away_minutes, inactive_minutes, sleep_minutes, coverage_hours, updated_at) VALUES (CAST('d3e00000-0000-4000-8000-000000000014' AS uuid), CAST(now() AT TIME ZONE 'Europe/Madrid' AS date), 4100, 1, 60, 240, 420, 13.0, now()) ON CONFLICT DO NOTHING;

-- Fichas de llamada: trato, intereses y movil distintos (call_days NULL = todos los dias).
INSERT INTO callbot.callbot_profile (person_id, mobile_e164, call_time, call_days, address_form, interests) VALUES (CAST('d3e00000-0000-4000-8000-000000000011' AS uuid), '<MOVIL_FRANCISCO>', NULL, NULL, 'usted', 'la huerta, el bingo y sus nietos') ON CONFLICT DO NOTHING;

INSERT INTO callbot.callbot_profile (person_id, mobile_e164, call_time, call_days, address_form, interests) VALUES (CAST('d3e00000-0000-4000-8000-000000000012' AS uuid), '<MOVIL_TOMAS>', NULL, NULL, 'tu', 'el futbol, el domino y el mus') ON CONFLICT DO NOTHING;

INSERT INTO callbot.callbot_profile (person_id, mobile_e164, call_time, call_days, address_form, interests) VALUES (CAST('d3e00000-0000-4000-8000-000000000013' AS uuid), '<MOVIL_JAIME>', NULL, NULL, 'usted', 'la costura, la radio y sus geranios') ON CONFLICT DO NOTHING;

INSERT INTO callbot.callbot_profile (person_id, mobile_e164, call_time, call_days, address_form, interests) VALUES (CAST('d3e00000-0000-4000-8000-000000000014' AS uuid), '<MOVIL_GABRIELA>', NULL, NULL, 'usted', 'el paseo, los crucigramas y sus plantas') ON CONFLICT DO NOTHING;

-- Contactos de aviso (hito 1): Gabriela, prioridad 1, en las cuatro; Fran, Tomas y Jaime, prioridad 2.
INSERT INTO callbot.callbot_alert_contact (person_id, account_id, priority, phone_e164) VALUES (CAST('d3e00000-0000-4000-8000-000000000011' AS uuid), CAST('d3e00000-0000-4000-8000-000000000021' AS uuid), 2, '<MOVIL_FRANCISCO>') ON CONFLICT DO NOTHING;

INSERT INTO callbot.callbot_alert_contact (person_id, account_id, priority, phone_e164) VALUES (CAST('d3e00000-0000-4000-8000-000000000012' AS uuid), CAST('d3e00000-0000-4000-8000-000000000022' AS uuid), 2, '<MOVIL_TOMAS>') ON CONFLICT DO NOTHING;

INSERT INTO callbot.callbot_alert_contact (person_id, account_id, priority, phone_e164) VALUES (CAST('d3e00000-0000-4000-8000-000000000013' AS uuid), CAST('d3e00000-0000-4000-8000-000000000023' AS uuid), 2, '<MOVIL_JAIME>') ON CONFLICT DO NOTHING;

INSERT INTO callbot.callbot_alert_contact (person_id, account_id, priority, phone_e164) VALUES (CAST('d3e00000-0000-4000-8000-000000000011' AS uuid), CAST('d3e00000-0000-4000-8000-000000000024' AS uuid), 1, '<MOVIL_GABRIELA>') ON CONFLICT DO NOTHING;

INSERT INTO callbot.callbot_alert_contact (person_id, account_id, priority, phone_e164) VALUES (CAST('d3e00000-0000-4000-8000-000000000012' AS uuid), CAST('d3e00000-0000-4000-8000-000000000024' AS uuid), 1, '<MOVIL_GABRIELA>') ON CONFLICT DO NOTHING;

INSERT INTO callbot.callbot_alert_contact (person_id, account_id, priority, phone_e164) VALUES (CAST('d3e00000-0000-4000-8000-000000000013' AS uuid), CAST('d3e00000-0000-4000-8000-000000000024' AS uuid), 1, '<MOVIL_GABRIELA>') ON CONFLICT DO NOTHING;

INSERT INTO callbot.callbot_alert_contact (person_id, account_id, priority, phone_e164) VALUES (CAST('d3e00000-0000-4000-8000-000000000014' AS uuid), CAST('d3e00000-0000-4000-8000-000000000024' AS uuid), 1, '<MOVIL_GABRIELA>') ON CONFLICT DO NOTHING;

-- Consentimientos de demo (method = 'test': no son consentimientos reales).
INSERT INTO callbot.callbot_consent (person_id, scope, granted, text_version, method) SELECT p.id, s.scope, true, 'demo-frontal', 'test' FROM (VALUES (CAST('d3e00000-0000-4000-8000-000000000011' AS uuid)), (CAST('d3e00000-0000-4000-8000-000000000012' AS uuid)), (CAST('d3e00000-0000-4000-8000-000000000013' AS uuid)), (CAST('d3e00000-0000-4000-8000-000000000014' AS uuid))) AS p (id) CROSS JOIN (VALUES ('calls'), ('transcript'), ('share_with_family'), ('alert_calls')) AS s (scope) WHERE NOT EXISTS (SELECT 1 FROM callbot.callbot_consent c WHERE c.person_id = p.id AND c.scope = s.scope AND c.method = 'test' AND c.text_version = 'demo-frontal');

-- Catalogo de indicadores (los mismos que datos-prueba-mvp.sql; no pisa los existentes).
INSERT INTO callbot.callbot_indicator (code, description, value_type, allowed_values, frequency_days) VALUES ('animo_hoy', 'Como dice que esta hoy', 'enum', CAST(ARRAY['bien', 'regular', 'mal'] AS text[]), NULL) ON CONFLICT DO NOTHING;

INSERT INTO callbot.callbot_indicator (code, description, value_type, allowed_values, frequency_days) VALUES ('animo_semana', 'Como dice que le ha ido la semana', 'enum', CAST(ARRAY['bien', 'regular', 'mal'] AS text[]), 7) ON CONFLICT DO NOTHING;

INSERT INTO callbot.callbot_indicator (code, description, value_type, allowed_values, frequency_days) VALUES ('comida_tomada', 'Si dice que ha comido', 'enum', CAST(ARRAY['si', 'no'] AS text[]), NULL) ON CONFLICT DO NOTHING;

INSERT INTO callbot.callbot_indicator (code, description, value_type, allowed_values, frequency_days) VALUES ('que_ha_comido', 'Que dice que ha comido, resumido', 'text', NULL, NULL) ON CONFLICT DO NOTHING;

-- Indicadores de la conversacion diaria (P7, checkin-v2); los mismos que datos-indicadores-p7.sql del repo de infra.
INSERT INTO callbot.callbot_indicator (code, description, value_type, allowed_values, frequency_days) VALUES ('sueno', 'Como dice que ha dormido ultimamente', 'enum', CAST(ARRAY['bien', 'regular', 'mal'] AS text[]), NULL) ON CONFLICT DO NOTHING;

INSERT INTO callbot.callbot_indicator (code, description, value_type, allowed_values, frequency_days) VALUES ('incidente', 'Si dice que ha tenido un susto, una caida o necesita ayuda', 'enum', CAST(ARRAY['si', 'no'] AS text[]), NULL) ON CONFLICT DO NOTHING;

INSERT INTO callbot.callbot_indicator (code, description, value_type, allowed_values, frequency_days) VALUES ('incidente_detalle', 'Que dice que ha pasado (susto, caida o ayuda que necesita), resumido', 'text', NULL, NULL) ON CONFLICT DO NOTHING;

INSERT INTO callbot.callbot_indicator (code, description, value_type, allowed_values, frequency_days) VALUES ('comida_cantidad', 'Matiz de cantidad si dice que ha comido poco', 'enum', CAST(ARRAY['poco', 'normal', 'mucho'] AS text[]), NULL) ON CONFLICT DO NOTHING;

INSERT INTO callbot.callbot_indicator (code, description, value_type, allowed_values, frequency_days) VALUES ('soledad', 'Si expresa soledad (sola, nadie la llama o la visita)', 'enum', CAST(ARRAY['si', 'no'] AS text[]), NULL) ON CONFLICT DO NOTHING;

-- Arbol de seguimiento (decision 51): motivo en texto libre si contesta regular o mal.
INSERT INTO callbot.callbot_indicator (code, description, value_type, allowed_values, frequency_days) VALUES ('animo_motivo', 'Que dice que le pasa si no esta bien, resumido', 'text', NULL, NULL) ON CONFLICT DO NOTHING;

INSERT INTO callbot.callbot_indicator (code, description, value_type, allowed_values, frequency_days) VALUES ('sueno_motivo', 'Que dice que no le deja descansar, resumido', 'text', NULL, NULL) ON CONFLICT DO NOTHING;
