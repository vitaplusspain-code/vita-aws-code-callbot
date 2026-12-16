# Guía de llamadas de prueba con SSO (administrador de AWS)

Para el administrador de la cuenta de AWS de VitaPlus. Con esta guía se lanza desde PowerShell una conversación de compañía con Lupe (Nova Sonic) **a cualquier número**, directamente contra Amazon Connect y con tu sesión de SSO.

Para probar los tres carriles tal y como funcionan en el servicio real, usa `POST /pruebas` ([guia-pruebas-terminal.md](guia-pruebas-terminal.md)). Esta guía es para lo que esa ruta no permite: llamar a un número que no está en la base de datos ni en la lista blanca.

## 1. Qué hace y qué no hace

La llamada sale directamente de Connect con el flujo `vita-dev-callbot-flujo-checkin-nova`. No pasa por la API, así que:

- **Se salta la lista blanca.** Puedes llamar a cualquier número.
- **No gasta cupo** de la API ni deja registro de aviso en la base de datos.
- **Lupe no sabe con quién habla.** Si no hay llamada registrada, la Lambda de datos de sesión devuelve `sin_llamada` y la conversación empieza sin nombre ni trato personal. Los guardarraíles se mantienen: se identifica como asistente, no da consejos médicos y deriva al 112.
- **Las emergencias no avisan a nadie.** Si durante la llamada se dice «me he caído», Lupe responde como siempre, pero no hay persona asociada y no se llama a ningún familiar.

Para probar con nombre, trato y aviso a la familia, usa `POST /pruebas`.

## 2. Requisitos

- AWS CLI v2 instalada.
- Un perfil de SSO de la cuenta con permiso para `connect:ListInstances`, `connect:ListContactFlows`, `connect:ListPhoneNumbers` y `connect:StartOutboundVoiceContact` en `eu-central-1`. Si no tienes perfil, créalo una vez con `aws configure sso`.
- Que el país del número esté permitido en la instancia de Connect. España está permitida. Los móviles británicos (+447) están bloqueados.

## 3. Preparación (cada vez que abras PowerShell)

Copia el bloque y pégalo. Te pide el nombre de tu perfil de SSO, abre el navegador para iniciar sesión y saca los identificadores de Connect. Los identificadores no se escriben en ningún documento: se calculan cada vez.

```powershell
$Perfil = (Read-Host 'Nombre de tu perfil de SSO').Trim()
$Region = 'eu-central-1'
aws sso login --profile $Perfil
$Inst = aws connect list-instances --region $Region --profile $Perfil `
    --query "InstanceSummaryList[?InstanceAlias=='vita-dev-callbot'].Id" --output text
$FlujoNova = aws connect list-contact-flows --instance-id $Inst --region $Region --profile $Perfil `
    --query "ContactFlowSummaryList[?Name=='vita-dev-callbot-flujo-checkin-nova'].Id" --output text
$Origen = aws connect list-phone-numbers --instance-id $Inst --region $Region --profile $Perfil `
    --query "PhoneNumberSummaryList[0].PhoneNumber" --output text
if ($Inst -and $FlujoNova -and $Origen) {
    Write-Host 'Preparado.' -ForegroundColor Green
} else {
    Write-Host 'Falta algún dato: revisa el perfil, la región y los nombres.' -ForegroundColor Red
}
```

Si sale `Preparado.` en verde, sigue con el paso 4. La sesión de SSO caduca al cabo de un rato; si un comando da un error de token, repite `aws sso login --profile $Perfil`.

## 4. Llamar

**Aviso: este bloque hace sonar un móvil de verdad.** Avisa antes a quien va a recibir la llamada.

Copia el bloque y pégalo. Pide el número en formato internacional (`+34` seguido de los 9 dígitos, por ejemplo) y pide confirmación antes de llamar. Para llamar a otro número, vuelve a pegar el mismo bloque.

```powershell
$Movil = (Read-Host 'Número con prefijo, por ejemplo +34600000000').Trim() -replace '\s', ''
if ($Movil -notmatch '^\+\d{8,15}$') {
    Write-Host 'Número no válido: tiene que empezar por + y llevar solo dígitos.' -ForegroundColor Red
} elseif ((Read-Host "Va a sonar $Movil. Escribe SI para llamar") -ne 'SI') {
    Write-Host 'Cancelado.'
} else {
    $Cid = aws connect start-outbound-voice-contact --instance-id $Inst `
        --contact-flow-id $FlujoNova --destination-phone-number $Movil `
        --source-phone-number $Origen --region $Region --profile $Perfil `
        --query ContactId --output text
    if ($LASTEXITCODE -eq 0) {
        Write-Host "OK: llamada lanzada. ContactId: $Cid" -ForegroundColor Green
    } else {
        Write-Host 'FALLO: revisa el mensaje de arriba (sección 5).' -ForegroundColor Red
    }
}
```

El `ContactId` sirve para buscar la llamada en la consola de Connect (búsqueda de contactos) y ver su transcripción.

## 5. Si falla

| Error | Qué significa | Qué hacer |
|---|---|---|
| `DestinationNotAllowedException` | El país del número no está permitido en Connect | Añadirlo en la instancia (Telephony, países permitidos para llamadas salientes) o usar otro número |
| `AccessDeniedException` | Al perfil le falta algún permiso de Connect | Revisar los permisos de la sección 2 |
| `ResourceNotFoundException` o `$FlujoNova` vacío | El flujo no existe con ese nombre o no está publicado | Comprobar en Connect que `vita-dev-callbot-flujo-checkin-nova` existe y está publicado |
| `LimitExceededException` | Demasiadas llamadas a la vez (el máximo es 10 por instancia) | Esperar y reintentar |
| Error de token o de SSO | La sesión ha caducado | Repetir `aws sso login --profile $Perfil` |

Si el teléfono suena pero no se oye nada o la llamada se corta enseguida, apunta el `ContactId` y revisa los registros del flujo en CloudWatch.

## 6. Avisos

- Cada llamada hace sonar un móvil y cuesta dinero en Connect. No la repitas en bucle.
- Ten en cuenta que esta ruta se salta la lista blanca: llama solo a números de personas que hayan aceptado la prueba.
