# Frontal de demo del callbot

Pantalla de Streamlit para lanzar los dos hitos y los protocolos P2 a P4 contra el AWS real de `vita-dev`. Cada botón hace sonar un móvil de verdad.

Es una herramienta del equipo del callbot: necesita los datos de la base de dev y la clave de la API. Para hacer pruebas desde VitaPlus no hace falta: usa [la guía por terminal](../docs/guia-pruebas-terminal.md) o [la guía del administrador](../docs/guia-pruebas-sso-administrador.md).


- **Hito 1, Aviso urgente al familiar:** crea una alerta nueva (SOS o caída) en `callbot.callbot_open_alert` y llama a `POST {CALLBOT_API_URL}/avisos` con la clave de API. El API siempre responde 202, así que lo que de verdad pasó se ve en el estado (`callbot_call`).
- **Hito 2, Llamada de compañía:** pone la hora de llamada de la persona elegida en «ahora» (Madrid), borra su check-in de hoy e invoca la Lambda del lanzador. Después enseña lo que se va guardando (observaciones, señales de riesgo y resumen).

- **P2 Posible caída, P3 Inactividad prolongada, P4 Salida de la zona habitual** (necesitan la migración `0015` aplicada en Aurora; sin ella el panel falla al leer las columnas nuevas): inserta en `callbot.callbot_open_alert` una alerta simulada (id nuevo cada vez) y llama a `POST {CALLBOT_API_URL}/avisos`, igual que el hito 1. `rule_id`, gravedad y `detail` de cada una:

  | Opción | `rule_id` | `severity` | `detail` |
  |---|---|---|---|
  | P2 | `watch_alarm` | `critical` | `{"kind": "fall"}` |
  | P3 | `inactivity` (provisional, pendiente de confirmar con el administrador de AWS de VitaPlus) | `high` | `{"inactive_minutes": 180}` |
  | P4 | `unexpected_exit` | `high` | `{"zone": "casa"}` |

  Los `rule_id` están en `demo/protocolos.py` y deben coincidir con `core/protocolos/catalogo.py`, y un test lo comprueba.

- **Modo de la llamada de compañía:** lo decide el parámetro `ModoCheckin` del despliegue. Con `guion` llama el check-in con guion; con `nova`, la conversación libre. (`POST /pruebas` con `compania` usa siempre Nova.)
- **Llamadas `nova-v1` (hito 2):** además enseñan resumen, temas de seguimiento, observaciones (indicador, valor y frase) y señales de riesgo, y un desplegable «Transcripción» (turnos Mayor / VITA, solo `CUSTOMER` es el mayor) leído del JSON de Contact Lens en S3; si aún no ha llegado sale un aviso con botón «Refrescar». Con autolesión no se enseña ninguna frase ni la transcripción.
- La transcripción necesita la variable opcional `TRANSCRIPCIONES_BUCKET` (añádela a `demo/.env.local`; sin ella el desplegable no sale) y permiso `s3:GetObject` sobre esa clave.

Las personas mayores y sus datos son inventados; los familiares (Fran, Tomás, Jaime y Gabriela) son quienes hacen la demo, y sus móviles son los únicos datos reales. En pantalla nunca sale un número de teléfono; sí salen las frases literales que dice quien contesta, porque son lo vistoso del hito 2.

## Qué hace con las demás personas de la demo (hito 2)

El lanzador es **global**: llama a cualquier persona de la base de dev que tenga su `call_time` en la ventana (desde su hora hasta 30 min después, franja de las 24 h en el MVP, de 00:00 a 23:59; ver más abajo); lo único que lo limita es la lista blanca de móviles. Para que solo suene el móvil elegido entre las personas de la demo:

- la elegida pasa a `call_time` = hora de la base en Madrid, un minuto antes (con el inicio de la franja como mínimo), y `call_days = NULL` (todos los días); al terminar el lanzador, aunque falle, se devuelve al reposo (`call_time = NULL`);
- las otras tres personas de la demo pasan a `call_time = NULL` (reposo): el lanzador solo lee y reserva perfiles con hora, así que no se las llama a ninguna hora, con cualquier franja (no hace falta migración);
- `datos-demo.sql` ya arranca a las cuatro en reposo (`call_time = NULL`).

