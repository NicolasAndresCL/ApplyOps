"""Adaptadores de los tableros de empleo de empresas objetivo: Greenhouse, Lever y Ashby.

Cada empresa de `perfil/empresas_objetivo.yaml` publica sus vacantes en un ATS con API pública y
sin credenciales. Mientras un portal agregador muestra un subconjunto, el tablero de la empresa
trae TODAS sus vacantes, sin retraso. Contratos verificados contra respuestas reales el 2026-12-02
(`tests/fixtures/greenhouse_board.json`, `lever_postings.json`, `ashby_board.json`):

- **Greenhouse** `GET boards-api.greenhouse.io/v1/boards/<slug>/jobs?content=true`: `jobs[]` con
  `id`, `title`, `absolute_url`, `location.name`, `departments[]`, `first_published` y `content`
  (HTML ESCAPADO: `&lt;div&gt;`; se des-escapa y luego se quitan las etiquetas).
- **Lever** `GET api.lever.co/v0/postings/<slug>?mode=json`: lista de `id`, `text`, `hostedUrl`,
  `workplaceType` (`remote`|`hybrid`|`onsite`), `country` (ISO), `categories{location,
  allLocations, department, team}`, `descriptionPlain`, `lists[]`, `createdAt` (epoch en
  milisegundos) y, a veces, `salaryRange{min,max,currency,interval}`.
- **Ashby** `GET api.ashbyhq.com/posting-api/job-board/<slug>?includeCompensation=true`: `jobs[]`
  con `id`, `title`, `department`, `team`, `location`, `secondaryLocations[]`, `workplaceType`
  (`Remote`|`Hybrid`|`OnSite`), `isRemote`, `isListed`, `jobUrl`, `descriptionPlain`,
  `publishedAt` y `compensation.summaryComponents[]`.

Cada fuente descarga el tablero de cada empresa UNA vez por ciclo (caché de `ttl_segundos`, 15
minutos por defecto) y filtra por la consulta en el cliente, sobre título, equipo y descripción.
Una empresa caída no tumba a las demás: se registra, el resultado queda `completa=False` (no se
vence nada) y se siguen con las otras; si caen TODAS, se lanza `FuenteNoDisponibleError` para que el
circuit breaker lo cuente. El `slug` se codifica en la URL (`quote`) y además el YAML lo restringe a
caracteres seguros: nunca puede escapar de la ruta del proveedor.

Modalidad: en Greenhouse sale de `location.name` («Remote» → remoto; «Remote, <país>» → remoto
local; sin «remote» → desconocida); en Lever de `workplaceType`; en Ashby de `workplaceType`
(o `isRemote` si falta). Los países de un remoto salen de las partes «remote» de la ubicación y,
si no las hay, del país del puesto (ver `ubicacion.py`). La `fuente` de cada oferta es el proveedor
(`greenhouse`, `lever`, `ashby`) y la `empresa`, el nombre que se le puso en el YAML.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-02
"""

from __future__ import annotations

import logging
import time
from abc import ABC, abstractmethod
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import partial
from typing import Any, ClassVar
from urllib.parse import quote

from applyops.adapters.outbound.cache_ttl import CacheTtl
from applyops.adapters.outbound.http_resiliente import ClienteHttpResiliente
from applyops.adapters.outbound.mapeo import mapear_seguro
from applyops.adapters.outbound.sueldos import Periodo, rango_mensual_usd
from applyops.adapters.outbound.texto import (
    calza_consulta,
    texto_de_busqueda,
    texto_plano,
    texto_plano_escapado,
)
from applyops.adapters.outbound.ubicacion import (
    modalidad_remota,
    pais_de_codigo,
    pais_de_nombre,
    territorios_remotos,
)
from applyops.domain.empresas import EmpresaObjetivo, ProveedorAts
from applyops.domain.errores import FuenteNoDisponibleError
from applyops.domain.oferta import Modalidad, Oferta
from applyops.domain.puertos import ResultadoBusqueda

logger = logging.getLogger(__name__)

