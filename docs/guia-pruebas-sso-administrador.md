# Guía de llamadas de prueba con SSO (administrador de AWS)

Para el administrador de AWS de VitaPlus. Cubre dos cosas:

- **Los tres carriles con `POST /pruebas`** (sección 3): obtienes tú mismo la dirección y la clave.
- **Una llamada directa a cualquier número** (sección 4): una conversación de compañía con VITA (voz Lupe, Nova Sonic) contra Amazon Connect, sin pasar por la API.

Para probar el servicio tal y como funciona, usa la primera. Las órdenes hacen sonar móviles de verdad.

## 1. Requisitos

- Windows PowerShell y AWS CLI v2.
- Un perfil de SSO de la cuenta `vita-dev`. Si no lo tienes, créalo una vez con `aws configure sso`.
- Permisos para la sección 3: `cloudformation:DescribeStacks` y `apigateway:GET` sobre las claves de API (`eu-west-1`).
- Permisos para la sección 4: `lambda:GetFunctionConfiguration` (`eu-west-1`) y `connect:StartOutboundVoiceContact` (`eu-central-1`).

## 2. Iniciar sesión (cada vez que abras PowerShell)

Pega las líneas **de una en una**. La primera te pide el nombre de tu perfil.

```powershell
$Perfil = (Read-Host 'Nombre de tu perfil de SSO').Trim()
```

```powershell
aws sso login --profile $Perfil
```

## 3. Los tres carriles con `POST /pruebas`

Pega este bloque. Lee la dirección y la clave del despliegue. La clave no se muestra en pantalla ni se guarda en disco.

```powershell
$Pila = 'vita-dev-callbot-avisos'
$UrlPruebas = aws cloudformation describe-stacks --stack-name $Pila --region eu-west-1 --profile $Perfil --query "Stacks[0].Outputs[?OutputKey=='PruebasUrl'].OutputValue" --output text
$IdClave = aws cloudformation describe-stacks --stack-name $Pila --region eu-west-1 --profile $Perfil --query "Stacks[0].Outputs[?OutputKey=='AvisosApiKeyId'].OutputValue" --output text
$ClaveSegura = $null
if ($UrlPruebas -and $IdClave) {
    $ClaveSegura = ConvertTo-SecureString -AsPlainText -Force -String (aws apigateway get-api-key --api-key $IdClave --include-value --region eu-west-1 --profile $Perfil --query value --output text)
}
if ($ClaveSegura) {
    Write-Host 'Preparado.' -ForegroundColor Green
} else {
    Write-Host 'Falta algún dato: revisa el perfil, los permisos y el mensaje de arriba.' -ForegroundColor Red
}
```

Con `Preparado.` en verde, sigue en [guia-pruebas-terminal.md](guia-pruebas-terminal.md): pega **solo el bloque del paso 3** (los pasos 1 y 2 ya están hechos) y lanza:

```powershell
Llamar Carmen comprobacion
```

En esa guía están los tres carriles, qué móvil suena y los errores. El cupo es de 20 peticiones al día, compartidas con los avisos.

## 4. Llamada directa a cualquier número

### 4.1. Qué hace y qué no hace

La llamada sale de Connect con el flujo `vita-dev-callbot-flujo-checkin-nova`:

- **Se salta la lista blanca.** Llama solo a personas que hayan aceptado la prueba.
- **No gasta cupo** de la API ni deja registro de la llamada en la base de datos.
- **La llamada se graba y se transcribe** en la cuenta (Contact Lens). Avísalo a quien la reciba.
- **VITA no sabe con quién habla:** la conversación empieza sin nombre ni trato personal. Se identifica como asistente, no da consejos médicos y deriva al 112.
- **Las emergencias no avisan a nadie, aunque la llamada lo diga.** Si se cuenta algo grave, puede oírse «Estamos avisando a su familia. Llame ahora al 112» y colgar. No hay persona asociada: no se llama a ningún familiar y el fallo queda en los registros del escalado. No uses esta ruta para probar emergencias, y explícaselo a quien reciba la llamada.

