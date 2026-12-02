"""Adaptador de Remotive (API pública, sin autenticación).

Endpoint: `GET https://remotive.com/api/remote-jobs?category=software-dev&limit=…`. Contrato
verificado contra una respuesta real el 2026-12-02 (`tests/fixtures/remotive.json`):

- Raíz: `jobs[]`, `job-count`, `total-job-count` y avisos legales (`0-legal-notice`).
- Cada oferta: `id`, `url` (la página en Remotive), `title`, `company_name`, `tags`, `job_type`,
  `publication_date` (ISO sin zona: se toma como UTC), `candidate_required_location`,
  `salary` (TEXTO LIBRE: «$3.5k–$5k/month», «$57K - $67K», «$14/hour»…) y `description` (HTML).

Condiciones de uso (aviso legal de la API): 1) **enlazar a la URL de Remotive y nombrar a Remotive
como fuente**: por eso `Oferta.url` es SIEMPRE la página de Remotive, nunca un enlace directo a la
empresa, y la UI muestra «Vía Remotive»; 2) **máximo 4 consultas al día** («no hace falta pedir
los datos con más frecuencia»): una sola descarga (`category=software-dev`), cacheada en memoria
`intervalo_horas` (mínimo 6 → 4 al día), y cada consulta del perfil filtra esa descarga en el
cliente. Reiniciar el proceso vacía la caché: reiniciar muchas veces en un día gasta cupo. Remotive
publica con 24 h de retraso; 3) no pasar sus ofertas a terceros (no se hace).

Ubicación: «Worldwide»/«Anywhere»/vacío → `REMOTO`; países o regiones → ver `ubicacion.py`
(una región que incluye a Chile, como LATAM o Americas, equivale a sin restricción).

Sueldo: texto libre a USD mensual con `sueldos.parsear_sueldo_texto` (best-effort: si no se
entiende, o no es USD, queda sin publicar).

Una oferta con forma inesperada se omite con un warning y deja el resultado `completa=False`.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-02
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from applyops.adapters.outbound.cache_ttl import CacheTtl
from applyops.adapters.outbound.http_resiliente import ClienteHttpResiliente
from applyops.adapters.outbound.mapeo import mapear_seguro
from applyops.adapters.outbound.sueldos import parsear_sueldo_texto
from applyops.adapters.outbound.texto import calza_consulta, texto_de_busqueda, texto_plano
from applyops.adapters.outbound.ubicacion import modalidad_remota
from applyops.domain.errores import FuenteNoDisponibleError
from applyops.domain.oferta import Oferta
from applyops.domain.puertos import ResultadoBusqueda

NOMBRE = "remotive"
URL_BASE = "https://remotive.com/api/remote-jobs"
CATEGORIA = "software-dev"
# Tope de ofertas que se piden en la única descarga; si la categoría tiene más, `completa=False`.
LIMITE_DESCARGA = 100
# Remotive pide no consultar más de 4 veces al día: 24 h / 4 = 6 h entre descargas.
INTERVALO_MINIMO_HORAS = 6.0
SEGUNDOS_POR_HORA = 3600
# Tras un fallo, las demás consultas del mismo ciclo no repiten la descarga durante este lapso.
SEGUNDOS_RECUERDO_DE_ERROR = 60.0


@dataclass(frozen=True, slots=True)
class _Descarga:
    """Lo descargado, cada oferta con su texto normalizado para filtrar por consulta."""

    entradas: tuple[tuple[Oferta, str], ...]
    completa: bool


class FuenteRemotive:
    """Implementa el puerto `FuenteOfertas` para Remotive: una descarga, muchos filtros."""

    nombre = NOMBRE

    def __init__(
        self,
        http: ClienteHttpResiliente,
        url_base: str = URL_BASE,
        intervalo_horas: float = INTERVALO_MINIMO_HORAS,
        reloj: Callable[[], float] = time.monotonic,
    ) -> None:
        if intervalo_horas < INTERVALO_MINIMO_HORAS:
            raise ValueError(
                f"Remotive pide máx. 4 consultas al día: el intervalo mínimo es "
                f"{INTERVALO_MINIMO_HORAS:g} h"
            )
        self._http = http
        self._url = url_base
        self._cache: CacheTtl[_Descarga] = CacheTtl(
            intervalo_horas * SEGUNDOS_POR_HORA,
            reloj,
            ttl_error_segundos=SEGUNDOS_RECUERDO_DE_ERROR,
        )

    def buscar(self, consulta: str) -> ResultadoBusqueda:
        """Las ofertas de la descarga vigente que mencionan la consulta (palabra completa).

        Es completo si la descarga trajo todo lo que Remotive dice tener y no omitió ofertas.
        """
        descarga = self._cache.obtener(CATEGORIA, self._descargar)
        ofertas = [o for o, texto in descarga.entradas if calza_consulta(texto, consulta)]
        return ResultadoBusqueda(ofertas, descarga.completa)

    def _descargar(self) -> _Descarga:
        cuerpo = self._http.get_json(
            self._url, params={"category": CATEGORIA, "limit": LIMITE_DESCARGA}
        )
        if not isinstance(cuerpo, dict) or not isinstance(cuerpo.get("jobs"), list):
            raise FuenteNoDisponibleError(
                NOMBRE, "respuesta sin la lista 'jobs': ¿cambió el contrato?"
            )
        entradas, omitidas = mapear_seguro(cuerpo["jobs"], _mapear_con_texto, NOMBRE)
        total = cuerpo.get("total-job-count")
        recortada = isinstance(total, int) and total > len(cuerpo["jobs"])
        return _Descarga(tuple(entradas), completa=not omitidas and not recortada)


def _mapear_con_texto(item: dict[str, Any]) -> tuple[Oferta, str]:
    oferta = mapear_oferta(item)
    etiquetas = " ".join(str(t) for t in item.get("tags") or ())
    return oferta, texto_de_busqueda(oferta.titulo, etiquetas, oferta.descripcion)


def mapear_oferta(item: dict[str, Any]) -> Oferta:
    """Traduce un elemento de `jobs` al modelo del dominio. Pura: testeable con el fixture."""
    modalidad, paises = modalidad_remota(_territorios(item.get("candidate_required_location")))
    minimo, maximo = parsear_sueldo_texto(str(item.get("salary") or ""))
    return Oferta(
        fuente=NOMBRE,
        id_externo=str(item["id"]),
        titulo=item["title"].strip(),
        empresa=str(item.get("company_name") or "").strip() or "desconocida",
        url=item["url"],
        descripcion=texto_plano(item.get("description") or ""),
        modalidad=modalidad,
        paises=paises,
        sueldo_min_usd=minimo,
        sueldo_max_usd=maximo,
        publicada_en=_fecha(item.get("publication_date")),
    )


def _territorios(ubicacion: Any) -> list[str]:
    """«Americas, LATAM, Canada, USA timezones» → sus partes; vacío = sin restricción."""
    if not isinstance(ubicacion, str):
        return []
    return [parte.strip() for parte in ubicacion.split(",") if parte.strip()]


def _fecha(texto: Any) -> datetime | None:
    """ISO sin zona («2026-11-29T18:56:57»): Remotive publica en UTC."""
    if not isinstance(texto, str):
        return None
    try:
        fecha = datetime.fromisoformat(texto)
    except ValueError:
        return None
    return fecha if fecha.tzinfo else fecha.replace(tzinfo=UTC)
