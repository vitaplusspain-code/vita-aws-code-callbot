-- nombres-familiares-demo.sql
-- Pone a los 3 familiares de la demo su nombre real (el que dice la voz al
-- familiar sale de callbot_contact.display_name, sin parentesis).
-- Solo hace UPDATE de callbot_contact, acotado por account_id y person_id; no
-- toca telefonos ni lleva huecos <MOVIL_...>. Sirve para quien ya cargo
-- datos-demo.sql con los nombres antiguos (Marta, Luis, Pilar).
--
-- Ids fijos (coinciden con demo/personas.py y datos-demo.sql):
--   21 / 11  Fran   (familiar de Carmen)
--   22 / 12  Tomas  (familiar de Antonio)
--   23 / 13  Jaime  (familiar de Remedios)
--
-- Reaplicable: fija el mismo valor cada vez. Se aplica con scripts/aplicar_sql.py
-- (repo de infra), en una transaccion (ver demo/README.md).
-- Sin cast con dos puntos dobles (la Data API los lee como parametro): CAST.

UPDATE callbot.callbot_contact SET display_name = 'Fran' WHERE account_id = CAST('d3e00000-0000-4000-8000-000000000021' AS uuid) AND person_id = CAST('d3e00000-0000-4000-8000-000000000011' AS uuid);

UPDATE callbot.callbot_contact SET display_name = 'Tomás' WHERE account_id = CAST('d3e00000-0000-4000-8000-000000000022' AS uuid) AND person_id = CAST('d3e00000-0000-4000-8000-000000000012' AS uuid);

UPDATE callbot.callbot_contact SET display_name = 'Jaime' WHERE account_id = CAST('d3e00000-0000-4000-8000-000000000023' AS uuid) AND person_id = CAST('d3e00000-0000-4000-8000-000000000013' AS uuid);
