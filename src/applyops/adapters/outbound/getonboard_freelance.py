"""Adaptador de Get on Board para encargos freelance (API pública v0, sin autenticación).

Get on Board no filtra por modalidad en el servidor (se probaron `modality`, `modality_id`,
`modalities` y `filter[modality]` en `/search/jobs` el 2026-12-02: todos se ignoran), así que se
recorren las categorías de tecnología con `GET /categories/{id}/jobs?expand=["company"]` y se
queda solo con `attributes.modality.data.id == 3`. Contrato verificado en vivo el 2026-12-02
(fixture real recortado: `tests/fixtures/getonboard_freelance.json`).

Reusa del adaptador de ofertas (`getonboard.py`) la validación de página, el nombre de la
empresa, el texto plano y la conversión de fechas: no duplica ni el cliente HTTP ni el parseo.

Mapeo a `OportunidadExterna`: comprador = la empresa; tipo «freelance»; monto = sueldo MÁXIMO en
USD si viene (la mayoría de los encargos no lo publica: queda None) y moneda USD; sin fecha de
cierre (la API no la trae); región None, porque son encargos remotos y el componente de región
vale la mitad en vez de castigarlos. User-Agent genérico `ApplyOps/<versión>`: nada personal sale.

Degradación: una categoría que falla se omite y el resultado queda `completa=False`; solo si
fallan todas se lanza `FuenteNoDisponibleError`. Cortar una categoría por el tope de páginas
también deja el resultado incompleto, y entonces no se vence nada.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-02
"""

from __future__ import annotations

import json
import logging
from typing import Any

from applyops.adapters.outbound.getonboard import (
    CAMPOS_TEXTO,
    POR_PAGINA,
    URL_BASE,
    _empresa,
    _entero_o_none,
    _fecha,
    _validar_pagina,
)
from applyops.adapters.outbound.http_resiliente import ClienteHttpResiliente
from applyops.adapters.outbound.texto import texto_plano
from applyops.domain.errores import FuenteNoDisponibleError, OportunidadExternaInvalidaError
from applyops.domain.servicios.oportunidades_externas import (
    FUENTE_GETONBOARD_FREELANCE,
    TIPO_FREELANCE,
    OportunidadExterna,
)
from applyops.domain.servicios.puertos import ResultadoBusquedaOportunidades

logger = logging.getLogger(__name__)

NOMBRE = FUENTE_GETONBOARD_FREELANCE
# Id de la modalidad «Freelance» en Get on Board. Verificado en vivo el 2026-12-02 con
# `GET /api/v0/modalities`: 1 Full time · 2 Part time · 3 Freelance · 4 Práctica/Internship.
# Si Get on Board renumera, el contract test contra el fixture real lo avisa.
MODALIDAD_FREELANCE_ID = 3
# Categorías donde puede haber encargos de software (`GET /api/v0/categories`, 2026-12-02).
CATEGORIAS = (
    "programming",
    "sysadmin-devops-qa",
    "data-science-analytics",
    "mobile-developer",
    "machine-learning-ai",
    "cybersecurity",
)
# 8 páginas de 50 = 400 por categoría; la mayor (programming) tenía 6 páginas el 2026-12-02.
MAX_PAGINAS_POR_CATEGORIA = 8
MONEDA_SUELDOS = "USD"
EXPANDIR = ["company"]
URL_PUBLICA = "https://www.getonbrd.com/jobs"


