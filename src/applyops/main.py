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

Desde la 0.12.0 (hito 6, la parte que no depende del VPS) `crear_app` recibe sus opciones en un
`OpcionesApi` declarativo (intervalos, token, cupos por hora, drenaje) que en producción sale de
`Settings`, y monta, de afuera hacia adentro: correlación → observabilidad (access log JSON y
métricas) → token → límites de frecuencia. Expone `/metrics` y `/avisos/diario`, y arma el
resumen diario (`ResumirDia`) sobre los mismos casos de uso de consulta. Al apagar, `_drenar()`
cancela las tareas programadas y espera EN PARALELO (un solo tope, `drenaje_s`) a que ningún
recolector tenga un ciclo en curso, manual incluido; si alguno no termina, no se cierran el cliente
HTTP ni el motor (revisión Sourcery, PR #16). Con token, el OpenAPI declara el esquema Bearer.

Desde la 0.14.0, al arrancar re-puntúa las oportunidades vigentes con los criterios recién leídos
(`_repuntuar_al_arrancar`: tarea aparte con reintentos espaciados, cancelada al apagar); un fallo
se avisa y no impide arrancar. Desde la 0.15.0 hace lo mismo con las ofertas (perfil de
`busqueda.yaml`). Una tarea por recolector (`_arrancar_recolector`): primero re-puntúa y recién
después arranca su recolección periódica, para que el primer ciclo no se omita por encontrar el
candado tomado; si una recolección manual lo tiene, espera a que lo suelte y reintenta (revisión
Sourcery, PR #27).

Refactor: Nicolás Cano Leal / Fecha: 2026-12-05
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Protocol

import anthropic
import httpx
from fastapi import FastAPI
from pydantic import SecretStr

from applyops import __version__
from applyops.adapters.inbound.api import (
    avisos,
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
from applyops.adapters.inbound.api.observabilidad import MetricasHttp, middleware_observabilidad
from applyops.adapters.inbound.api.observabilidad import router as router_metricas
from applyops.adapters.inbound.api.proteccion import (
    declarar_bearer,
    middleware_limites,
    middleware_token,
    reglas_limite,
)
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
from applyops.application.avisos import ResumirDia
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
from applyops.domain.errores import (
    RecoleccionEnCursoError,
    RecoleccionOportunidadesEnCursoError,
)
from applyops.domain.puertos import FuenteOfertas
from applyops.domain.servicios.puertos import FuenteOportunidades
from applyops.infra.db import crear_motor, crear_sesiones
from applyops.infra.logs import configurar_logs
from applyops.infra.programador import recolectar_periodicamente
from applyops.infra.settings import Settings

logger = logging.getLogger(__name__)

SEGUNDOS_POR_HORA = 3600


@dataclass(frozen=True, slots=True)
class OpcionesApi:
    """Lo que la app necesita además del contenedor. Por defecto: lo de un entorno local.

    `cupos_por_hora` usa las claves de `proteccion.CUPO_DE` (`recolecciones`, `documentos`);
    0 = sin límite. Sin `token`, la API no pide autenticación. `esperas_repuntuar_s`: antes de cada
    intento de re-puntuar al arrancar (el primero inmediato); los tests los acortan.
    """

    intervalo_horas: float = 0
    intervalo_oportunidades_horas: float = 0
    token: SecretStr | None = None
    cupos_por_hora: Mapping[str, int] = field(
        default_factory=lambda: {"recolecciones": 0, "documentos": 0}
    )
    drenaje_s: float = 30
    esperas_repuntuar_s: tuple[float, ...] = (0, 5, 15, 60, 300)

    @classmethod
    def desde_settings(cls, settings: Settings) -> OpcionesApi:
        return cls(
            intervalo_horas=settings.recoleccion_intervalo_horas,
            intervalo_oportunidades_horas=settings.recoleccion_oportunidades_intervalo_horas,
            token=settings.api_token,
            cupos_por_hora={
                "recolecciones": settings.limite_recolecciones_por_hora,
                "documentos": settings.limite_documentos_por_hora,
            },
            drenaje_s=settings.apagado_drenaje_segundos,
        )


def _ahora() -> datetime:
    return datetime.now(UTC)


class _Repuntuable(Protocol):
    def repuntuar(self) -> int: ...

    def esperar_libre(self, timeout_s: float) -> bool: ...


# Cada cuánto vuelve a mirar el candado mientras una recolección lo tiene: acota lo que tarda en
# notar la cancelación al apagar (el hilo de `esperar_libre` no se puede interrumpir).
ESPERA_CANDADO_S = 5.0


async def _repuntuar_al_arrancar(
    recolector: _Repuntuable, esperas_s: Sequence[float], nombre: str
) -> None:
    """Re-puntúa lo guardado con el perfil o los criterios recién leídos, con reintentos.

    Si hay una recolección en curso (una manual pedida apenas arrancó), espera a que suelte el
    candado y vuelve a intentar sin gastar un reintento: esa recolección re-puntúa al terminar, pero
    si falla antes, nadie más lo haría hasta el próximo ciclo. `nombre` (ofertas u oportunidades)
    va en los logs.
    """
    for intento, espera in enumerate(esperas_s, start=1):
        await asyncio.sleep(espera)
        while True:
            try:
                await asyncio.to_thread(recolector.repuntuar)
                return
            except RecoleccionEnCursoError, RecoleccionOportunidadesEnCursoError:
                while not await asyncio.to_thread(recolector.esperar_libre, ESPERA_CANDADO_S):
                    pass
            except Exception:
                logger.warning(
                    "No se pudo re-puntuar al arrancar",
                    extra={"recolector": nombre, "intento": intento, "de": len(esperas_s)},
                    exc_info=True,
                )
                break
    logger.error(
        "Re-puntuar al arrancar se rindió: se reintentará en la próxima recolección",
        extra={"recolector": nombre, "intentos": len(esperas_s)},
    )


class _RecolectorProgramable(_Repuntuable, Protocol):
    def ejecutar(self) -> object: ...


async def _arrancar_recolector(
    recolector: _RecolectorProgramable, horas: float, nombre: str, opciones: OpcionesApi
) -> None:
    """Re-puntúa lo guardado y, si hay intervalo, recién entonces arranca la recolección periódica.

    En la misma tarea y en ese orden: si corrieran a la vez, el primer ciclo programado podía
    encontrar el candado tomado por el re-puntaje, omitirse y dejar la bandeja sin recolectar
    hasta el intervalo siguiente (horas).
    """
    await _repuntuar_al_arrancar(recolector, opciones.esperas_repuntuar_s, nombre)
    if horas > 0:
        await recolectar_periodicamente(
            recolector, horas * SEGUNDOS_POR_HORA, nombre=nombre, drenaje_s=opciones.drenaje_s
        )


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
    consultar = ConsultarOfertas(repo, reloj=_ahora)
    consultar_oportunidades = ConsultarOportunidades(repo_oportunidades, reloj=_ahora)
    postulaciones = SeguirPostulaciones(
        repo_postulaciones, repo, reloj=_ahora, repo_documentos=repo_documentos
    )
    contenedor = Contenedor(
        recolectar=RecolectarOfertas(
            fuentes_ofertas, repo, perfil, reloj=_ahora, deshabilitadas=deshabilitadas
        ),
        consultar=consultar,
        registrar=RegistrarOfertaManual(repo, perfil, reloj=_ahora),
        repo=repo,
        embudo=embudo,
        cotizador=Cotizador(catalogo, repo_embudo, reloj=_ahora),
        postulaciones=postulaciones,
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
        consultar_oportunidades=consultar_oportunidades,
        llevar_al_embudo=LlevarAlEmbudo(repo_oportunidades, embudo),
        resumir_dia=ResumirDia(consultar, consultar_oportunidades, postulaciones, reloj=_ahora),
    )

    def liberar() -> None:
        cliente.close()
        if cliente_claude is not None:
            cliente_claude.close()
        motor.dispose()

    return contenedor, liberar


class _ConCandado(Protocol):
    def esperar_libre(self, timeout_s: float) -> bool: ...


async def _drenar(
    tareas: Sequence[asyncio.Task[None]], recolectores: Sequence[_ConCandado], drenaje_s: float
) -> bool:
    """Cancela las tareas programadas y espera, EN PARALELO y con un solo tope, a que terminen y a
    que ningún recolector tenga un ciclo en curso (también uno manual). ¿Quedó todo libre?

    En paralelo para que el apagado total no pase de `drenaje_s` aunque haya dos recolecciones
    (revisión Sourcery, PR #16: en serie podía superar el `stop_grace_period` de Compose).
    """
    for tarea in tareas:
        tarea.cancel()
    libres = await asyncio.gather(
        *(asyncio.to_thread(r.esperar_libre, drenaje_s) for r in recolectores),
        *tareas,
        return_exceptions=True,
    )
    return all(libre is True for libre in libres[: len(recolectores)])


def crear_app(contenedor: Contenedor | None = None, opciones: OpcionesApi | None = None) -> FastAPI:
    """Construye la app. Sin `contenedor`, lo arma desde el entorno (producción)."""
    liberar: Callable[[], None] = lambda: None  # noqa: E731 - no-op si el contenedor viene de afuera
    if contenedor is None:
        settings = Settings()
        configurar_logs(settings.log_level)
        contenedor, liberar = construir_contenedor(settings)
        opciones = OpcionesApi.desde_settings(settings)
    opciones = opciones or OpcionesApi()
    if opciones.token is None:
        logger.warning("API sin token: solo debe escuchar en 127.0.0.1")
    recolectores = (contenedor.recolectar, contenedor.recolectar_oportunidades)
    programadas = (
        (contenedor.recolectar, opciones.intervalo_horas, "ofertas"),
        (
            contenedor.recolectar_oportunidades,
            opciones.intervalo_oportunidades_horas,
            "oportunidades",
        ),
    )

    @asynccontextmanager
    async def ciclo_de_vida(_: FastAPI) -> AsyncIterator[None]:
        # Los criterios se leen al arrancar: re-puntuar deja la bandeja ordenada sin esperar a una
        # recolección (que puede ser solo manual). En segundo plano y con reintentos: si la base aún
        # no responde, la API arranca igual (`/ready` dirá lo de la base) y lo vuelve a intentar.
        tareas: list[asyncio.Task[None]] = []
        for recolector, horas, nombre in programadas:
            tareas.append(
                asyncio.create_task(
                    _arrancar_recolector(recolector, horas, nombre, opciones), name=nombre
                )
            )
            if horas > 0:
                logger.info(
                    "Recolección programada", extra={"recolector": nombre, "cada_horas": horas}
                )
        try:
            yield
        finally:
            if await _drenar(tareas, recolectores, opciones.drenaje_s):
                liberar()
            else:
                # Un hilo no se puede matar: cerrar cliente y motor bajo sus pies lo haría fallar
                # a medias. El proceso está saliendo y el sistema libera las conexiones igual.
                logger.warning(
                    "Una recolección no terminó en el drenaje: no se cierran cliente ni base",
                    extra={"drenaje_s": opciones.drenaje_s},
                )

    app = FastAPI(
        title="ApplyOps",
        version=__version__,
        description="Ofertas recolectadas y puntuadas. El clic de postular es humano.",
        lifespan=ciclo_de_vida,
    )
    app.state.contenedor = contenedor
    app.state.metricas = MetricasHttp(contenedor)
    # Starlette ejecuta primero el ÚLTIMO middleware agregado: se agregan de adentro hacia afuera.
    app.middleware("http")(middleware_limites(reglas_limite(dict(opciones.cupos_por_hora))))
    if opciones.token is not None:
        app.middleware("http")(middleware_token(opciones.token))
        declarar_bearer(app)
    app.middleware("http")(middleware_observabilidad(app.state.metricas))
    app.middleware("http")(middleware_correlacion)
    registrar_manejadores(app)
    for modulo_router in (
        salud.router,
        router_metricas,
        ofertas.router,
        recolecciones.router,
        fuentes.router,
        embudo.router,
        cotizador.router,
        postulaciones.router,
        contratos.router,
        documentos.router,
        oportunidades_externas.router,
        avisos.router,
    ):
        app.include_router(modulo_router)
    return app
