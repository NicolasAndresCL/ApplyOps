"""Middleware que asigna un `correlation_id` a cada request.

Respeta la cabecera `X-Correlation-ID` si el cliente la trae (así un flujo de
n8n o la UI pueden seguir su request en nuestros logs) y la devuelve siempre en
la respuesta. También atiende el error no controlado (500 genérico) mientras el
id sigue vigente, para que el log del error y la respuesta lo lleven.

Refactor: Nicolás Cano Leal / Fecha: 2026-11-29
"""

from __future__ import annotations

import logging
import re
from collections.abc import Awaitable, Callable

from fastapi import Request, Response

from applyops.adapters.inbound.api.errores import respuesta_error_interno
from applyops.infra.logs import correlation_id, nuevo_correlation_id

logger = logging.getLogger(__name__)

CABECERA = "X-Correlation-ID"
# Solo ids razonables: una cabecera arbitraria terminaría escrita tal cual en los logs.
_ID_VALIDO = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")


async def middleware_correlacion(
    request: Request, siguiente: Callable[[Request], Awaitable[Response]]
) -> Response:
    recibido = request.headers.get(CABECERA, "")
    valor = recibido if _ID_VALIDO.match(recibido) else nuevo_correlation_id()
    token = correlation_id.set(valor)
    try:
        respuesta = await siguiente(request)
    except Exception as error:
        # Un error no controlado lo atendería el handler de `Exception`, que Starlette
        # corre FUERA de este middleware: el log y la respuesta salían sin el id.
        # Se atiende aquí, con el id todavía puesto.
        logger.error("Error no controlado", exc_info=error)
        respuesta = respuesta_error_interno()
    finally:
        correlation_id.reset(token)
    respuesta.headers[CABECERA] = valor
    return respuesta
