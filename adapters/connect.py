"""Adaptador de Amazon Connect: pide la llamada saliente con el mensaje."""

import logging
import re
from collections.abc import Mapping
from typing import Any, Protocol, Self

import boto3
from botocore.config import Config
from botocore.exceptions import (
    BotoCoreError,
    ClientError,
    NoCredentialsError,
    NoRegionError,
    PartialCredentialsError,
)

from core.errores import ErrorConfiguracion, ErrorConnect
from core.lista_blanca import ListaBlanca
from core.mensaje import MensajeAviso
from core.telefono import es_telefono_e164
from core.tipos import PATRON_UUID

__all__ = [
    "ATRIBUTO_CALL_ID",
    "ATRIBUTO_DETALLE",
    "ATRIBUTO_SALUDO",
    "CODIGOS_AWS_CONOCIDOS",
    "CONFIG_CONNECT",
    "LONGITUD_MAXIMA_ATRIBUTO",
    "REGION_CONNECT",
    "ConnectAdapter",
]

logger = logging.getLogger(__name__)

REGION_CONNECT = "eu-central-1"
SEGUNDOS_CONEXION = 3
SEGUNDOS_LECTURA = 10
# `total_max_attempts` cuenta el intento inicial: 1 significa sin reintentos
# (`max_attempts=1` daría 2 intentos). Cada POST es una llamada.
CONFIG_CONNECT = Config(
    region_name=REGION_CONNECT,
    connect_timeout=SEGUNDOS_CONEXION,
    read_timeout=SEGUNDOS_LECTURA,
    retries={"total_max_attempts": 1, "mode": "standard"},
)

# Atributos de contacto con el SSML de cada parte; el flujo los lee como
# `$.Attributes.saludo` y `$.Attributes.detalle` (decisión 37).
ATRIBUTO_SALUDO = "saludo"
ATRIBUTO_DETALLE = "detalle"
# Atributo de contacto del check-in: el flujo lo lee como `$.Attributes.call_id`
# y lo pasa a Lex como atributo de sesión `call_id` (ver `adapters/lex.py`).
ATRIBUTO_CALL_ID = "call_id"

# Límite de los valores de `Attributes` en el modelo de botocore (32767),
# aplicado aquí a la suma de las dos partes, en bytes UTF-8, por prudencia.
LONGITUD_MAXIMA_ATRIBUTO = 32767

# Errores del modelo de botocore de StartOutboundVoiceContact, más los
# genéricos de acceso y limitación. Solo estos códigos se reflejan.
CODIGOS_AWS_CONOCIDOS = (
    "InvalidRequestException",
    "InvalidParameterException",
    "ResourceNotFoundException",
    "InternalServiceException",
    "LimitExceededException",
    "DestinationNotAllowedException",
    "OutboundContactNotPermittedException",
    "ThrottlingException",
    "AccessDeniedException",
)

_UUID = re.compile(PATRON_UUID)
_VAR_INSTANCE = "CONNECT_INSTANCE_ID"
_VAR_FLUJO = "CONNECT_CONTACT_FLOW_ID"
_VAR_ORIGEN = "CONNECT_NUMERO_ORIGEN"


class _ClienteConnect(Protocol):
    """Parte del cliente de boto3 que usa el adaptador."""

    def start_outbound_voice_contact(self, **kwargs: Any) -> Mapping[str, Any]:
        """Pide una llamada saliente de voz."""
        ...


