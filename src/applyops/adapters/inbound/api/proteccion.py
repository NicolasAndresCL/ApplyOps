"""Protección de la API para exponerla fuera de localhost (0.12.0, ADR 0009).

Dos middlewares, armados en el composition root:

- **Token de acceso** (`middleware_token`): con `API_TOKEN` definido, toda ruta salvo las de
  `RUTAS_PUBLICAS` exige `Authorization: Bearer <token>`; si falta o no coincide, 401 con el
  contrato de error y `WWW-Authenticate: Bearer`. La comparación es en tiempo constante
  (`secrets.compare_digest`). Sin token, no hace nada: la API solo escucha en 127.0.0.1.
- **Límite de frecuencia** (`middleware_limites`): las rutas caras de `reglas_limite()` tienen un
  cupo por hora; al agotarlo, 429 con `Retry-After`. Va DESPUÉS del token (un anónimo no gasta
  el cupo del dueño).

`/health` y `/ready` quedan públicas porque el healthcheck de Docker y Traefik no llevan token, y no
devuelven datos. `/metrics` NO es pública: Prometheus manda el token (`authorization` en su
`scrape_config`).

La documentación (`/docs`, `/redoc`, `/openapi.json`) también es pública: describe una API cuyo
código ya es público en GitHub, y protegida el navegador no podía ni cargar Swagger. Con token,
`declarar_bearer()` agrega el esquema `bearer` al OpenAPI (con las sondas sin seguridad), así el
botón «Authorize» de Swagger y los clientes generados mandan el token (revisión Sourcery, PR #16).

Refactor: Nicolás Cano Leal / Fecha: 2026-12-05
"""

from __future__ import annotations

import logging
import re
import secrets
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Any

from fastapi import FastAPI, Request, Response
from pydantic import SecretStr

from applyops.adapters.inbound.api.errores import respuesta_error
from applyops.infra.limite_frecuencia import VentanaDeslizante

logger = logging.getLogger(__name__)

Siguiente = Callable[[Request], Awaitable[Response]]
Middleware = Callable[[Request, Siguiente], Awaitable[Response]]

# Sondas: sin token y, en el OpenAPI, sin requisito de seguridad.
RUTAS_PUBLICAS = frozenset({"/health", "/ready"})
# Documentación: sin token (la superficie ya es pública en el repo).
RUTAS_DOCUMENTACION = frozenset({"/docs", "/docs/oauth2-redirect", "/redoc", "/openapi.json"})
ESQUEMA_SEGURIDAD = "token"
SEGUNDOS_POR_HORA = 3600.0
_PREFIJO_BEARER = "bearer "


def declarar_bearer(app: FastAPI) -> None:
    """Declara en el OpenAPI que la API pide `Authorization: Bearer`, salvo las sondas."""
    generar = app.openapi

    def openapi() -> dict[str, Any]:
        if app.openapi_schema is None:
            esquema = generar()  # lo deja en caché en app.openapi_schema
            esquema.setdefault("components", {}).setdefault("securitySchemes", {})[
                ESQUEMA_SEGURIDAD
            ] = {"type": "http", "scheme": "bearer"}
            esquema["security"] = [{ESQUEMA_SEGURIDAD: []}]
            for ruta in RUTAS_PUBLICAS:
                for operacion in esquema.get("paths", {}).get(ruta, {}).values():
                    operacion["security"] = []
        return app.openapi_schema or generar()

    app.openapi = openapi  # type: ignore[method-assign]


@dataclass(frozen=True, slots=True)
class ReglaLimite:
    """Una ruta limitada: método, patrón del path y su ventana de cupo."""

    nombre: str
    metodo: str
    patron: re.Pattern[str]
    ventana: VentanaDeslizante

    def aplica(self, metodo: str, ruta: str) -> bool:
        return metodo == self.metodo and self.patron.fullmatch(ruta) is not None


