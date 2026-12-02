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
el error aparece solo al generar. Desde la 0.10.0 arma las oportunidades externas: criterios YAML,
repositorio, las fuentes Mercado Público (solo corre con `MERCADOPUBLICO_TICKET`) y Get on Board
freelance, y los tres casos de uso; su recolección programada es una tarea aparte con su
propio intervalo. Desde la 0.11.0 suma las fuentes Remotive y Himalayas (cada una se puede apagar
por configuración) y las de los ATS de las empresas objetivo (Greenhouse, Lever, Ashby; solo se
arma la de un proveedor si hay empresas suyas en el YAML), y expone el router `/fuentes`. Las
apagadas se informan igual en `/fuentes` como no habilitadas.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-02
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime

import anthropic
import httpx
from fastapi import FastAPI

from applyops import __version__
from applyops.adapters.inbound.api import (
    contratos,
    cotizador,
    documentos,
    embudo,
    fuentes,
    ofertas,
    oportunidades_externas,
    postulaciones,
    recolecciones,
    salud,
)
from applyops.adapters.inbound.api.contenedor import Contenedor
from applyops.adapters.inbound.api.correlacion import middleware_correlacion
from applyops.adapters.inbound.api.errores import registrar_manejadores
from applyops.adapters.outbound.ats import FuenteAshby, FuenteGreenhouse, FuenteLever
from applyops.adapters.outbound.catalogo_yaml import cargar_catalogo
from applyops.adapters.outbound.criterios_oportunidades_yaml import cargar_criterios
from applyops.adapters.outbound.empresas_objetivo_yaml import cargar_empresas
from applyops.adapters.outbound.getonboard import FuenteGetOnBoard
from applyops.adapters.outbound.getonboard_freelance import FuenteGetOnBoardFreelance
from applyops.adapters.outbound.himalayas import FuenteHimalayas
from applyops.adapters.outbound.http_resiliente import ClienteHttpResiliente, crear_cliente
from applyops.adapters.outbound.mercadopublico import FuenteMercadoPublico
from applyops.adapters.outbound.pdf_fpdf import GeneradorPdfFpdf
from applyops.adapters.outbound.perfil_cv_yaml import FuentePerfilCvYaml
from applyops.adapters.outbound.perfil_yaml import cargar_perfil
from applyops.adapters.outbound.redactor_claude import RedactorClaude
from applyops.adapters.outbound.remotive import FuenteRemotive
from applyops.adapters.outbound.repo_contratos_sqlalchemy import RepoContratosSqlAlchemy
from applyops.adapters.outbound.repo_documentos_sqlalchemy import RepoDocumentosSqlAlchemy
from applyops.adapters.outbound.repo_embudo_sqlalchemy import RepoEmbudoSqlAlchemy
from applyops.adapters.outbound.repo_oportunidades_externas_sqlalchemy import (
    RepoOportunidadesExternasSqlAlchemy,
)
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
from applyops.application.servicios.oportunidades_externas import (
    ConsultarOportunidades,
    LlevarAlEmbudo,
    RecolectarOportunidades,
)
from applyops.domain.puertos import FuenteOfertas
from applyops.domain.servicios.puertos import FuenteOportunidades
from applyops.infra.db import crear_motor, crear_sesiones
from applyops.infra.logs import configurar_logs
from applyops.infra.programador import recolectar_periodicamente
from applyops.infra.settings import Settings

logger = logging.getLogger(__name__)

SEGUNDOS_POR_HORA = 3600


def _ahora() -> datetime:
    return datetime.now(UTC)


