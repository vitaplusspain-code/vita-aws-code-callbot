-- correccion-gabriela-1-1-0.sql
-- Pone al dia la base de la demo actual (datos-demo.sql ya cargado) para la 1.1.0:
--   * el perfil de Antonio (persona 12) pasa al movil de Tomas (tenia el de Fran);
--   * Gabriela (cuenta 24) es el contacto de aviso de prioridad 1 de todas las
--     personas; los antiguos de prioridad 1 (Fran, Tomas, Jaime) pasan a 2;
--   * nueva persona mayor Dolores (14, de usted) con el movil de Gabriela.
-- No borra nada ni pisa los datos de la demo: solo UPDATE acotados e INSERT.
--
-- Huecos (haz una copia correccion-gabriela-1-1-0.local.sql, ignorada por git, y
-- sustituyelos con "Reemplazar todo"; las comillas ya estan puestas). Si queda
-- alguno, aplicar_sql.py se niega a ejecutar (--dry-run los lista):
--   <MOVIL_TOMAS>     movil de Tomas (formato +34...).
--   <MOVIL_GABRIELA>  movil de Gabriela (formato +34...).
-- Los dos deben estar en ListaBlanca y sus duenos haber dado el OK.
--
-- Ids fijos (coinciden con demo/personas.py y datos-demo.sql):
--   mayores    d3e00000-0000-4000-8000-0000000000{11,12,13,14}
--   familiares d3e00000-0000-4000-8000-0000000000{21,22,23,24}  Fran, Tomas, Jaime, Gabriela
--
-- Orden: primero los UPDATE (las prioridades han de liberarse antes por el
-- UNIQUE (person_id, priority)) y despues los INSERT.
-- Reaplicable: los UPDATE fijan el mismo valor y los INSERT llevan ON CONFLICT
-- DO NOTHING o WHERE NOT EXISTS. Se aplica con scripts/aplicar_sql.py (repo de infra).
-- Sin cast con dos puntos dobles (la Data API los lee como parametro): CAST.

-- 1. Movil de Antonio.
UPDATE callbot.callbot_profile SET mobile_e164 = '<MOVIL_TOMAS>', updated_at = now() WHERE person_id = CAST('d3e00000-0000-4000-8000-000000000012' AS uuid);

-- 2. Los antiguos contactos de prioridad 1 pasan a 2.
UPDATE callbot.callbot_alert_contact SET priority = 2, updated_at = now() WHERE person_id = CAST('d3e00000-0000-4000-8000-000000000011' AS uuid) AND account_id = CAST('d3e00000-0000-4000-8000-000000000021' AS uuid);

UPDATE callbot.callbot_alert_contact SET priority = 2, updated_at = now() WHERE person_id = CAST('d3e00000-0000-4000-8000-000000000012' AS uuid) AND account_id = CAST('d3e00000-0000-4000-8000-000000000022' AS uuid);

UPDATE callbot.callbot_alert_contact SET priority = 2, updated_at = now() WHERE person_id = CAST('d3e00000-0000-4000-8000-000000000013' AS uuid) AND account_id = CAST('d3e00000-0000-4000-8000-000000000023' AS uuid);

-- 3. Persona mayor nueva de Gabriela.
INSERT INTO callbot.callbot_person (id, given_name, family_name, timezone, admin_account_id) VALUES (CAST('d3e00000-0000-4000-8000-000000000014' AS uuid), 'Dolores', 'Demo (demo)', 'Europe/Madrid', CAST('d3e00000-0000-4000-8000-000000000024' AS uuid)) ON CONFLICT DO NOTHING;

INSERT INTO callbot.callbot_profile (person_id, mobile_e164, call_time, call_days, address_form, interests) VALUES (CAST('d3e00000-0000-4000-8000-000000000014' AS uuid), '<MOVIL_GABRIELA>', NULL, NULL, 'usted', 'el paseo, los crucigramas y sus plantas') ON CONFLICT DO NOTHING;

