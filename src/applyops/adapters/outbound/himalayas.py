"""Adaptador de Himalayas (API pública de ofertas remotas, sin API key).

Endpoint: `GET https://himalayas.app/jobs/api/search?q=<consulta>&worldwide=true&sort=recent&page=N`.
La búsqueda es nativa (no hay que filtrar en el cliente) y entrega 20 ofertas por página; no tiene
cursor (`?page=2`, `?page=3`…). Contrato verificado contra respuestas reales el 2026-12-02
(`tests/fixtures/himalayas_search.json`; un par de ofertas con restricción de país vienen del feed
general `/jobs/api`, que tiene el mismo formato):

- Raíz: `jobs[]`, `totalCount`, `limit`, `offset`, `updatedAt`.
- Oferta: `title`, `companyName`, `companySlug`, `guid` (URL canónica), `applicationLink`,
  `employmentType`, `minSalary`/`maxSalary`/`salaryPeriod`/`currency`, `seniority[]`
  (`Entry-level`, `Mid-level`, `Senior`, `Manager`, `Executive`), `locationRestrictions[]` (países;
  vacío = sin restricción), `description` (HTML o markdown con HTML), `pubDate`/`expiryDate`
  (epoch en segundos).

Condiciones de uso (términos de la API): toda acción «Apply» debe usar `applicationLink` (por eso
`Oferta.url` es ese enlace, nunca el del empleador) e identificar a Himalayas como fuente con un
enlace visible (la UI muestra «Vía Himalayas»); no pasar las ofertas a terceros; cachear y quitar
las ofertas vencidas. Sin API key los límites son bajos: se pagina hasta `max_paginas` (2 por
defecto) y, si quedan más páginas según `totalCount`, el resultado es `completa=False`.

Decisiones: el `id_externo` es `<companySlug>:<último tramo del guid>` y no el guid entero, porque
el guid es una URL con `/` y la clave de la oferta viaja en rutas de la API y de la UI
(`/ofertas/{clave}`), donde una `/` rompería el enrutado. El sueldo solo se acepta en USD; una
tarifa por hora se lleva a mensual con `sueldos.HORAS_POR_MES`. El nivel es el MENOR de los que
declara la oferta (una oferta «Mid-level, Senior» es accesible desde Mid-level).

Refactor: Nicolás Cano Leal / Fecha: 2026-12-02
"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from typing import Any

from applyops.adapters.outbound.http_resiliente import ClienteHttpResiliente
from applyops.adapters.outbound.mapeo import mapear_seguro
from applyops.adapters.outbound.sueldos import Periodo, rango_mensual_usd
from applyops.adapters.outbound.texto import texto_plano
from applyops.adapters.outbound.ubicacion import modalidad_remota
from applyops.domain.errores import FuenteNoDisponibleError
from applyops.domain.oferta import Oferta, Seniority
from applyops.domain.puertos import ResultadoBusqueda

NOMBRE = "himalayas"
URL_BASE = "https://himalayas.app/jobs/api/search"
POR_PAGINA = 20  # lo que entrega la API por página
MAX_PAGINAS = 2
# Largo máximo del id externo (la columna es de 250 y la clave suma el nombre de la fuente).
LARGO_MAXIMO_ID = 200

SENIORITIES = {
    "intern": Seniority.SIN_EXPERIENCIA,
    "internship": Seniority.SIN_EXPERIENCIA,
    "entry-level": Seniority.JUNIOR,
    "mid-level": Seniority.SEMI_SENIOR,
    "senior": Seniority.SENIOR,
    "manager": Seniority.SENIOR,
    "executive": Seniority.EXPERTO,
}
ORDEN_SENIORITY = tuple(Seniority)
PERIODOS = {"annual": Periodo.ANO, "monthly": Periodo.MES, "hourly": Periodo.HORA}


class FuenteHimalayas:
    """Implementa el puerto `FuenteOfertas` para Himalayas, con búsqueda nativa."""

    nombre = NOMBRE

    def __init__(
        self,
        http: ClienteHttpResiliente,
        url_base: str = URL_BASE,
        max_paginas: int = MAX_PAGINAS,
    ) -> None:
        self._http = http
        self._url = url_base
        self._max_paginas = max_paginas

    def buscar(self, consulta: str) -> ResultadoBusqueda:
        """Pagina hasta agotar `totalCount` o llegar al tope; incompleto si quedaron páginas."""
        ofertas: list[Oferta] = []
        completa = True
        for pagina in range(1, self._max_paginas + 1):
            cuerpo = self._http.get_json(
                self._url,
                params={"q": consulta, "worldwide": "true", "sort": "recent", "page": pagina},
            )
            datos, total, por_pagina = _validar_pagina(cuerpo)
            mapeadas, omitidas = mapear_seguro(datos, mapear_oferta, NOMBRE)
            ofertas.extend(mapeadas)
            if omitidas:
                completa = False
            if total is None:
                completa = False  # sin `totalCount` no se sabe si quedan páginas
                break
            if not datos or pagina * por_pagina >= total:
                break
            if pagina == self._max_paginas:
                completa = False  # quedan páginas sin leer: corte por el tope
        return ResultadoBusqueda(ofertas, completa)


def _validar_pagina(cuerpo: Any) -> tuple[list[Any], int | None, int]:
    """`jobs`, `totalCount` (None si falta) y el tamaño de página que declara la respuesta."""
    if not isinstance(cuerpo, dict) or not isinstance(cuerpo.get("jobs"), list):
        raise FuenteNoDisponibleError(NOMBRE, "respuesta sin la lista 'jobs': ¿cambió el contrato?")
    total = cuerpo.get("totalCount")
    limite = cuerpo.get("limit")
    return (
        cuerpo["jobs"],
        total if isinstance(total, int) else None,
        limite if isinstance(limite, int) and limite > 0 else POR_PAGINA,
    )


def mapear_oferta(item: dict[str, Any]) -> Oferta:
    """Traduce un elemento de `jobs` al modelo del dominio. Pura: testeable con el fixture."""
    modalidad, paises = modalidad_remota([str(p) for p in item.get("locationRestrictions") or ()])
    minimo, maximo = _sueldo(item)
    descripcion = texto_plano(item.get("description") or "") or texto_plano(
        item.get("excerpt") or ""
    )
    return Oferta(
        fuente=NOMBRE,
        id_externo=_id_externo(str(item["guid"]), str(item.get("companySlug") or "")),
        titulo=item["title"].strip(),
        empresa=str(item.get("companyName") or "").strip() or "desconocida",
        url=str(item.get("applicationLink") or item["guid"]),
        descripcion=descripcion,
        modalidad=modalidad,
        paises=paises,
        sueldo_min_usd=minimo,
        sueldo_max_usd=maximo,
        seniority=_seniority(item.get("seniority")),
        publicada_en=_fecha(item.get("pubDate")),
        vence_en=_fecha(item.get("expiryDate")),
    )


def _id_externo(guid: str, empresa: str) -> str:
    """`<empresa>:<último tramo del guid>`; si no se puede o es muy largo, un hash del guid."""
    tramo = guid.rstrip("/").rsplit("/", 1)[-1]
    if not tramo:
        return hashlib.sha256(guid.encode()).hexdigest()[:32]
    id_externo = f"{empresa}:{tramo}" if empresa else tramo
    if len(id_externo) > LARGO_MAXIMO_ID:
        return hashlib.sha256(guid.encode()).hexdigest()[:32]
    return id_externo


def _sueldo(item: dict[str, Any]) -> tuple[int | None, int | None]:
    """USD mensual `(mín, máx)`; otra moneda, periodo desconocido o cifras raras → sin publicar."""
    periodo = PERIODOS.get(str(item.get("salaryPeriod") or "").lower())
    if item.get("currency") != "USD" or periodo is None:
        return None, None
    return rango_mensual_usd(_cifra(item.get("minSalary")), _cifra(item.get("maxSalary")), periodo)


def _cifra(valor: Any) -> float | None:
    return float(valor) if isinstance(valor, int | float) and not isinstance(valor, bool) else None


def _seniority(niveles: Any) -> Seniority | None:
    """El menor nivel reconocido de la lista (`["Mid-level", "Senior"]` → semi senior)."""
    if not isinstance(niveles, list):
        return None
    mapeados = [
        SENIORITIES[n.lower()] for n in niveles if isinstance(n, str) and n.lower() in SENIORITIES
    ]
    return min(mapeados, key=ORDEN_SENIORITY.index) if mapeados else None


def _fecha(epoch: Any) -> datetime | None:
    return datetime.fromtimestamp(epoch, tz=UTC) if isinstance(epoch, int | float) else None