def _armar_fuentes_ofertas(
    settings: Settings, cliente: httpx.Client
) -> tuple[list[FuenteOfertas], list[str]]:
    """Las fuentes de ofertas habilitadas y los nombres de las que quedaron apagadas.

    Get on Board siempre corre. Remotive y Himalayas, según su variable `*_HABILITADA`. Greenhouse,
    Lever y Ashby, solo si el YAML de empresas objetivo tiene al menos una empresa de ese proveedor.
    """

    def http(nombre: str) -> ClienteHttpResiliente:
        return ClienteHttpResiliente(cliente, nombre, intentos=settings.http_reintentos)

    fuentes: list[FuenteOfertas] = [
        FuenteGetOnBoard(
            http("getonboard"),
            url_base=settings.getonboard_url_base,
            max_paginas=settings.getonboard_max_paginas,
        )
    ]
    deshabilitadas: list[str] = []
    if settings.remotive_habilitada:
        fuentes.append(
            FuenteRemotive(http("remotive"), intervalo_horas=settings.remotive_intervalo_horas)
        )
    else:
        deshabilitadas.append("remotive")
    if settings.himalayas_habilitada:
        fuentes.append(
            FuenteHimalayas(http("himalayas"), max_paginas=settings.himalayas_max_paginas)
        )
    else:
        deshabilitadas.append("himalayas")
    empresas = cargar_empresas(settings.empresas_objetivo_path)
    for clase in (FuenteGreenhouse, FuenteLever, FuenteAshby):
        fuente = clase(http(clase.nombre), empresas)
        if fuente.empresas:
            fuentes.append(fuente)
        else:
            deshabilitadas.append(clase.nombre)
    return fuentes, deshabilitadas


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
    fuentes_ofertas, deshabilitadas = _armar_fuentes_ofertas(settings, cliente)
    repo_postulaciones = RepoPostulacionesSqlAlchemy(sesiones)
    repo_documentos = RepoDocumentosSqlAlchemy(sesiones)
    repo_oportunidades = RepoOportunidadesExternasSqlAlchemy(sesiones)
    criterios = cargar_criterios(settings.perfil_oportunidades_path)
    embudo = GestionarEmbudo(repo_embudo, reloj=_ahora, repo_contratos=repo_contratos)
    fuentes_oportunidades: list[FuenteOportunidades] = [
        FuenteMercadoPublico(
            ClienteHttpResiliente(cliente, "mercadopublico", intentos=settings.http_reintentos),
            criterios,
            settings.mercadopublico_ticket,
            url_base=settings.mercadopublico_url_base,
            max_detalles=settings.mercadopublico_max_detalles,
            pausa_ms=settings.mercadopublico_pausa_ms,
        ),
        FuenteGetOnBoardFreelance(
            ClienteHttpResiliente(
                cliente, "getonboard_freelance", intentos=settings.http_reintentos
            ),
            url_base=settings.getonboard_url_base,
        ),
    ]
    logger.info("Mercado Público", extra={"configurado": settings.hay_ticket_mercadopublico})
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
        recolectar=RecolectarOfertas(
            fuentes_ofertas, repo, perfil, reloj=_ahora, deshabilitadas=deshabilitadas
        ),
        consultar=ConsultarOfertas(repo, reloj=_ahora),
        registrar=RegistrarOfertaManual(repo, perfil, reloj=_ahora),
        repo=repo,
        embudo=embudo,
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
        recolectar_oportunidades=RecolectarOportunidades(
            fuentes_oportunidades, repo_oportunidades, criterios, reloj=_ahora
        ),
        consultar_oportunidades=ConsultarOportunidades(repo_oportunidades, reloj=_ahora),
        llevar_al_embudo=LlevarAlEmbudo(repo_oportunidades, embudo),
    )

    def liberar() -> None:
        cliente.close()
        if cliente_claude is not None:
            cliente_claude.close()
        motor.dispose()

    return contenedor, liberar


def crear_app(
    contenedor: Contenedor | None = None,
    intervalo_horas: float = 0,
    intervalo_oportunidades_horas: float = 0,
) -> FastAPI:
    """Construye la app. Sin `contenedor`, lo arma desde el entorno (producción)."""
    liberar: Callable[[], None] = lambda: None  # noqa: E731 - no-op si el contenedor viene de afuera
    if contenedor is None:
        settings = Settings()
        configurar_logs(settings.log_level)
        contenedor, liberar = construir_contenedor(settings)
        intervalo_horas = settings.recoleccion_intervalo_horas
        intervalo_oportunidades_horas = settings.recoleccion_oportunidades_intervalo_horas
    recolectar = contenedor.recolectar
    recolectar_oportunidades = contenedor.recolectar_oportunidades

    @asynccontextmanager
    async def ciclo_de_vida(_: FastAPI) -> AsyncIterator[None]:
        tareas: list[asyncio.Task[None]] = []
        if intervalo_horas > 0:
            tareas.append(
                asyncio.create_task(
                    recolectar_periodicamente(recolectar, intervalo_horas * SEGUNDOS_POR_HORA)
                )
            )
            logger.info("Recolección programada", extra={"cada_horas": intervalo_horas})
        if intervalo_oportunidades_horas > 0:
            tareas.append(
                asyncio.create_task(
                    recolectar_periodicamente(
                        recolectar_oportunidades,
                        intervalo_oportunidades_horas * SEGUNDOS_POR_HORA,
                        nombre="oportunidades",
                    )
                )
            )
            logger.info(
                "Recolección de oportunidades programada",
                extra={"cada_horas": intervalo_oportunidades_horas},
            )
        try:
            yield
        finally:
            for tarea in tareas:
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
    app.include_router(fuentes.router)
    app.include_router(embudo.router)
    app.include_router(cotizador.router)
    app.include_router(postulaciones.router)
    app.include_router(contratos.router)
    app.include_router(documentos.router)
    app.include_router(oportunidades_externas.router)
    return app
