# Guía de pruebas del callbot por terminal

Para el equipo funcional y el administrador de AWS de VitaPlus. No hace falta saber programar: solo copiar y pegar.

## 1. Qué es esto y qué se puede probar

Con esta guía lanzas desde tu ordenador una llamada de prueba del callbot, con las mismas reglas que en el servicio real. Solo necesitas Windows PowerShell, que ya viene con Windows, y dos datos: la dirección y la clave de acceso.

No se puede escribir ningún número de teléfono. Solo se llama a personas de la base de datos cuyo móvil esté en la lista de números autorizados.

Hay tres carriles (los tres tipos de llamada):

- `comprobacion`: el callbot llama a la persona mayor para ver cómo está, como si el reloj hubiera detectado una caída.
- `emergencia`: se simula un SOS y el callbot llama al familiar de referencia para contarle el caso.
- `compania`: el callbot llama a la persona mayor para una conversación de compañía.

Qué móvil suena (las personas mayores son inventadas; los móviles son de quienes hacen la demo):

| Persona mayor | persona_id | `comprobacion` y `compania`: móvil de | `emergencia`: familiar |
|---|---|---|---|
| Carmen | `d3e00000-0000-4000-8000-000000000011` | Fran | Gabriela |
| Antonio | `d3e00000-0000-4000-8000-000000000012` | Tomás | Gabriela |
| Remedios | `d3e00000-0000-4000-8000-000000000013` | Jaime | Gabriela |
| Dolores | `d3e00000-0000-4000-8000-000000000014` | Gabriela | Gabriela |

**El móvil de Gabriela también puede sonar en los otros dos carriles** (ver sección 4). Avísale antes de cualquier prueba.

## 2. Preparación (cada vez que abras PowerShell)

El equipo del callbot te pasa por un canal privado la dirección (`<URL_PRUEBAS>`) y la clave. El administrador de AWS de VitaPlus puede sacarlas él mismo con la guía del administrador, que está en esta misma carpeta. No se reenvían ni se guardan en ningún documento.

Escribe `PowerShell` en el buscador de Windows y abre **Windows PowerShell**. Haz los tres pasos en orden y de uno en uno. Para pegar, haz clic derecho en la ventana.

**Paso 1.** Copia esta línea, sustituye `<URL_PRUEBAS>` por la dirección (déjala entre las comillas simples), pégala y pulsa Intro:

```powershell
$UrlPruebas = '<URL_PRUEBAS>'
```

**Paso 2.** Pega **solo** esta línea y pulsa Intro:

```powershell
$ClaveSegura = Read-Host 'Pega la clave y pulsa Intro' -AsSecureString
```

Cuando la pida, pega la clave y pulsa Intro. No se ve nada o salen asteriscos: es normal.

**Paso 3.** Pega este bloque entero y pulsa Intro. Prepara el comando `Llamar`; todavía no llama a nadie.