INSERT INTO callbot.callbot_daily_summary (person_id, day, steps, outings, away_minutes, inactive_minutes, sleep_minutes, coverage_hours, updated_at) VALUES (CAST('d3e00000-0000-4000-8000-000000000014' AS uuid), CAST(now() AT TIME ZONE 'Europe/Madrid' AS date), 4100, 1, 60, 240, 420, 13.0, now()) ON CONFLICT DO NOTHING;

-- 4. Gabriela, familiar de las cuatro personas (la voz lee display_name tal cual).
INSERT INTO callbot.callbot_contact (account_id, display_name, person_id, role) VALUES (CAST('d3e00000-0000-4000-8000-000000000024' AS uuid), 'Gabriela', CAST('d3e00000-0000-4000-8000-000000000011' AS uuid), 'family') ON CONFLICT DO NOTHING;

INSERT INTO callbot.callbot_contact (account_id, display_name, person_id, role) VALUES (CAST('d3e00000-0000-4000-8000-000000000024' AS uuid), 'Gabriela', CAST('d3e00000-0000-4000-8000-000000000012' AS uuid), 'family') ON CONFLICT DO NOTHING;

INSERT INTO callbot.callbot_contact (account_id, display_name, person_id, role) VALUES (CAST('d3e00000-0000-4000-8000-000000000024' AS uuid), 'Gabriela', CAST('d3e00000-0000-4000-8000-000000000013' AS uuid), 'family') ON CONFLICT DO NOTHING;

INSERT INTO callbot.callbot_contact (account_id, display_name, person_id, role) VALUES (CAST('d3e00000-0000-4000-8000-000000000024' AS uuid), 'Gabriela', CAST('d3e00000-0000-4000-8000-000000000014' AS uuid), 'family') ON CONFLICT DO NOTHING;

-- 5. Gabriela, contacto de aviso de prioridad 1 de las cuatro.
INSERT INTO callbot.callbot_alert_contact (person_id, account_id, priority, phone_e164) VALUES (CAST('d3e00000-0000-4000-8000-000000000011' AS uuid), CAST('d3e00000-0000-4000-8000-000000000024' AS uuid), 1, '<MOVIL_GABRIELA>') ON CONFLICT DO NOTHING;

INSERT INTO callbot.callbot_alert_contact (person_id, account_id, priority, phone_e164) VALUES (CAST('d3e00000-0000-4000-8000-000000000012' AS uuid), CAST('d3e00000-0000-4000-8000-000000000024' AS uuid), 1, '<MOVIL_GABRIELA>') ON CONFLICT DO NOTHING;

INSERT INTO callbot.callbot_alert_contact (person_id, account_id, priority, phone_e164) VALUES (CAST('d3e00000-0000-4000-8000-000000000013' AS uuid), CAST('d3e00000-0000-4000-8000-000000000024' AS uuid), 1, '<MOVIL_GABRIELA>') ON CONFLICT DO NOTHING;

INSERT INTO callbot.callbot_alert_contact (person_id, account_id, priority, phone_e164) VALUES (CAST('d3e00000-0000-4000-8000-000000000014' AS uuid), CAST('d3e00000-0000-4000-8000-000000000024' AS uuid), 1, '<MOVIL_GABRIELA>') ON CONFLICT DO NOTHING;

-- 6. Consentimientos de demo de Dolores (method = 'test': no son reales).
INSERT INTO callbot.callbot_consent (person_id, scope, granted, text_version, method) SELECT p.id, s.scope, true, 'demo-frontal', 'test' FROM (VALUES (CAST('d3e00000-0000-4000-8000-000000000014' AS uuid))) AS p (id) CROSS JOIN (VALUES ('calls'), ('transcript'), ('share_with_family'), ('alert_calls')) AS s (scope) WHERE NOT EXISTS (SELECT 1 FROM callbot.callbot_consent c WHERE c.person_id = p.id AND c.scope = s.scope AND c.method = 'test' AND c.text_version = 'demo-frontal');