URL_GREENHOUSE = "https://boards-api.greenhouse.io/v1/boards/{slug}/jobs"
URL_LEVER = "https://api.lever.co/v0/postings/{slug}"
URL_ASHBY = "https://api.ashbyhq.com/posting-api/job-board/{slug}"
# El tablero entero se descarga una vez por ciclo; 15 min cubren un ciclo y sus reintentos manuales.
TTL_SEGUNDOS = 15 * 60
# Tras un fallo, las demás consultas del mismo ciclo no repiten la descarga durante este lapso.
SEGUNDOS_RECUERDO_DE_ERROR = 60.0
# Intervalos de pago de Lever y Ashby que se aceptan (los demás, p. ej. por semana, se ignoran).
PERIODOS_LEVER = {
    "per-year-salary": Periodo.ANO,
    "per-month-salary": Periodo.MES,
    "per-hour-wage": Periodo.HORA,
}
PERIODOS_ASHBY = {"1 YEAR": Periodo.ANO, "1 MONTH": Periodo.MES, "1 HOUR": Periodo.HORA}


@dataclass(frozen=True, slots=True)
class _Descarga:
    """El tablero de una empresa, cada oferta con su texto normalizado para filtrar."""

    entradas: tuple[tuple[Oferta, str], ...]
    completa: bool


class _FuenteAts(ABC):
    """Base común: caché por empresa, filtro por consulta y degradación por empresa."""

    nombre: ClassVar[str]
    proveedor: ClassVar[ProveedorAts]

    def __init__(
        self,
        http: ClienteHttpResiliente,
        empresas: Sequence[EmpresaObjetivo],
        ttl_segundos: float = TTL_SEGUNDOS,
        reloj: Callable[[], float] = time.monotonic,
    ) -> None:
        self._http = http
        self._empresas = tuple(e for e in empresas if e.ats is self.proveedor)
        self._cache: CacheTtl[_Descarga] = CacheTtl(
            ttl_segundos, reloj, ttl_error_segundos=SEGUNDOS_RECUERDO_DE_ERROR
        )

    @property
    def empresas(self) -> tuple[EmpresaObjetivo, ...]:
        """Las empresas de este proveedor que esta fuente sigue."""
        return self._empresas

    def buscar(self, consulta: str) -> ResultadoBusqueda:
        """Ofertas de todas las empresas que mencionan la consulta (palabra completa).

        Completo solo si TODAS las empresas respondieron y ninguna oferta se omitió.
        """
        ofertas: list[Oferta] = []
        completa = True
        caidas = 0
        for empresa in self._empresas:
            try:
                descarga = self._cache.obtener(empresa.slug, partial(self._descargar, empresa))
            except FuenteNoDisponibleError as error:
                caidas += 1
                completa = False
                logger.warning(
                    "Empresa objetivo sin respuesta, se sigue con las demás",
                    extra={
                        "fuente": self.nombre,
                        "empresa": empresa.nombre,
                        "motivo": error.motivo,
                    },
                )
                continue
            completa = completa and descarga.completa
            ofertas.extend(o for o, texto in descarga.entradas if calza_consulta(texto, consulta))
        if self._empresas and caidas == len(self._empresas):
            raise FuenteNoDisponibleError(self.nombre, "ninguna empresa objetivo respondió")
        return ResultadoBusqueda(ofertas, completa)

    def _descargar(self, empresa: EmpresaObjetivo) -> _Descarga:
        cuerpo = self._http.get_json(self._url(empresa), params=self._parametros())
        items = self._extraer(cuerpo)
        entradas, omitidas = mapear_seguro(
            items, lambda item: self._mapear(item, empresa), self.nombre
        )
        return _Descarga(tuple(entradas), completa=not omitidas)

    def _url(self, empresa: EmpresaObjetivo) -> str:
        return self._plantilla_url().format(slug=quote(empresa.slug, safe=""))

    @abstractmethod
    def _plantilla_url(self) -> str: ...

    @abstractmethod
    def _parametros(self) -> dict[str, str | int]: ...

    @abstractmethod
    def _extraer(self, cuerpo: Any) -> list[Any]:
        """La lista de ofertas del cuerpo, o `FuenteNoDisponibleError` si cambió el contrato."""

    @abstractmethod
    def _mapear(self, item: Any, empresa: EmpresaObjetivo) -> tuple[Oferta, str]:
        """La oferta y su texto de búsqueda, o lanza si el elemento tiene forma inesperada."""


# ---------------------------------------------------------------------------------------------
# Greenhouse
# ---------------------------------------------------------------------------------------------


