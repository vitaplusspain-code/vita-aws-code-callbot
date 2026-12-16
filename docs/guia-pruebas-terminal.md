# Guía de pruebas del callbot por terminal

Para el equipo funcional de VitaPlus. No hace falta saber programar: solo copiar y pegar. Aquí está toda la información necesaria.

## 1. Qué es esto y qué se puede probar

Con esta guía lanzas una llamada de prueba del callbot desde tu ordenador, con las mismas reglas que en el servicio real. Solo necesitas PowerShell, que ya viene con Windows, y la clave de acceso que te pasa Francisco.

Es seguro: no se puede escribir ningún número de teléfono. Solo se llama a personas de la base de datos cuyo móvil esté en la lista de números autorizados.

Hay tres carriles (los tres tipos de llamada que se pueden probar):

- `comprobacion`: el callbot llama a la persona mayor para comprobar cómo está, como si el reloj hubiera detectado una caída.
- `emergencia`: se simula un SOS y el callbot llama al familiar de referencia para contarle el caso.
- `compania`: el callbot llama a la persona mayor para una conversación de compañía.

Personas de la demo (son personas mayores inventadas; el móvil que suena es el de quien hace la demo):

| Persona mayor | persona_id | Móvil de | Familiar que recibe la emergencia |
|---|---|---|---|
| Carmen | `d3e00000-0000-4000-8000-000000000011` | Fran | Gabriela |
| Antonio | `d3e00000-0000-4000-8000-000000000012` | Tomás | Gabriela |
| Remedios | `d3e00000-0000-4000-8000-000000000013` | Jaime | Gabriela |
| Dolores | `d3e00000-0000-4000-8000-000000000014` | Gabriela | Gabriela |

## 2. Preparación (una vez cada vez que abras PowerShell)

Francisco te pasa por un canal privado dos datos: la dirección (`<URL_PRUEBAS>`) y la clave. No se reenvían a nadie ni se guardan en ningún documento.

1. Escribe `PowerShell` en el buscador de Windows (junto al botón de inicio) y ábrelo. Sale una ventana azul o negra con texto.
2. Copia este bloque, sustituye `<URL_PRUEBAS>` por la dirección que te pasó Francisco (déjala entre las comillas simples) y pégalo en la ventana con clic derecho:

```powershell
$UrlPruebas = '<URL_PRUEBAS>'
$ClaveSegura = Read-Host 'Pega la clave y pulsa Intro' -AsSecureString
$Puntero = [System.Runtime.InteropServices.Marshal]::SecureStringToBSTR($ClaveSegura)
$ClaveApi = [System.Runtime.InteropServices.Marshal]::PtrToStringBSTR($Puntero)
[System.Runtime.InteropServices.Marshal]::ZeroFreeBSTR($Puntero)
```

3. Cuando pida la clave, pégala con clic derecho y pulsa Intro. No se ve nada al pegar, y es normal.

Si cierras la ventana, repite este paso. La clave no queda guardada en ningún sitio.

## 3. Probar

Antes de lanzar nada, lee la sección 6 y avisa a quien vaya a recibir la llamada.

Copia este bloque entero y pégalo en PowerShell. Solo se cambian dos valores, las dos primeras líneas: la persona (`$persona`) y el carril (`$carril`).