# Tabla declarativa: (nombre, método, patrón). El cupo por hora lo pone la configuración.
RUTAS_LIMITADAS: tuple[tuple[str, str, str], ...] = (
    ("recoleccion_ofertas", "POST", r"/recolecciones/?"),
    ("recoleccion_oportunidades", "POST", r"/recolecciones/oportunidades/?"),
    ("generar_documentos", "POST", r"/postulaciones/[^/]+/documentos/?"),
)
# Qué cupo usa cada regla de la tabla.
CUPO_DE: dict[str, str] = {
    "recoleccion_ofertas": "recolecciones",
    "recoleccion_oportunidades": "recolecciones",
    "generar_documentos": "documentos",
}


def reglas_limite(
    cupos_por_hora: dict[str, int], reloj: Callable[[], float] = time.monotonic
) -> tuple[ReglaLimite, ...]:
    """Arma las reglas de `RUTAS_LIMITADAS` con su cupo (`{"recolecciones": 6, "documentos": 20}`).

    Cada regla tiene su propia ventana: recolectar ofertas no gasta el cupo de las oportunidades.
    Un cupo de 0 —o ausente del diccionario— deja la ruta sin límite (antes, faltar una clave
    tumbaba el arranque con `KeyError`; revisión Sourcery, PR #16).
    """
    return tuple(
        ReglaLimite(
            nombre=nombre,
            metodo=metodo,
            patron=re.compile(patron),
            ventana=VentanaDeslizante(
                maximo=cupos_por_hora.get(CUPO_DE[nombre], 0),
                ventana_s=SEGUNDOS_POR_HORA,
                reloj=reloj,
            ),
        )
        for nombre, metodo, patron in RUTAS_LIMITADAS
    )


def token_valido(cabecera: str, esperado: SecretStr) -> bool:
    """¿La cabecera `Authorization` trae el token esperado? En tiempo constante."""
    if not cabecera.lower().startswith(_PREFIJO_BEARER):
        return False
    recibido = cabecera[len(_PREFIJO_BEARER) :].strip()
    return secrets.compare_digest(recibido.encode(), esperado.get_secret_value().encode())


def middleware_token(token: SecretStr) -> Middleware:
    """Exige `Authorization: Bearer <token>` fuera de `RUTAS_PUBLICAS`."""

    async def proteger(request: Request, siguiente: Siguiente) -> Response:
        ruta = request.url.path
        if (
            ruta in RUTAS_PUBLICAS
            or ruta in RUTAS_DOCUMENTACION
            or token_valido(request.headers.get("authorization", ""), token)
        ):
            return await siguiente(request)
        # Ni la cabecera ni el token van al log: solo que hubo un intento sin credencial válida.
        logger.warning(
            "Petición sin token válido", extra={"ruta": request.url.path, "metodo": request.method}
        )
        respuesta = respuesta_error(
            "no_autenticado", "Falta el token de acceso o no es válido", 401
        )
        respuesta.headers["WWW-Authenticate"] = "Bearer"
        return respuesta

    return proteger


def middleware_limites(reglas: Sequence[ReglaLimite]) -> Middleware:
    """Responde 429 con `Retry-After` cuando una ruta limitada agotó su cupo."""

    async def limitar(request: Request, siguiente: Siguiente) -> Response:
        regla = next((r for r in reglas if r.aplica(request.method, request.url.path)), None)
        if regla is None:
            return await siguiente(request)
        decision = regla.ventana.intentar()
        if decision.permitida:
            return await siguiente(request)
        logger.warning(
            "Límite de frecuencia alcanzado",
            extra={"regla": regla.nombre, "reintentar_en_s": decision.reintentar_en_s},
        )
        respuesta = respuesta_error(
            "limite_frecuencia",
            f"Demasiadas peticiones a esta ruta; reintenta en {decision.reintentar_en_s} s",
            429,
        )
        respuesta.headers["Retry-After"] = str(decision.reintentar_en_s)
        return respuesta

    return limitar