class FuenteGreenhouse(_FuenteAts):
    """Tableros de Greenhouse de las empresas objetivo."""

    nombre = "greenhouse"
    proveedor = ProveedorAts.GREENHOUSE

    def _plantilla_url(self) -> str:
        return URL_GREENHOUSE

    def _parametros(self) -> dict[str, str | int]:
        return {"content": "true"}

    def _extraer(self, cuerpo: Any) -> list[Any]:
        return _lista(cuerpo, "jobs", self.nombre)

    def _mapear(self, item: Any, empresa: EmpresaObjetivo) -> tuple[Oferta, str]:
        departamentos = [str(d["name"]) for d in item.get("departments") or () if d.get("name")]
        descripcion = texto_plano_escapado(item.get("content") or "")
        territorios = territorios_remotos([str(item["location"]["name"])])
        modalidad, paises = (
            modalidad_remota(territorios) if territorios else (Modalidad.DESCONOCIDA, ())
        )
        oferta = Oferta(
            fuente=self.nombre,
            id_externo=str(item["id"]),
            titulo=item["title"].strip(),
            empresa=empresa.nombre,
            url=item["absolute_url"],
            descripcion=descripcion,
            modalidad=modalidad,
            paises=paises,
            publicada_en=_fecha_iso(item.get("first_published") or item.get("updated_at")),
        )
        return oferta, texto_de_busqueda(oferta.titulo, " ".join(departamentos), descripcion)


# ---------------------------------------------------------------------------------------------
# Lever
# ---------------------------------------------------------------------------------------------


class FuenteLever(_FuenteAts):
    """Tableros de Lever de las empresas objetivo."""

    nombre = "lever"
    proveedor = ProveedorAts.LEVER

    def _plantilla_url(self) -> str:
        return URL_LEVER

    def _parametros(self) -> dict[str, str | int]:
        return {"mode": "json"}

    def _extraer(self, cuerpo: Any) -> list[Any]:
        if not isinstance(cuerpo, list):
            raise FuenteNoDisponibleError(
                self.nombre, "respuesta que no es una lista: ¿cambió el contrato?"
            )
        return cuerpo

    def _mapear(self, item: Any, empresa: EmpresaObjetivo) -> tuple[Oferta, str]:
        categorias = item.get("categories") or {}
        pais = pais_de_codigo(item.get("country"))
        ubicaciones = [str(u) for u in categorias.get("allLocations") or ()]
        if categorias.get("location"):
            ubicaciones.append(str(categorias["location"]))
        modalidad, paises = _modalidad_con_lugar(
            str(item.get("workplaceType") or "").lower(), ubicaciones, pais
        )
        minimo, maximo = _sueldo_lever(item.get("salaryRange"))
        descripcion = _descripcion_lever(item)
        oferta = Oferta(
            fuente=self.nombre,
            id_externo=str(item["id"]),
            titulo=item["text"].strip(),
            empresa=empresa.nombre,
            url=item["hostedUrl"],
            descripcion=descripcion,
            modalidad=modalidad,
            paises=paises,
            sueldo_min_usd=minimo,
            sueldo_max_usd=maximo,
            publicada_en=_fecha_epoch_ms(item.get("createdAt")),
        )
        equipo = f"{categorias.get('department') or ''} {categorias.get('team') or ''}"
        return oferta, texto_de_busqueda(oferta.titulo, equipo, descripcion)


def _descripcion_lever(item: dict[str, Any]) -> str:
    """Párrafo inicial, secciones (requisitos, responsabilidades) y cierre, todo en texto plano."""
    partes = [str(item.get("descriptionPlain") or "")]
    for lista in item.get("lists") or ():
        partes.append(str(lista.get("text") or ""))
        partes.append(texto_plano(str(lista.get("content") or "")))
    partes.append(str(item.get("additionalPlain") or ""))
    return " ".join(p.strip() for p in partes if p.strip())


def _sueldo_lever(rango: Any) -> tuple[int | None, int | None]:
    if not isinstance(rango, dict) or rango.get("currency") != "USD":
        return None, None
    periodo = PERIODOS_LEVER.get(str(rango.get("interval") or ""))
    if periodo is None:
        return None, None
    return rango_mensual_usd(_cifra(rango.get("min")), _cifra(rango.get("max")), periodo)


# ---------------------------------------------------------------------------------------------
# Ashby
# ---------------------------------------------------------------------------------------------


