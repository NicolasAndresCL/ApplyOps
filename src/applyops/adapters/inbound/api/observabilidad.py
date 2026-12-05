"""Métricas Prometheus (`GET /metrics`) y access log estructurado (0.12.0, ADR 0009).

**Access log**: uvicorn escribe el suyo en texto plano y sin `correlation_id`; se apaga
(`--no-access-log`) y esta capa escribe una línea JSON por petición con método, ruta (la PLANTILLA,
p. ej. `/ofertas/{clave}`, para no llenar los logs de ids), estado y duración. Un 401 o un 429 salen
con `ruta = sin_ruta`: los middlewares de protección cortan ANTES del enrutamiento (qué regla negó
la petición queda en su propia línea de log). Las sondas
(`/health`, `/ready`, `/metrics`) van en DEBUG: el healthcheck cada 30 s taparía lo demás.

**Métricas**, en un `CollectorRegistry` propio por app (los tests arman muchas apps y el registro
global chocaría por nombres repetidos):

- `applyops_http_peticiones_total{metodo,ruta,estado}` y
  `applyops_http_duracion_segundos{metodo,ruta}`: tasa de error y latencia (síntoma, no causa).
- Fuentes, leídas del estado en memoria de los casos de uso al momento del scrape (no se
  duplica estado): `applyops_fuente_ultimo_ciclo_timestamp_seconds`, `…_ultimo_ciclo_con_error`,
  `…_ultimas_encontradas`, `…_habilitada` y `…_circuito_abierto` (solo ofertas), con la etiqueta
  `tipo` = `ofertas` | `oportunidades`. Con el timestamp se alerta por dato viejo
  (`time() - … > 2 ciclos`), que es lo que de verdad le importa al usuario.
- `applyops_info{version}` = 1.

Un ciclo de oportunidades `parcial` cuenta como `ultimo_ciclo_con_error` = 1 (revisión Sourcery,
PR #16): lo que falta no llegó.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-05
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass

from fastapi import APIRouter, Request, Response
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Histogram,
    generate_latest,
)
from prometheus_client.core import GaugeMetricFamily, Metric
from prometheus_client.registry import Collector

from applyops import __version__
from applyops.adapters.inbound.api.contenedor import Contenedor
from applyops.adapters.inbound.api.proteccion import Middleware, Siguiente

logger = logging.getLogger("applyops.acceso")

RUTAS_DE_SONDA = frozenset({"/health", "/ready", "/metrics"})
# Peticiones que no calzan con ninguna ruta (404): una sola etiqueta, no una por path inventado.
RUTA_DESCONOCIDA = "sin_ruta"
# Un ciclo «parcial» también es degradación: lo que falta no llegó (revisión Sourcery, PR #16).
ESTADOS_CON_ERROR = frozenset({"error", "parcial"})
# Cubre desde lo instantáneo hasta una recolección o un CV con Claude (~2 min).
LIMITES_DURACION_S = (0.01, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30, 60, 120)
MS_POR_SEGUNDO = 1000


@dataclass(frozen=True, slots=True)
class FilaFuente:
    """Una fuente vista desde las métricas, sin importar si es de ofertas o de oportunidades."""

    tipo: str
    nombre: str
    habilitada: bool
    ultimo_ciclo: float | None
    con_error: bool
    encontradas: int
    circuito_abierto: bool | None  # None = la fuente no tiene breaker


def filas_de_fuentes(contenedor: Contenedor) -> list[FilaFuente]:
    """Aplana el estado de las fuentes de ofertas y de oportunidades a filas comparables."""
    ofertas = [
        FilaFuente(
            tipo="ofertas",
            nombre=e.nombre,
            habilitada=e.habilitada,
            ultimo_ciclo=e.ultima_en.timestamp() if e.ultima_en else None,
            con_error=bool(e.ultima and e.ultima.error),
            encontradas=e.ultima.encontradas if e.ultima else 0,
            circuito_abierto=e.circuito_abierto_hasta is not None,
        )
        for e in contenedor.recolectar.estado_fuentes()
    ]
    oportunidades = [
        FilaFuente(
            tipo="oportunidades",
            nombre=e.nombre,
            habilitada=e.configurada,
            ultimo_ciclo=e.ultima_en.timestamp() if e.ultima_en else None,
            con_error=bool(e.ultima and e.ultima.estado in ESTADOS_CON_ERROR),
            encontradas=e.ultima.encontradas if e.ultima else 0,
            circuito_abierto=None,
        )
        for e in contenedor.recolectar_oportunidades.estado_fuentes()
    ]
    return ofertas + oportunidades


# Métricas por fuente, declaradas: (sufijo, ayuda, cómo sacar el valor; None = no se emite).
METRICAS_FUENTE: tuple[tuple[str, str, Callable[[FilaFuente], float | None]], ...] = (
    ("habilitada", "1 si la fuente está habilitada o configurada", lambda f: float(f.habilitada)),
    (
        "ultimo_ciclo_timestamp_seconds",
        "Momento (epoch) del último ciclo de la fuente en este proceso",
        lambda f: f.ultimo_ciclo,
    ),
    (
        "ultimo_ciclo_con_error",
        "1 si el último ciclo terminó con error",
        lambda f: float(f.con_error),
    ),
    ("ultimas_encontradas", "Resultados del último ciclo", lambda f: float(f.encontradas)),
    (
        "circuito_abierto",
        "1 si el circuit breaker de la fuente está abierto (se la salta)",
        lambda f: None if f.circuito_abierto is None else float(f.circuito_abierto),
    ),
)


class ColectorFuentes(Collector):
    """Lee el estado de las fuentes en cada scrape: siempre al día, sin contadores paralelos."""

    def __init__(self, contenedor: Contenedor) -> None:
        self._contenedor = contenedor

    def collect(self) -> Iterator[Metric]:
        filas = filas_de_fuentes(self._contenedor)
        for sufijo, ayuda, valor_de in METRICAS_FUENTE:
            familia = GaugeMetricFamily(
                f"applyops_fuente_{sufijo}", ayuda, labels=["tipo", "fuente"]
            )
            for fila in filas:
                valor = valor_de(fila)
                if valor is not None:
                    familia.add_metric([fila.tipo, fila.nombre], valor)
            yield familia
        info = GaugeMetricFamily(
            "applyops_info", "Versión de ApplyOps en ejecución", labels=["version"]
        )
        info.add_metric([__version__], 1)
        yield info


class MetricasHttp:
    """Registro propio con las métricas HTTP y el colector de fuentes."""

    def __init__(self, contenedor: Contenedor) -> None:
        self.registro = CollectorRegistry()
        self.peticiones = Counter(
            "applyops_http_peticiones",
            "Peticiones atendidas por método, ruta (plantilla) y estado",
            ["metodo", "ruta", "estado"],
            registry=self.registro,
        )
        self.duracion = Histogram(
            "applyops_http_duracion_segundos",
            "Duración de las peticiones por método y ruta (plantilla)",
            ["metodo", "ruta"],
            buckets=LIMITES_DURACION_S,
            registry=self.registro,
        )
        self.registro.register(ColectorFuentes(contenedor))

    def observar(self, metodo: str, ruta: str, estado: int, duracion_s: float) -> None:
        self.peticiones.labels(metodo, ruta, str(estado)).inc()
        self.duracion.labels(metodo, ruta).observe(duracion_s)


def plantilla_de_ruta(request: Request) -> str:
    """La plantilla de la ruta que atendió (`/ofertas/{clave}`), o `sin_ruta` si ninguna calzó.

    FastAPI deja la ruta en `scope["route"]` al resolverla; el middleware comparte el mismo `scope`.
    """
    ruta = request.scope.get("route")
    plantilla = getattr(ruta, "path", None)
    return plantilla if isinstance(plantilla, str) else RUTA_DESCONOCIDA


def middleware_observabilidad(metricas: MetricasHttp) -> Middleware:
    """Mide y registra cada petición. Va dentro del de correlación: el log lleva el id."""

    async def observar(request: Request, siguiente: Siguiente) -> Response:
        inicio = time.perf_counter()
        estado = 500  # si la ruta revienta, el middleware de correlación responde 500
        try:
            respuesta = await siguiente(request)
            estado = respuesta.status_code
            return respuesta
        finally:
            duracion = time.perf_counter() - inicio
            ruta = plantilla_de_ruta(request)
            metricas.observar(request.method, ruta, estado, duracion)
            nivel = logging.DEBUG if request.url.path in RUTAS_DE_SONDA else logging.INFO
            logger.log(
                nivel,
                "Petición atendida",
                extra={
                    "metodo": request.method,
                    "ruta": ruta,
                    "estado": estado,
                    "duracion_ms": round(duracion * MS_POR_SEGUNDO, 1),
                },
            )

    return observar


router = APIRouter(tags=["salud"])


@router.get("/metrics", response_class=Response)
def metrics(request: Request) -> Response:
    """Métricas en formato de texto de Prometheus. Exige el token si `API_TOKEN` está definido."""
    metricas: MetricasHttp = request.app.state.metricas
    return Response(generate_latest(metricas.registro), media_type=CONTENT_TYPE_LATEST)