```powershell
$persona = 'd3e00000-0000-4000-8000-000000000014'
$carril = 'compania'
$cuerpo = @{ persona_id = $persona; carril = $carril } | ConvertTo-Json -Compress
try {
    $r = Invoke-RestMethod -Method Post -Uri $UrlPruebas `
        -Headers @{ 'x-api-key' = $ClaveApi } `
        -ContentType 'application/json; charset=utf-8' `
        -Body $cuerpo
    Write-Host "OK: llamada lanzada. Carril: $($r.carril). Resultado: $($r.resultado)" -ForegroundColor Green
} catch {
    $estado = 0
    if ($_.Exception.Response) { $estado = [int]$_.Exception.Response.StatusCode }
    Write-Host "FALLO. Estado HTTP: $estado" -ForegroundColor Red
    if ($_.ErrorDetails.Message) { Write-Host $_.ErrorDetails.Message }
    else { Write-Host $_.Exception.Message }
}
```

Si todo va bien, sale en verde `OK: llamada lanzada` y, en unos segundos, suena el móvil. Si sale en rojo, ve a la sección 5.

Ejemplos listos: sustituye solo las dos primeras líneas del bloque por las de uno de estos.

Comprobación a Carmen (suena el móvil de Fran):

```powershell
$persona = 'd3e00000-0000-4000-8000-000000000011'
$carril = 'comprobacion'
```

Emergencia de Dolores (suena el móvil de Gabriela):

```powershell
$persona = 'd3e00000-0000-4000-8000-000000000014'
$carril = 'emergencia'
```

Compañía a Antonio (suena el móvil de Tomás):

```powershell
$persona = 'd3e00000-0000-4000-8000-000000000012'
$carril = 'compania'
```

## 4. Qué esperar en cada carril

| Carril | Quién recibe la llamada | Qué oye |
|---|---|---|
| `comprobacion` | La persona mayor (el móvil de quien hace la demo) | Un asistente automático que se identifica y le pregunta cómo está tras la posible caída. Si no contesta o necesita ayuda, se avisa a su familiar. |
| `emergencia` | El familiar de referencia (en la demo, Gabriela) | Una voz automática que se identifica como asistente, le cuenta que ha saltado una alerta de SOS de la persona mayor y le recuerda que ante una urgencia llame al 112. |
| `compania` | La persona mayor (el móvil de quien hace la demo) | Una conversación libre y cercana con una voz automática, que se identifica como asistente. No da consejos médicos y deriva al 112 si hay una urgencia. |

Notas:

- El carril `comprobacion` necesita que el protocolo de caídas esté activo; si no lo está, da error (ver sección 5).
- Solo cuenta una llamada a la vez por persona.
- Las tres respuestas correctas llegan con el estado 202 y el texto `lanzada`; el teléfono tarda unos segundos en sonar.

## 5. Si falla

Todos los errores tienen un estado HTTP (un número) y, casi siempre, un `codigo`. Apúntalos y, si no sabes qué hacer, avisa a Francisco con una captura de la ventana.

| Estado | Qué sale | Qué significa | Qué hacer |
|---|---|---|---|
| 403 | `Forbidden` (sin `codigo`) | La clave es incorrecta o está mal pegada | Repite la sección 2 y vuelve a pegar la clave. Si sigue igual, avisa a Francisco. |
| 403 | `telefono_no_permitido` | Esa persona no está en la lista de números autorizados | No insistas: avisa a Francisco. |
| 400 | `aviso_invalido` | Falta algo o hay un error al pegar | Vuelve a copiar el bloque entero y revisa las dos primeras líneas. |
| 400 | `persona_no_encontrada` | El `persona_id` no existe | Cópialo otra vez de la tabla de la sección 1. |
| 409 | `llamada_en_curso` | La persona ya tiene una llamada abierta | Espera unos minutos y reintenta. |
| 409 | `compania_ya_hecha_hoy` | Ya se ha hecho hoy la llamada de compañía | Avisa a Francisco. |
| 409 | `carril_no_disponible` | Ese carril no se puede probar ahora | Avisa a Francisco. |
| 429 | Sin `codigo` | Has agotado el cupo diario: 20 peticiones al día, compartidas con el resto de avisos | Espera al día siguiente o pide a Francisco que lo revise. |
| 503 | `llamadas_desactivadas` | Las llamadas están apagadas a propósito | Avisa a Francisco: no es un fallo tuyo. |
| 503 | `pruebas_desactivadas` | Las pruebas están apagadas a propósito | Avisa a Francisco: no es un fallo tuyo. |
| 500 | `error_base_datos` en la primera prueba del día o tras un rato sin usarlo | La base de datos de pruebas estaba dormida y no le ha dado tiempo a despertar | Espera 30 segundos y repite la misma prueba. Si vuelve a fallar, avisa a Francisco. |
| 500 | `error_base_datos` (otra vez), `error_connect`, `error_configuracion` o `error_interno` | Fallo del servicio | Avisa a Francisco. |

Si sale un estado HTTP 0, no hay conexión o la dirección está mal escrita: revisa la sección 2.

En cualquier otro caso, la regla es sencilla: avisar a Francisco.

## 6. Avisos

- Avisa siempre antes de llamar a alguien. Cada prueba hace sonar un móvil de verdad.
- No pruebes el carril `emergencia` en directo hasta que Francisco te confirme que está desplegada la nueva versión con las emergencias de Nova.
- Cada petición cuenta para el cupo diario. No repitas pruebas en bucle.
- No reenvíes la dirección ni la clave: si se te ha escapado, avisa a Francisco para que la cambie.

Si eres administrador de la cuenta de AWS y necesitas llamar a un número que no está en la lista, tienes la [guía con SSO](guia-pruebas-sso-administrador.md).
