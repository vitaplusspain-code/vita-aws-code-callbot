-- tuteo-demo.sql
-- Pone el trato de tu (address_form = 'tu') a las 3 personas mayores de la demo,
-- para que VITA les hable de tu en la llamada de compania (hito 2). El trato sale
-- de callbot.callbot_profile.address_form.
-- Solo hace UPDATE de callbot_profile, acotado por person_id; no toca telefonos.
--
-- Ids fijos (coinciden con demo/personas.py y datos-demo.sql):
--   11  Carmen    12  Antonio    13  Remedios
--
-- Reaplicable: fija el mismo valor cada vez. Se aplica con scripts/aplicar_sql.py
-- (repo de infra), lo lanza Francisco (ver demo/README.md).
-- Para deshacerlo: el mismo UPDATE con address_form = 'usted'.
-- Sin cast con dos puntos dobles (la Data API los lee como parametro): CAST.

UPDATE callbot.callbot_profile SET address_form = 'tu' WHERE person_id IN (CAST('d3e00000-0000-4000-8000-000000000011' AS uuid), CAST('d3e00000-0000-4000-8000-000000000012' AS uuid), CAST('d3e00000-0000-4000-8000-000000000013' AS uuid));