### 4.2. Preparación

Con la sesión iniciada (sección 2), pega este bloque. Toma la instancia, el flujo y el número de origen de la configuración del servicio desplegado, así que son los mismos que usa `POST /pruebas`.

```powershell
function Leer-Variable($Nombre) {
    aws lambda get-function-configuration --function-name vita-dev-callbot-pruebas --region eu-west-1 --profile $Perfil --query "Environment.Variables.$Nombre" --output text
}
$Inst = Leer-Variable 'CONNECT_INSTANCE_ID'
$FlujoNova = Leer-Variable 'CONNECT_FLUJO_CHECKIN_NOVA_ID'
$Origen = Leer-Variable 'CONNECT_NUMERO_ORIGEN'
function Llamar-Numero([string]$Movil) {
    $Movil = $Movil -replace '\s', ''
    if ($Movil -notmatch '^\+\d{8,15}$') {
        Write-Host 'Número no válido: entre comillas, con + y solo dígitos.' -ForegroundColor Red
    } elseif (-not ($Inst -and $FlujoNova -and $Origen)) {
        Write-Host 'Falta la preparación: repite la sección 4.2.' -ForegroundColor Red
    } elseif ((Read-Host "Va a sonar $Movil. Escribe SI para llamar") -ne 'SI') {
        Write-Host 'Cancelado.'
    } else {
        $Cid = aws connect start-outbound-voice-contact --instance-id $Inst --contact-flow-id $FlujoNova --destination-phone-number $Movil --source-phone-number $Origen --region eu-central-1 --profile $Perfil --query ContactId --output text
        if ($LASTEXITCODE -eq 0) {
            Write-Host "OK: llamada lanzada. ContactId: $Cid" -ForegroundColor Green
        } else {
            Write-Host 'FALLO: revisa el mensaje de arriba (sección 5).' -ForegroundColor Red
        }
    }
}
if ($Inst -and $FlujoNova -and $Origen) {
    Write-Host 'Preparado.' -ForegroundColor Green
} else {
    Write-Host 'Falta algún dato: revisa el perfil y los permisos.' -ForegroundColor Red
}
```

### 4.3. Llamar

Escribe la orden con el número entre comillas, en formato internacional, sustituyendo las equis. Antes de llamar pide que escribas `SI`.

```powershell
Llamar-Numero '+34XXXXXXXXX'
```

El `ContactId` sirve para buscar la llamada en la consola de Connect (búsqueda de contactos) y ver su transcripción.

## 5. Si falla

| Error | Qué significa | Qué hacer |
|---|---|---|
| Error de token o de SSO | La sesión ha caducado | Repetir `aws sso login --profile $Perfil` |
| `AccessDenied` o `AccessDeniedException` | Al perfil le falta un permiso | Revisar la sección 1 |
| `ResourceNotFoundException` al leer la pila o la Lambda | Perfil de otra cuenta o servicio sin desplegar | Revisar el perfil |
| `ResourceNotFoundException` al llamar | El flujo o la instancia ya no existen | Comprobar en Connect que `vita-dev-callbot-flujo-checkin-nova` existe y está publicado |
| `DestinationNotAllowedException` | El país del número no está permitido en Connect (los móviles británicos, +447, pueden estar bloqueados) | Revisar los países permitidos para llamadas salientes en la instancia o usar otro número |
| `LimitExceededException` | Demasiadas llamadas a la vez | Esperar y reintentar |

Si el teléfono suena pero no se oye nada o la llamada se corta enseguida, apunta el `ContactId` y revisa los registros del flujo en CloudWatch (`/aws/connect/vita-dev-callbot`, `eu-central-1`).

## 6. Avisos

- Cada llamada hace sonar un móvil y cuesta dinero. No la repitas en bucle.
- No copies la clave, los identificadores ni el número de origen en documentos o mensajes.