class ConnectAdapter:
    """Pide a Amazon Connect una llamada saliente de voz (implementa `CanalAviso`)."""

    def __init__(
        self,
        cliente: _ClienteConnect,
        instance_id: str,
        contact_flow_id: str,
        numero_origen: str,
        lista_blanca: ListaBlanca | None = None,
    ) -> None:
        """Recibe el cliente de boto3 ya creado y la configuración de Connect.

        Con `lista_blanca`, el check-in la vuelve a aplicar (defensa en profundidad).
        """
        if not instance_id:
            raise ErrorConfiguracion("Falta instance_id de Connect.")
        if not contact_flow_id:
            raise ErrorConfiguracion("Falta contact_flow_id de Connect.")
        if not es_telefono_e164(numero_origen):
            raise ErrorConfiguracion("El número de origen no está en formato E.164.")
        self._cliente = cliente
        self._instance_id = instance_id
        self._contact_flow_id = contact_flow_id
        self._numero_origen = numero_origen
        self._lista_blanca = lista_blanca

    @classmethod
    def crear(
        cls,
        instance_id: str,
        contact_flow_id: str,
        numero_origen: str,
        lista_blanca: ListaBlanca | None = None,
    ) -> Self:
        """Crea el adaptador con un cliente real de Connect (`CONFIG_CONNECT`)."""
        cliente = boto3.client("connect", config=CONFIG_CONNECT)
        return cls(cliente, instance_id, contact_flow_id, numero_origen, lista_blanca)

    @classmethod
    def desde_entorno(
        cls, entorno: Mapping[str, str], lista_blanca: ListaBlanca | None = None
    ) -> Self:
        """Crea el adaptador con las variables `CONNECT_*` de `entorno`.

        Lanza `ErrorConfiguracion` nombrando la variable, nunca su valor.
        """
        for variable in (_VAR_INSTANCE, _VAR_FLUJO, _VAR_ORIGEN):
            if not entorno.get(variable):
                raise ErrorConfiguracion(f"Falta la variable {variable}.")
        if not es_telefono_e164(entorno[_VAR_ORIGEN]):
            raise ErrorConfiguracion(f"La variable {_VAR_ORIGEN} no es válida.")
        return cls.crear(
            entorno[_VAR_INSTANCE],
            entorno[_VAR_FLUJO],
            entorno[_VAR_ORIGEN],
            lista_blanca,
        )

    def iniciar_llamada(
        self, destino: str, mensaje: MensajeAviso, token: str | None = None
    ) -> str:
        """Inicia la llamada y devuelve el `ContactId`.

        Con `token` se manda como `ClientToken` (idempotencia: Connect no repite
        la llamada si ya la creó con ese token en los últimos 7 días).

        El llamador DEBE aplicar `ListaBlanca` antes: el adaptador solo valida
        que `destino` sea E.164. Lanza `ErrorConnect` con un mensaje fijo (sin
        teléfono, SSML ni texto de AWS). Un `ErrorConnect` por timeout o fallo
        de red es un resultado desconocido: la llamada puede haberse hecho.
        """
        if not es_telefono_e164(destino):
            raise ErrorConnect("El teléfono de destino no es válido.")
        if not _tamano_valido(mensaje):
            raise ErrorConnect("El mensaje está vacío o supera el límite de Connect.")
        atributos = {ATRIBUTO_SALUDO: mensaje.saludo, ATRIBUTO_DETALLE: mensaje.detalle}
        return self._pedir_llamada(destino, atributos, token)

    def iniciar_llamada_checkin(self, destino: str, call_id: str) -> str:
        """Inicia la llamada del check-in y devuelve el `ContactId`.

        Solo pasa el `call_id` (atributo `call_id`), nunca datos personales. Las
        mismas garantías que `iniciar_llamada`: el llamador aplica la lista blanca
        y, si se dio una al crear el adaptador, aquí se vuelve a aplicar.
        """
        if not es_telefono_e164(destino):
            raise ErrorConnect("El teléfono de destino no es válido.")
        if self._lista_blanca is not None and not self._lista_blanca.permite(destino):
            raise ErrorConnect("El teléfono de destino no está permitido.")
        if not _UUID.fullmatch(call_id):
            raise ErrorConnect("El identificador de llamada no es válido.")
        return self._pedir_llamada(destino, {ATRIBUTO_CALL_ID: call_id})

    def _pedir_llamada(
        self, destino: str, atributos: dict[str, str], token: str | None = None
    ) -> str:
        """Llama a `StartOutboundVoiceContact`; traduce los fallos de AWS."""
        extra = {} if token is None else {"ClientToken": token}
        try:
            respuesta = self._cliente.start_outbound_voice_contact(
                DestinationPhoneNumber=destino,
                ContactFlowId=self._contact_flow_id,
                InstanceId=self._instance_id,
                SourcePhoneNumber=self._numero_origen,
                Attributes=atributos,
                **extra,
            )
        except (ClientError, BotoCoreError) as error:
            motivo = _traducir(error)
        else:
            contacto = respuesta.get("ContactId")
            if isinstance(contacto, str) and contacto:
                return contacto
            motivo = "Connect no devolvió el identificador del contacto."
        raise ErrorConnect(motivo)


def _tamano_valido(mensaje: MensajeAviso) -> bool:
    """Las dos partes tienen texto y juntas caben en el límite de Connect."""
    tamanos = [
        len(parte.encode("utf-8")) for parte in (mensaje.saludo, mensaje.detalle)
    ]
    return all(tamanos) and sum(tamanos) <= LONGITUD_MAXIMA_ATRIBUTO


def _codigo_conocido(error: ClientError | BotoCoreError) -> str | None:
    """Código de AWS del error si pertenece a la lista cerrada."""
    if not isinstance(error, ClientError):
        return None
    codigo = error.response.get("Error", {}).get("Code")
    return codigo if codigo in CODIGOS_AWS_CONOCIDOS else None


def _traducir(error: ClientError | BotoCoreError) -> str:
    """Registra el fallo (solo tipo y código) y devuelve el mensaje fijo."""
    codigo = _codigo_conocido(error)
    logger.warning(
        "connect_fallo", extra={"tipo": type(error).__name__, "codigo": codigo}
    )
    if isinstance(error, ClientError):
        if codigo:
            return f"Connect rechazó la llamada (código: {codigo})."
        return "Connect rechazó la llamada."
    if isinstance(error, NoCredentialsError | PartialCredentialsError | NoRegionError):
        return "Configuración de AWS incompleta para llamar a Connect."
    return "Fallo al comunicarse con Connect."