En el MVP no hay límites de hora, así que la franja son las 24 h (de 00:00 a 23:59) y la interfaz nunca avisa de «fuera de franja». Se puede estrechar con las variables opcionales `FRANJA_HORA_INICIO` y `FRANJA_HORA_FIN` (`HH:MM`, de 00:00 a 23:59, con el inicio menor que el fin; si no valen, 00:00 y 23:59) en `.env.local`; deben coincidir con los parámetros `FranjaHoraInicio` y `FranjaHoraFin` del despliegue. Con los valores de producción (`FRANJA_HORA_INICIO=09:00` y `FRANJA_HORA_FIN=20:45`), fuera de 09:00 a 20:45 (Madrid) la interfaz avisa y no toca nada. Si ya hay una llamada de hoy de esa persona marcando o en curso, el hito 2 se niega a empezar otra; una llamada sin cerrar desde hace más de 10 minutos (el flujo de Connect falló antes de llegar a la Lambda) sale como «Sin resultado registrado» y no bloquea.

En el hito 1 el flujo de aviso no guarda el resultado de la llamada: la pantalla sondea ~60 s y acaba en «Llamada realizada» (sin duración), sin saber si el familiar contestó o reconoció el aviso. El botón «Llamar» se bloquea 60 s tras cada pulsación (todas las opciones).

## Panel de protocolos (P2, P3 y P4)

**Requiere la migración `0015` aplicada en Aurora** (columnas `protocol_exit`, `escalation`, `escalated_at`, `human_validation_required`, `emergency_recommended` y `parent_call_id`, y los `purpose` `protocol_fall`, `protocol_inactivity` y `protocol_geofence`) y que el despliegue tenga `ProtocolosActivos` con el protocolo elegido (por ejemplo `P2` o `P2,P3,P4`). La pantalla enseña dos carriles:

- **Llamada a {persona}:** estado de la llamada, las observaciones con la frase literal, las señales de riesgo, la salida en lenguaje llano (por ejemplo `fall_cannot_get_up` sale como «Se ha caído y no puede levantarse»), el aviso decidido (sin aviso, aviso o aviso urgente al familiar), si hace falta validación humana y si se recomiendan emergencias (112; no se llama a nadie, solo se registra).
- **Aviso a {familiar}:** la fila hija de la llamada a la persona (`parent_call_id`). Como en el hito 1, no se sabe si contestó: al minuto de aparecer pone «Llamada realizada» y no muestra «Reconocida».

Si al minuto no aparece ninguna fila de protocolo para la alerta, la pantalla avisa: «El despliegue está en modo de aviso directo (ProtocolosActivos vacío)» y enseña solo el aviso directo al familiar. La llamada a la persona y la del familiar comparten `alert_id`, así que el hito 1 y el panel filtran por `purpose` (`alert_notice` para el familiar, `protocol_*` para la persona).

## Preparación (una vez)

Los comandos son de PowerShell, desde `vita-aws-code-callbot/demo/` salvo los de la carga de datos.

1. **Entorno.** Copia `.env.example` a `.env.local` y rellénalo. Son obligatorias `CALLBOT_API_URL`, `CALLBOT_API_KEY`, `DB_CLUSTER_ARN`, `DB_SECRET_ARN`, `DB_NAME`, `LANZADOR_FUNCION`, `AWS_REGION` y `AWS_PROFILE`. `CALLBOT_API_URL` es la URL base del stage (la salida `AvisosUrl` sin el `/avisos` final, por ejemplo `https://xxxx.execute-api.eu-west-1.amazonaws.com/v1`). `AWS_REGION=eu-west-1`, `AWS_PROFILE=vita-dev-callbot`, `LANZADOR_FUNCION=vita-dev-callbot-lanzar-checkin`. Si falta alguna variable, la pantalla lo dice al arrancar. `.env.local` está ignorado por git.
2. **Migración previa y código desplegado.** Hace falta la `0014_alerta_detalle.sql` (columna `callbot_open_alert.detail`) aplicada y la versión 1.1.0 desplegada.
3. **Datos.** Copia `datos-demo.sql` a `datos-demo.local.sql` (también ignorado por git) y, con «Reemplazar todo» en el editor, sustituye `<MOVIL_FRANCISCO>`, `<MOVIL_TOMAS>`, `<MOVIL_JAIME>` y `<MOVIL_GABRIELA>` por los móviles (formato `+34...`). Comprueba que no quedan huecos con `--dry-run` y cárgalo. Desde `vita-aws-infra-callbot/`, en una línea (como en `DESPLIEGUE.md`):

   ```powershell
   ..\vita-aws-code-callbot\.venv\Scripts\python.exe scripts\aplicar_sql.py --resource-arn '<ARN_CLUSTER>' --secret-arn '<ARN_SECRETO>' --database '<BASE>' --fichero ..\vita-aws-code-callbot\demo\datos-demo.local.sql --profile vita-dev-callbot --region eu-west-1
   ```

   Es reaplicable (`ON CONFLICT DO NOTHING`), pero si cambias un móvil después de cargarlo no se actualiza: borra antes esas filas.

### Corrección 1.1.0 (Gabriela y móvil de Antonio)

