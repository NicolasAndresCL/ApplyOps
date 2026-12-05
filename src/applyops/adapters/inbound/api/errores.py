"""Traducción central de errores del dominio a HTTP, uno por tipo.

Todo error sale con la misma forma `{"error": {"codigo", "mensaje"}}`, incluidos
los 404/405 de rutas y los 422 de validación de FastAPI; el cliente distingue
por `codigo`, no parseando el mensaje. Todo 500 —un bug, o un error de dominio
sin código HTTP asignado— responde un mensaje genérico y deja el detalle solo
en el log. Incluye los errores del embudo (404 de prospecto u oportunidad, 409
de transición de etapa no permitida) y del cotizador (422 clave fuera del
catálogo, 404 oportunidad sin cotización guardada) y del seguimiento de
postulaciones (422 inválida, 404 no encontrada, 409 ya se sigue esa oferta) y de los
contratos de mantención (422 inválido, 404 no encontrado, 409 duplicado o sin oportunidad
ganada) y del CV y la carta adaptados (409 perfil del CV sin configurar, 422 perfil inválido,
404 documento no encontrado; `RedaccionNoDisponibleError` es interno y sin mapeo: lo atrapa el
caso de uso para caer a la plantilla, y si se filtrara saldría como 500 genérico) y de las
oportunidades externas (404 no encontrada, 409 ya llevada al embudo o recolección en curso, 422
criterios inválidos). Desde la 0.12.0 `respuesta_error()` es pública: los middlewares de
protección (401 sin token, 429 por límite de frecuencia) responden con el mismo contrato.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-04
"""

from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from applyops.domain.errores import (
    ApplyOpsError,
    AvisoInvalidoError,
    ContratoDuplicadoError,
    ContratoInvalidoError,
    ContratoNoEncontradoError,
    CotizacionInvalidaError,
    CotizacionNoGuardadaError,
    CriteriosOportunidadesInvalidosError,
    DocumentoNoEncontradoError,
    OfertaInvalidaError,
    OfertaNoEncontradaError,
    OportunidadExternaInvalidaError,
    OportunidadExternaNoEncontradaError,
    OportunidadExternaYaEnEmbudoError,
    OportunidadNoEncontradaError,
    OportunidadNoGanadaError,
    PerfilCvInvalidoError,
    PerfilCvNoConfiguradoError,
    PostulacionDuplicadaError,
    PostulacionInvalidaError,
    PostulacionNoEncontradaError,
    ProspectoInvalidoError,
    ProspectoNoEncontradoError,
    RecoleccionEnCursoError,
    RecoleccionOportunidadesEnCursoError,
    TransicionInvalidaError,
)

logger = logging.getLogger(__name__)

ESTADOS: dict[type[ApplyOpsError], int] = {
    OfertaNoEncontradaError: 404,
    RecoleccionEnCursoError: 409,
    OfertaInvalidaError: 422,  # p. ej. sueldo mínimo mayor que el máximo
    ProspectoNoEncontradoError: 404,
    OportunidadNoEncontradaError: 404,
    ProspectoInvalidoError: 422,
    TransicionInvalidaError: 409,  # el paso choca con la etapa actual
    CotizacionInvalidaError: 422,  # clave que no está en el catálogo
    CotizacionNoGuardadaError: 404,
    PostulacionInvalidaError: 422,  # p. ej. nota vacía
    PostulacionNoEncontradaError: 404,
    PostulacionDuplicadaError: 409,  # ya se sigue esa oferta
    ContratoInvalidoError: 422,  # fecha hacia atrás, término sin motivo, horas fuera de rango
    ContratoNoEncontradoError: 404,
    ContratoDuplicadoError: 409,  # la oportunidad ya tiene un contrato sin terminar
    OportunidadNoGanadaError: 409,  # solo una oportunidad ganada abre contrato
    PerfilCvNoConfiguradoError: 409,  # falta perfil/perfil.yaml: se arregla copiando el ejemplo
    PerfilCvInvalidoError: 422,  # el perfil del CV está mal escrito
    DocumentoNoEncontradoError: 404,
    OportunidadExternaNoEncontradaError: 404,
    OportunidadExternaYaEnEmbudoError: 409,  # el mensaje trae el id de la oportunidad existente
    RecoleccionOportunidadesEnCursoError: 409,
    CriteriosOportunidadesInvalidosError: 422,
    OportunidadExternaInvalidaError: 422,
    AvisoInvalidoError: 422,  # resumen diario con horas, tope o puntaje fuera de rango
}