```powershell
function Llamar {
    param(
        [Parameter(Mandatory)][ValidateSet('Carmen', 'Antonio', 'Remedios', 'Dolores')][string]$Persona,
        [Parameter(Mandatory)][ValidateSet('comprobacion', 'emergencia', 'compania')][string]$Carril
    )
    if (-not $ClaveSegura -or -not $UrlPruebas -or $UrlPruebas -like '<*') {
        Write-Host 'Falta la dirección o la clave: repite los pasos 1 y 2.' -ForegroundColor Red
        return
    }
    $Ids = @{
        Carmen   = 'd3e00000-0000-4000-8000-000000000011'
        Antonio  = 'd3e00000-0000-4000-8000-000000000012'
        Remedios = 'd3e00000-0000-4000-8000-000000000013'
        Dolores  = 'd3e00000-0000-4000-8000-000000000014'
    }
    $Moviles = @{ Carmen = 'Fran'; Antonio = 'Tomás'; Remedios = 'Jaime'; Dolores = 'Gabriela' }
    $Carril = $Carril.ToLowerInvariant()
    $cuerpo = @{ persona_id = $Ids[$Persona]; carril = $Carril } | ConvertTo-Json -Compress
    $Puntero = [System.Runtime.InteropServices.Marshal]::SecureStringToBSTR($ClaveSegura)
    try {
        $r = Invoke-RestMethod -Method Post -Uri $UrlPruebas `
            -Headers @{ 'x-api-key' = [System.Runtime.InteropServices.Marshal]::PtrToStringBSTR($Puntero) } `
            -ContentType 'application/json; charset=utf-8' `
            -Body $cuerpo
        $directo = @('llamada', 'llamada_sin_registro')
        $protocolo = @('protocolo_llamada', 'protocolo_llamada_sin_registro')
        if ($Carril -eq 'comprobacion' -and $directo -contains $r.resultado) {
            Write-Host "AVISO: no se ha llamado a $Persona. Se ha avisado al familiar: debe sonar el móvil de Gabriela. Resultado: $($r.resultado)" -ForegroundColor Yellow
        } elseif (($directo + $protocolo) -contains $r.resultado) {
            $suena = $Moviles[$Persona]
            if ($Carril -eq 'emergencia') { $suena = 'Gabriela' }
            Write-Host "OK: llamada pedida. Debe sonar el móvil de $suena. Resultado: $($r.resultado)" -ForegroundColor Green
        } else {
            Write-Host "AVISO: no se ha pedido ninguna llamada. Resultado: $($r.resultado) (ver sección 5)" -ForegroundColor Yellow
        }
    } catch {
        $estado = 0
        if ($_.Exception.Response) { $estado = [int]$_.Exception.Response.StatusCode }
        Write-Host "FALLO. Estado HTTP: $estado" -ForegroundColor Red
        if ($_.ErrorDetails.Message) { Write-Host $_.ErrorDetails.Message }
        else { Write-Host $_.Exception.Message }
    } finally {
        [System.Runtime.InteropServices.Marshal]::ZeroFreeBSTR($Puntero)
    }
}
```

Si cierras la ventana, repite los tres pasos. La clave no queda guardada en ningún sitio.

## 3. Probar

**Cada orden hace sonar un móvil de verdad.** Avisa antes a quien vaya a recibir la llamada y a Gabriela.

Escribe `Llamar`, la persona y el carril, y pulsa Intro. Un ejemplo por carril:

```powershell
Llamar Carmen comprobacion
```

Suena el móvil de Fran.

```powershell
Llamar Dolores emergencia
```

Suena el móvil de Gabriela.

```powershell
Llamar Antonio compania
```

Suena el móvil de Tomás.

Pega una sola orden cada vez. En verde, la llamada está pedida y el teléfono suena en unos segundos. En amarillo o rojo, ve a la sección 5.

## 4. Qué esperar en cada carril

| Carril | Quién recibe la llamada | Qué oye |
|---|---|---|
| `comprobacion` | La persona mayor | Un asistente automático que se identifica y le pregunta cómo está tras la posible caída. |
| `emergencia` | El familiar de prioridad 1 (en la demo, Gabriela) | Una voz automática que se identifica como asistente, le cuenta que la persona mayor ha pulsado el botón de emergencia y le recuerda que ante una urgencia llame al 112. |
| `compania` | La persona mayor | Una conversación libre con VITA, una voz automática que se identifica como asistente. No da consejos médicos y deriva al 112 si hay una urgencia. |

Cuándo suena además el móvil de Gabriela:

- En `comprobacion`, si la persona pide ayuda. Si no contesta, solo se avisa cuando el despliegue tiene encendido el fin de llamada: pregúntalo al equipo del callbot.
- En `compania`, si durante la charla se cuenta algo grave (por ejemplo, «me he caído y no me puedo levantar»). La llamada a Gabriela puede tardar de unos segundos a dos minutos.

Notas:

- Un estado 202 con el texto `lanzada` no garantiza que haya llamada: manda el `resultado` (sección 5).
- En `compania` de prueba, si no contestan no se avisa al familiar.
- La charla de compañía se graba y se transcribe.
- Haz llamadas de menos de 5 minutos. Si no, la base de datos de pruebas puede dormirse y el aviso tardar más.
- Solo cabe una llamada abierta por persona.

## 5. Si falla

Apunta el estado, el `codigo` y el resultado. Si no sabes qué hacer, envía una captura al equipo del callbot (sin la clave ni la dirección).

### La orden sale en amarillo

| Resultado | Qué significa | Qué hacer |
|---|---|---|
| `llamada` en `comprobacion` | No se pudo llamar a la persona y se avisó directamente al familiar | Coge la llamada en el móvil de Gabriela y avisa al equipo del callbot |
| `sin_consentimiento` | La persona no tiene dado el permiso para esa llamada | Avisa al equipo del callbot |
| `sin_contacto` | La persona no tiene familiar al que avisar | Avisa al equipo del callbot |
| `fuera_lista_blanca` | El móvil que sonaría no está autorizado | No insistas: avisa al equipo del callbot |
| Cualquier otro | No se ha pedido ninguna llamada | Avisa al equipo del callbot |

### La orden sale en rojo

| Estado | Qué sale | Qué significa | Qué hacer |
|---|---|---|---|
| 403 | `Forbidden` (sin `codigo`) | La clave es incorrecta o está mal pegada | Repite el paso 2. Si sigue igual, avisa al equipo del callbot |
| 403 | `Missing Authentication Token` | La dirección está mal copiada | Repite el paso 1 |
| 403 | `telefono_no_permitido` | El móvil que sonaría no está autorizado | No insistas: avisa al equipo del callbot |
| 400 | `aviso_invalido` | La petición está mal formada | Repite el paso 3 y vuelve a lanzar |
| 400 | `persona_no_encontrada` | La persona no está en la base de datos | Avisa al equipo del callbot |
| 409 | `llamada_en_curso` | La persona ya tiene una llamada abierta | Espera (como mucho 10 minutos) y reintenta |
| 409 | `compania_ya_hecha_hoy` | Ya hay una llamada de compañía hoy | Avisa al equipo del callbot |
| 409 | `carril_no_disponible` | Ese carril no se puede probar ahora | Avisa al equipo del callbot |
| 429 | Sin `codigo` | Límite alcanzado: 1 petición por segundo y 20 al día, compartidas con los avisos reales | Espera unos segundos; si sigue, el cupo del día está agotado |
| 503 | `llamadas_desactivadas` | Las llamadas están apagadas a propósito | Avisa al equipo del callbot |
| 503 | `pruebas_desactivadas` | Las pruebas están apagadas a propósito | Avisa al equipo del callbot |
| 500 | `error_base_datos` en la primera prueba tras un rato sin usarlo | La base de datos de pruebas estaba dormida | Espera 30 segundos y repite |
| 500 | `error_base_datos` (otra vez), `error_connect`, `error_configuracion` o `error_interno` | Fallo del servicio | Avisa al equipo del callbot |
| 504 | Sin `codigo` | El servicio ha tardado demasiado; la llamada puede haberse hecho | No repitas: avisa al equipo del callbot |

Si sale el estado HTTP 0, no hay conexión o la dirección está mal escrita: revisa el paso 1.

## 6. Avisos

- Avisa siempre antes de llamar a alguien. Cada prueba hace sonar un móvil de verdad.
- Cada petición gasta cupo, también las que fallan. No repitas pruebas en bucle.
- No reenvíes la dirección ni la clave. Si se te han escapado, avisa al equipo del callbot para que cambie la clave.
