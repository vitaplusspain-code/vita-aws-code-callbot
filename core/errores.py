"""Excepciones del dominio del callbot."""

from typing import ClassVar


class ErrorCallbot(Exception):  # noqa: N818 (nombre de dominio en español)
    """Base de los errores del dominio.

    El handler devuelve al cliente solo el `codigo` y un texto fijo, nunca
    `str(e)`: el mensaje es para los logs y puede mencionar datos internos.
    """

    codigo: ClassVar[str] = "error_callbot"


class AvisoInvalido(ErrorCallbot):
    """El aviso recibido no cumple el formato esperado."""

    codigo = "aviso_invalido"


class PersonaNoEncontrada(ErrorCallbot):
    """No existe la persona indicada en el aviso."""

    codigo = "persona_no_encontrada"


class TelefonoNoPermitido(ErrorCallbot):
    """El teléfono del familiar no está en la lista blanca."""

    codigo = "telefono_no_permitido"


class ErrorCanal(ErrorCallbot):
    """Fallo del canal que hace llegar el aviso al familiar."""

    codigo = "error_canal"


class ErrorConnect(ErrorCanal):
    """Fallo al pedir la llamada a Amazon Connect (lo lanza el adaptador)."""

    codigo = "error_connect"


class ErrorBaseDatos(ErrorCallbot):
    """Fallo al leer o escribir en Aurora (lo lanza el adaptador)."""

    codigo = "error_base_datos"


class DatosInvalidos(ErrorBaseDatos):
    """Aurora devolvió datos mal formados (no es un fallo de infraestructura)."""

    codigo = "datos_invalidos"


class EventoInvalido(ErrorCallbot):
    """El evento de fin de contacto de Connect no tiene el formato esperado."""

    codigo = "evento_invalido"


class PropositoDesconocido(ErrorCallbot):
    """La llamada tiene un propósito que este flujo no conoce."""

    codigo = "proposito_desconocido"


class ErrorConfiguracion(ErrorCallbot):
    """La configuración de la aplicación es incorrecta."""

    codigo = "error_configuracion"


class EscaladoEnCurso(ErrorCallbot):
    """Otro disparador tiene el escalado en marcha y el aviso aún no ha salido.

    Es reintentable: E2 la deja salir para que Lambda reintente la invocación.
    """

    codigo = "escalado_en_curso"


class LlamadasDesactivadas(ErrorCallbot):
    """Las llamadas están desactivadas por configuración (interruptor general)."""

    codigo = "llamadas_desactivadas"


class EstadoInvalido(ErrorCallbot):
    """El estado de la conversación que llega de Lex está roto o manipulado."""

    codigo = "estado_invalido"


class NombreInvalido(ErrorCallbot):
    """El nombre de la persona no es válido para leerlo en la llamada."""

    codigo = "nombre_invalido"


class TratoInvalido(ErrorCallbot):
    """La forma de tratamiento (usted o tú) no es válida."""

    codigo = "trato_invalido"


class ProtocoloInvalido(ErrorCallbot):
    """Un protocolo (árbol de preguntas) está mal definido: error de programa."""

    codigo = "protocolo_invalido"


class TranscripcionInvalida(ErrorCallbot):
    """La transcripción de la llamada no tiene el formato esperado."""

    codigo = "transcripcion_invalida"


class ErrorExtractor(ErrorCallbot):
    """Fallo al llamar al modelo que extrae los datos (lo lanza el adaptador)."""

    codigo = "error_extractor"


class SalidaExtractorInvalida(ErrorCallbot):
    """La salida del modelo no tiene la forma mínima esperada."""

    codigo = "salida_extractor_invalida"


class ErrorAlmacenamiento(ErrorCallbot):
    """Fallo al leer un objeto del almacenamiento (lo lanza el adaptador)."""

    codigo = "error_almacenamiento"


class CarrilNoDisponible(ErrorCallbot):
    """El carril pedido no se puede probar ahora con esa persona o configuración."""

    codigo = "carril_no_disponible"


class LlamadaEnCurso(ErrorCallbot):
    """La persona ya tiene una llamada abierta: no se lanza otra encima."""

    codigo = "llamada_en_curso"


class CompaniaYaHechaHoy(ErrorCallbot):
    """Ya hay una llamada de compañía hoy con esa persona (índice del día)."""

    codigo = "compania_ya_hecha_hoy"


class PruebasDesactivadas(ErrorCallbot):
    """El interruptor de `POST /pruebas` está apagado."""

    codigo = "pruebas_desactivadas"