MENSAJE_INTERNO = "Error interno; revisa los logs del servicio"
CODIGOS_HTTP = {404: "ruta_no_encontrada", 405: "metodo_no_permitido"}


def respuesta_error(codigo: str, mensaje: str, estado: int) -> JSONResponse:
    """El contrato de error común; lo usan también los middlewares (401 y 429)."""
    return JSONResponse({"error": {"codigo": codigo, "mensaje": mensaje}}, status_code=estado)


def respuesta_error_interno() -> JSONResponse:
    """500 genérico del contrato; el detalle queda solo en el log."""
    return respuesta_error("error_interno", MENSAJE_INTERNO, 500)


async def _error_dominio(_: Request, error: Exception) -> JSONResponse:
    estado = next((s for tipo, s in ESTADOS.items() if isinstance(error, tipo)), 500)
    if estado == 500:
        # Sin mapeo explícito es un caso no previsto: su mensaje puede traer detalles
        # internos (rutas, motivos de la fuente). Al cliente, el genérico.
        logger.error("Error de dominio sin código HTTP asignado", exc_info=error)
        return respuesta_error("error_interno", MENSAJE_INTERNO, 500)
    codigo = error.codigo if isinstance(error, ApplyOpsError) else "error_interno"
    return respuesta_error(codigo, str(error), estado)


async def _error_http(_: Request, error: Exception) -> JSONResponse:
    """404 de ruta, 405 de método y demás HTTPException con el contrato común."""
    estado = error.status_code if isinstance(error, StarletteHTTPException) else 500
    if estado >= 500:
        # Un 5xx por HTTPException también puede traer detalle interno: genérico.
        logger.error("HTTPException de servidor", exc_info=error)
        return respuesta_error("error_interno", MENSAJE_INTERNO, estado)
    detalle = error.detail if isinstance(error, StarletteHTTPException) else None
    respuesta = respuesta_error(
        CODIGOS_HTTP.get(estado, f"http_{estado}"), str(detalle or "Error"), estado
    )
    cabeceras = getattr(error, "headers", None)  # el 405 trae «Allow»
    if cabeceras:
        respuesta.headers.update(cabeceras)
    return respuesta


async def _entrada_invalida(_: Request, error: Exception) -> JSONResponse:
    """422 de validación con la misma forma que el resto: el cliente no parsea dos formatos."""
    detalles = error.errors() if isinstance(error, RequestValidationError) else []
    partes = [
        f"{'.'.join(str(x) for x in d.get('loc', ())[1:]) or 'cuerpo'}: {d.get('msg', '')}"
        for d in detalles
    ]
    return respuesta_error("entrada_invalida", "; ".join(partes) or "Entrada inválida", 422)


async def _error_inesperado(_: Request, error: Exception) -> JSONResponse:
    # Frontera declarada: el stack va al log, nunca al cliente.
    logger.error("Error no controlado", exc_info=error)
    return respuesta_error("error_interno", MENSAJE_INTERNO, 500)


def registrar_manejadores(app: FastAPI) -> None:
    app.add_exception_handler(ApplyOpsError, _error_dominio)
    app.add_exception_handler(RequestValidationError, _entrada_invalida)
    app.add_exception_handler(StarletteHTTPException, _error_http)
    app.add_exception_handler(Exception, _error_inesperado)