class FuenteAshby(_FuenteAts):
    """Tableros de Ashby de las empresas objetivo."""

    nombre = "ashby"
    proveedor = ProveedorAts.ASHBY

    def _plantilla_url(self) -> str:
        return URL_ASHBY

    def _parametros(self) -> dict[str, str | int]:
        return {"includeCompensation": "true"}

    def _extraer(self, cuerpo: Any) -> list[Any]:
        # Una oferta no listada (`isListed=false`) está oculta del tablero público: no se importa.
        return [j for j in _lista(cuerpo, "jobs", self.nombre) if _esta_listada(j)]

    def _mapear(self, item: Any, empresa: EmpresaObjetivo) -> tuple[Oferta, str]:
        pais = pais_de_nombre(
            ((item.get("address") or {}).get("postalAddress") or {}).get("addressCountry")
        )
        ubicaciones = [str(item["location"])] if item.get("location") else []
        ubicaciones.extend(
            str(s["location"]) for s in item.get("secondaryLocations") or () if s.get("location")
        )
        tipo = str(item.get("workplaceType") or "").lower()
        if not tipo and item.get("isRemote") is not None:
            tipo = "remote" if item["isRemote"] else "onsite"
        modalidad, paises = _modalidad_con_lugar(tipo, ubicaciones, pais)
        minimo, maximo = _sueldo_ashby(item.get("compensation"))
        descripcion = str(item.get("descriptionPlain") or "").strip()
        oferta = Oferta(
            fuente=self.nombre,
            id_externo=str(item["id"]),
            titulo=item["title"].strip(),
            empresa=empresa.nombre,
            url=item["jobUrl"],
            descripcion=descripcion,
            modalidad=modalidad,
            paises=paises,
            sueldo_min_usd=minimo,
            sueldo_max_usd=maximo,
            publicada_en=_fecha_iso(item.get("publishedAt")),
        )
        equipo = f"{item.get('department') or ''} {item.get('team') or ''}"
        return oferta, texto_de_busqueda(oferta.titulo, equipo, descripcion)


def _esta_listada(item: Any) -> bool:
    return not (isinstance(item, dict) and item.get("isListed") is False)


def _sueldo_ashby(compensacion: Any) -> tuple[int | None, int | None]:
    """El primer componente `Salary` en USD con periodo anual, mensual o por hora."""
    if not isinstance(compensacion, dict):
        return None, None
    for componente in compensacion.get("summaryComponents") or ():
        if (
            componente.get("compensationType") != "Salary"
            or componente.get("currencyCode") != "USD"
        ):
            continue
        periodo = PERIODOS_ASHBY.get(str(componente.get("interval") or ""))
        if periodo is not None:
            return rango_mensual_usd(
                _cifra(componente.get("minValue")), _cifra(componente.get("maxValue")), periodo
            )
    return None, None


# ---------------------------------------------------------------------------------------------
# Compartido
# ---------------------------------------------------------------------------------------------


def _lista(cuerpo: Any, clave: str, fuente: str) -> list[Any]:
    if not isinstance(cuerpo, dict) or not isinstance(cuerpo.get(clave), list):
        raise FuenteNoDisponibleError(
            fuente, f"respuesta sin la lista {clave!r}: ¿cambió el contrato?"
        )
    items: list[Any] = cuerpo[clave]
    return items


def _modalidad_con_lugar(
    tipo: str, ubicaciones: list[str], pais: str | None
) -> tuple[Modalidad, tuple[str, ...]]:
    """Modalidad y países de un puesto de ATS con tipo explícito.

    `remote` → países de las partes «remote» de las ubicaciones o, si no hay, el país del
    puesto (un remoto publicado desde EE. UU. suele ser remoto dentro de EE. UU.); sin ningún
    dato, remoto sin restricción. `hybrid`/`onsite` → híbrido/presencial en el país del puesto.
    Un tipo desconocido es `DESCONOCIDA`.
    """
    if tipo == "remote":
        territorios = territorios_remotos(ubicaciones) or ([pais] if pais else [])
        return modalidad_remota(territorios)
    lugar = (pais,) if pais else ()
    if tipo == "hybrid":
        return Modalidad.HIBRIDO, lugar
    if tipo == "onsite":
        return Modalidad.PRESENCIAL, lugar
    return Modalidad.DESCONOCIDA, ()


def _cifra(valor: Any) -> float | None:
    return float(valor) if isinstance(valor, int | float) and not isinstance(valor, bool) else None


def _fecha_iso(texto: Any) -> datetime | None:
    if not isinstance(texto, str):
        return None
    try:
        fecha = datetime.fromisoformat(texto)
    except ValueError:
        return None
    return fecha.astimezone(UTC) if fecha.tzinfo else fecha.replace(tzinfo=UTC)


def _fecha_epoch_ms(epoch: Any) -> datetime | None:
    if isinstance(epoch, int | float) and not isinstance(epoch, bool):
        return datetime.fromtimestamp(epoch / 1000, tz=UTC)
    return None