Para una base que ya tiene la demo cargada, `correccion-gabriela-1-1-0.sql` la pone al día sin borrar nada: corrige el móvil del perfil de Antonio (tenía el de Fran), añade a Dolores (persona 14, de usted) con el móvil de Gabriela, y deja a Gabriela como contacto de aviso de prioridad 1 de las cuatro personas (Fran, Tomás y Jaime pasan a prioridad 2). Es reaplicable. Para cargarla:

1. Copia `correccion-gabriela-1-1-0.sql` a `correccion-gabriela-1-1-0.local.sql` (ignorada por git; no la subas) y sustituye con «Reemplazar todo» `<MOVIL_TOMAS>` y `<MOVIL_GABRIELA>` por los móviles (formato `+34...`).
2. Comprueba con `--dry-run` que no quedan huecos y cárgala con el mismo comando de `aplicar_sql.py` de arriba, cambiando el fichero.
3. Añade el móvil de Gabriela a `ListaBlanca` (pasa a haber 4 móviles) y asegúrate de que ha dado el OK a recibir llamadas.

**No recargues `datos-demo.sql` sobre la base actual: usa la corrección.** Los `ON CONFLICT DO NOTHING` taparían los cambios y Gabriela no entraría en prioridad 1.

Qué significa cada cosa en la demo: la etiqueta del desplegable (Fran, Tomás, Jaime o Gabriela) es quien **recibe la llamada de compañía** (su persona mayor), y Gabriela **recibe el aviso urgente de todas** las personas (prioridad 1). Reaplicar la corrección vuelve a fijar esos valores: Gabriela en prioridad 1 y Fran, Tomás y Jaime en 2, y el móvil de Antonio en el de Tomás.

Las bases nuevas no la necesitan: `datos-demo.sql` ya incluye todo esto (con el hueco extra `<MOVIL_GABRIELA>`).

> **Antes de probar:** los 4 móviles tienen que estar en `ListaBlanca` del despliegue y sus dueños (Fran, Tomás, Jaime y Gabriela) tienen que haber dado el OK a recibir llamadas. Sin lista blanca el lanzador no llama (la pantalla lo avisa) y el aviso se descarta.

## Cada vez que se usa

```powershell
aws sso login --profile vita-dev-callbot
docker compose up --build
```

Abre http://localhost:8501 (el puerto solo escucha en tu ordenador). **Lánzalo siempre con el compose, nunca con `docker run -p 8501:8501`** sin `127.0.0.1:` delante: la pantalla hace llamadas reales y quedaría abierta a toda la red. Si alguna vez hace falta `docker run`, es `-p 127.0.0.1:8501:8501`. Las versiones de Streamlit y boto3 están fijadas en `requirements.txt`.

## SSO dentro de Docker

**Paso previo, siempre antes de levantar el frontal:** `aws sso login --profile vita-dev-callbot`.

El compose monta solo `${USERPROFILE}/.aws/config` en solo lectura (`:ro`), nunca `credentials` ni el resto de `.aws`, y `.aws/sso/cache` **con escritura**: al renovar el token (cada ~1 h) botocore guarda el nuevo ahí, y en solo lectura fallaría con «Read-only file system».

Cuando la sesión caduca, la pantalla dice «La sesión de AWS ha caducado: haz `aws sso login --profile vita-dev-callbot` y recarga la página»; no hace falta reiniciar el contenedor.

## Permisos que necesita el perfil

El perfil `callbot-dev` necesita, además de lo que ya usa `aplicar_sql.py`:

- Data API sobre el clúster: `rds-data:ExecuteStatement` (y `secretsmanager:GetSecretValue` del secreto, que ya usan los Lambdas y `aplicar_sql.py`);
- `lambda:InvokeFunction` sobre `vita-dev-callbot-lanzar-checkin` (hito 2). Sin él, usa `POST /pruebas` con `compania`.

## Cosas a tener en cuenta

- Si el horario del check-in (Scheduler) está encendido, la elegida también podría recibir la llamada del propio horario; la reserva diaria impide duplicados.
- La Data API puede tardar ~15 s si Aurora está pausada: el frontal reintenta solo.
- El hito 2 solo se puede repetir dentro de la franja (en el MVP, a cualquier hora salvo de 23:45 a 00:15, cuando la interfaz no deja lanzar porque la hora de llamada caería en el día anterior); cada pulsación borra el check-in de hoy de esa persona.

## Tests

Desde `vita-aws-code-callbot/` (o el worktree): `.venv\Scripts\python.exe -m pytest tests\demo --cov=acciones --cov=personas --cov=protocolos --cov=vista_nova`. `app.py` no se prueba ni cuenta en la cobertura: es solo la capa fina de Streamlit, que no está en el entorno de tests.
