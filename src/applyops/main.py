"""Composition root de ApplyOps.

Es el único módulo que conoce las clases concretas: lee `Settings`, arma
fuentes, repositorio y casos de uso, y se los entrega a la app FastAPI en un
`Contenedor`. Los tests llaman a `crear_app(contenedor)` con fakes.

Se levanta con `uvicorn applyops.main:crear_app --factory`: importar este
módulo no lee el entorno ni abre conexiones.

Desde la 0.5.0 arma también el embudo comercial del módulo Servicios
(repositorio sobre las mismas sesiones y router `/prospectos`, `/oportunidades`)
y desde la 0.6.0 el cotizador, con el catálogo de `perfil/catalogo_servicios.yaml`.
Desde la 0.7.0 arma el seguimiento de postulaciones (repositorio y router
`/postulaciones`). Desde la 0.8.0 arma los contratos de mantención (repositorio, el mismo
catálogo del cotizador, router `/contratos` y `/metricas`) y se los inyecta también al
embudo para que borrar un prospecto borre sus contratos. Desde la 0.9.0 arma la generación
del CV y la carta (perfil YAML, redactor Claude solo si hay `ANTHROPIC_API_KEY`, PDF con
fpdf2, repositorio de documentos y router `/documentos`) y se la inyecta también a las
postulaciones para que borrar una borre sus documentos. La app arranca sin `perfil/perfil.yaml`:
el error aparece solo al generar.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-01
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime

import anthropic
from fastapi import FastAPI

from applyops import __version__
from applyops.adapters.inbound.api import (
    contratos,
    cotizador,
    documentos,
    embudo,
    ofertas,
    postulaciones,
    recolecciones,
    salud,
)
from applyops.adapters.inbound.api.contenedor import Contenedor
from applyops.adapters.inbound.api.correlacion import middleware_correlacion
from applyops.adapters.inbound.api.errores import registrar_manejadores
from applyops.adapters.outbound.catalogo_yaml import cargar_catalogo
from applyops.adapters.outbound.getonboard import FuenteGetOnBoard
from applyops.adapters.outbound.http_resiliente import ClienteHttpResiliente, crear_cliente
from applyops.adapters.outbound.pdf_fpdf import GeneradorPdfFpdf
from applyops.adapters.outbound.perfil_cv_yaml import FuentePerfilCvYaml
from applyops.adapters.outbound.perfil_yaml import cargar_perfil
from applyops.adapters.outbound.redactor_claude import RedactorClaude
from applyops.adapters.outbound.repo_contratos_sqlalchemy import RepoContratosSqlAlchemy
from applyops.adapters.outbound.repo_documentos_sqlalchemy import RepoDocumentosSqlAlchemy
from applyops.adapters.outbound.repo_embudo_sqlalchemy import RepoEmbudoSqlAlchemy
from applyops.adapters.outbound.repo_postulaciones_sqlalchemy import RepoPostulacionesSqlAlchemy
from applyops.adapters.outbound.repo_sqlalchemy import RepoOfertasSqlAlchemy
from applyops.application.consultar import ConsultarOfertas
from applyops.application.documentos import GenerarDocumentos
from applyops.application.postulaciones import SeguirPostulaciones
from applyops.application.recolectar import RecolectarOfertas
from applyops.application.registrar_manual import RegistrarOfertaManual
from applyops.application.servicios.contratos import GestionarContratos
from applyops.application.servicios.cotizador import Cotizador
from applyops.application.servicios.embudo import GestionarEmbudo
from applyops.infra.db import crear_motor, crear_sesiones
from applyops.infra.logs import configurar_logs
from applyops.infra.programador import recolectar_periodicamente
from applyops.infra.settings import Settings

logger = logging.getLogger(__name__)

SEGUNDOS_POR_HORA = 3600


def _ahora() -> datetime:
    return datetime.now(UTC)


def construir_contenedor(settings: Settings) -> tuple[Contenedor, Callable[[], None]]:
    """Arma el grafo de dependencias reales. Devuelve también cómo liberar sus recursos."""
    perfil = cargar_perfil(settings.perfil_busqueda_path)
    motor = crear_motor(settings.database_url)
    sesiones = crear_sesiones(motor)
    repo = RepoOfertasSqlAlchemy(sesiones, reloj=_ahora)
    repo_embudo = RepoEmbudoSqlAlchemy(sesiones)
    repo_contratos = RepoContratosSqlAlchemy(sesiones)
    catalogo = cargar_catalogo(settings.catalogo_servicios_path)
    cliente = crear_cliente(settings.http_timeout_segundos)
    fuentes = [
        FuenteGetOnBoard(
            ClienteHttpResiliente(cliente, "getonboard", intentos=settings.http_reintentos),
            url_base=settings.getonboard_url_base,
            max_paginas=settings.getonboard_max_paginas,
        ),
    ]
    repo_postulaciones = RepoPostulacionesSqlAlchemy(sesiones)
    repo_documentos = RepoDocumentosSqlAlchemy(sesiones)
    # Sin clave no hay redactor: el CV y la carta salen con plantilla (no es un error).
    cliente_claude: anthropic.Anthropic | None = None
    redactor: RedactorClaude | None = None
    if settings.anthropic_api_key is not None and settings.hay_clave_claude:
        cliente_claude = anthropic.Anthropic(
            api_key=settings.anthropic_api_key.get_secret_value().strip(),
            timeout=settings.claude_timeout_segundos,
            max_retries=settings.claude_reintentos,
        )
        redactor = RedactorClaude(cliente_claude, settings.claude_modelo)
    logger.info(
        "Redacción del CV",
        extra={"redactor": "claude" if redactor else "plantilla", "modelo": settings.claude_modelo},
    )
    contenedor = Contenedor(
        recolectar=RecolectarOfertas(fuentes, repo, perfil, reloj=_ahora),
        consultar=ConsultarOfertas(repo),
        registrar=RegistrarOfertaManual(repo, perfil, reloj=_ahora),
        repo=repo,
        embudo=GestionarEmbudo(repo_embudo, reloj=_ahora, repo_contratos=repo_contratos),
        cotizador=Cotizador(catalogo, repo_embudo, reloj=_ahora),
        postulaciones=SeguirPostulaciones(
            repo_postulaciones, repo, reloj=_ahora, repo_documentos=repo_documentos
        ),
        contratos=GestionarContratos(repo_contratos, repo_embudo, catalogo, reloj=_ahora),
        documentos=GenerarDocumentos(
            repo_postulaciones,
            repo,
            FuentePerfilCvYaml(settings.perfil_cv_path),
            redactor,
            GeneradorPdfFpdf(),
            repo_documentos,
            reloj=_ahora,
        ),
    )

    def liberar() -> None:
        cliente.close()
        if cliente_claude is not None:
            cliente_claude.close()
        motor.dispose()

    return contenedor, liberar


def crear_app(contenedor: Contenedor | None = None, intervalo_horas: float = 0) -> FastAPI:
    """Construye la app. Sin `contenedor`, lo arma desde el entorno (producción)."""
    liberar: Callable[[], None] = lambda: None  # noqa: E731 - no-op si el contenedor viene de afuera
    if contenedor is None:
        settings = Settings()
        configurar_logs(settings.log_level)
        contenedor, liberar = construir_contenedor(settings)
        intervalo_horas = settings.recoleccion_intervalo_horas
    recolectar = contenedor.recolectar

    @asynccontextmanager
    async def ciclo_de_vida(_: FastAPI) -> AsyncIterator[None]:
        tarea: asyncio.Task[None] | None = None
        if intervalo_horas > 0:
            tarea = asyncio.create_task(
                recolectar_periodicamente(recolectar, intervalo_horas * SEGUNDOS_POR_HORA)
            )
            logger.info("Recolección programada", extra={"cada_horas": intervalo_horas})
        try:
            yield
        finally:
            if tarea is not None:
                tarea.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await tarea
            liberar()

    app = FastAPI(
        title="ApplyOps",
        version=__version__,
        description="Ofertas recolectadas y puntuadas. El clic de postular es humano.",
        lifespan=ciclo_de_vida,
    )
    app.state.contenedor = contenedor
    app.middleware("http")(middleware_correlacion)
    registrar_manejadores(app)
    app.include_router(salud.router)
    app.include_router(ofertas.router)
    app.include_router(recolecciones.router)
    app.include_router(embudo.router)
    app.include_router(cotizador.router)
    app.include_router(postulaciones.router)
    app.include_router(contratos.router)
    app.include_router(documentos.router)
    return app