class FuenteGetOnBoardFreelance:
    """Implementa el puerto `FuenteOportunidades` con los encargos freelance de Get on Board."""

    nombre = NOMBRE
    configurada = True  # API pública: no necesita credenciales

    def __init__(
        self,
        http: ClienteHttpResiliente,
        url_base: str = URL_BASE,
        categorias: tuple[str, ...] = CATEGORIAS,
        max_paginas: int = MAX_PAGINAS_POR_CATEGORIA,
    ) -> None:
        self._http = http
        self._url_base = url_base.rstrip("/")
        self._categorias = categorias
        self._max_paginas = max_paginas

    def buscar(self) -> ResultadoBusquedaOportunidades:
        """Recorre las categorías y deja los encargos freelance, deduplicados por id."""
        por_clave: dict[str, OportunidadExterna] = {}
        motivos: list[str] = []
        caidas = 0
        for categoria in self._categorias:
            try:
                encontradas, motivo = self._categoria(categoria)
            except FuenteNoDisponibleError as error:
                caidas += 1
                motivos.append(f"{categoria}: {error.motivo}")
                continue
            for oportunidad in encontradas:
                por_clave.setdefault(oportunidad.clave, oportunidad)
            if motivo:
                motivos.append(f"{categoria}: {motivo}")
        if caidas and caidas == len(self._categorias):
            raise FuenteNoDisponibleError(
                NOMBRE, "ninguna categoría respondió: " + "; ".join(motivos)
            )
        return ResultadoBusquedaOportunidades(
            list(por_clave.values()), completa=not motivos, motivo="; ".join(motivos)
        )

    def _categoria(self, categoria: str) -> tuple[list[OportunidadExterna], str]:
        """Encargos de una categoría y, si quedó incompleta, el motivo ('' si está completa)."""
        encontradas: list[OportunidadExterna] = []
        motivo = ""
        pagina = 1
        while True:
            cuerpo = self._http.get_json(
                f"{self._url_base}/categories/{categoria}/jobs",
                params={
                    "per_page": POR_PAGINA,
                    "page": pagina,
                    "expand": json.dumps(EXPANDIR),
                },
            )
            datos, total_paginas = _validar_pagina(cuerpo)
            freelance = [d for d in datos if _es_freelance(d)]
            mapeadas = [o for o in map(_mapear_seguro, freelance) if o is not None]
            encontradas.extend(mapeadas)
            if len(mapeadas) < len(freelance):
                motivo = "algún encargo con forma inesperada se omitió"
            if total_paginas is None:
                return encontradas, motivo or "paginación ilegible"
            if pagina >= total_paginas:
                return encontradas, motivo
            if pagina >= self._max_paginas:
                return encontradas, motivo or f"cortada en {self._max_paginas} páginas (tope)"
            pagina += 1


def _es_freelance(item: Any) -> bool:
    """¿Su modalidad es la de id 3? Tolera formas raras: lo que no se puede leer no es freelance."""
    if not isinstance(item, dict):
        return False
    atributos = item.get("attributes")
    modalidad = atributos.get("modality") if isinstance(atributos, dict) else None
    dato = modalidad.get("data") if isinstance(modalidad, dict) else None
    return isinstance(dato, dict) and str(dato.get("id")) == str(MODALIDAD_FREELANCE_ID)


def _mapear_seguro(item: dict[str, Any]) -> OportunidadExterna | None:
    try:
        return mapear_oportunidad(item)
    except (
        AttributeError,
        KeyError,
        TypeError,
        ValueError,
        OportunidadExternaInvalidaError,
    ) as error:
        logger.warning(
            "Encargo con forma inesperada, se omite",
            extra={"fuente": NOMBRE, "id": item.get("id"), "error": repr(error)},
        )
        return None


def mapear_oportunidad(item: dict[str, Any]) -> OportunidadExterna:
    """Traduce un elemento de `data` al modelo del dominio. Pura: testeable con el fixture."""
    atributos = item["attributes"]
    sueldo = _entero_o_none(atributos.get("max_salary"))
    return OportunidadExterna(
        fuente=NOMBRE,
        id_externo=str(item["id"]),
        titulo=atributos["title"].strip(),
        comprador=_empresa(atributos),
        url=item.get("links", {}).get("public_url") or f"{URL_PUBLICA}/{item['id']}",
        descripcion=texto_plano(" ".join(atributos.get(c) or "" for c in CAMPOS_TEXTO)),
        tipo=TIPO_FREELANCE,
        monto=float(sueldo) if sueldo else None,
        moneda=MONEDA_SUELDOS if sueldo else None,
        publicada_en=_fecha(atributos.get("published_at")),
    )
