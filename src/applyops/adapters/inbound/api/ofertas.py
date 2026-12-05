"""Endpoints de la bandeja de ofertas puntuadas.

Valida la entrada, llama al caso de uso y traduce a esquemas de salida. Cero
lógica de negocio: el orden y los filtros los resuelve el repositorio, el
puntaje viene calculado del scoring. Desde la 0.11.0 la bandeja muestra una sola vez la misma
vacante publicada en varias fuentes (`tambien_en` dice dónde más está) y el límite cuenta vacantes,
no publicaciones.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-02
"""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query

from applyops.adapters.inbound.api.contenedor import Contenedor, obtener_contenedor
from applyops.adapters.inbound.api.esquemas import (
    OfertaDetalleSalida,
    OfertaManualEntrada,
    OfertaResumenSalida,
    RespuestaError,
)
from applyops.domain.puertos import FiltroOfertas

router = APIRouter(prefix="/ofertas", tags=["ofertas"])

ContenedorDep = Annotated[Contenedor, Depends(obtener_contenedor)]


@router.get("")
def listar_ofertas(
    contenedor: ContenedorDep,
    min_puntaje: Annotated[int, Query(ge=0, le=100)] = 0,
    incluir_descartadas: bool = False,
    incluir_vencidas: bool = False,
    idioma: Annotated[
        Literal["es", "en", "pt", "no_indica"] | None,
        Query(
            description="Idioma que pide la oferta, publicado o inferido (`idioma_inferido`); "
            "`no_indica` = ni la fuente lo publica ni el texto permite inferirlo."
        ),
    ] = None,
    limite: Annotated[int, Query(ge=1, le=500)] = 50,
) -> list[OfertaResumenSalida]:
    """Bandeja priorizada: mayor puntaje primero; a igual puntaje, la más reciente.

    La misma vacante en varias fuentes sale una vez; `tambien_en` lista las otras publicaciones.

    Las vencidas (su fuente ya no las publica) no salen salvo `incluir_vencidas=true`.
    `idioma` deja solo las que piden ese idioma (publicado o inferido; con `no_indica`, las que
    no lo dicen ni permiten inferirlo).
    """
    filtro = FiltroOfertas(
        min_puntaje=min_puntaje,
        incluir_descartadas=incluir_descartadas,
        incluir_vencidas=incluir_vencidas,
        idioma=idioma,
        limite=limite,
    )
    return [OfertaResumenSalida.desde_agrupada(a) for a in contenedor.consultar.listar(filtro)]


@router.post("", status_code=201, responses={422: {"model": RespuestaError}})
def registrar_oferta(
    entrada: OfertaManualEntrada, contenedor: ContenedorDep
) -> OfertaDetalleSalida:
    """Carga a mano una oferta de un portal sin API y la devuelve ya puntuada.

    La misma URL (sin parámetros de rastreo) actualiza la oferta en vez de duplicarla.
    """
    guardada = contenedor.registrar.ejecutar(entrada.a_datos())
    return OfertaDetalleSalida.desde_agrupada(contenedor.consultar.obtener(guardada.oferta.clave))


@router.get("/{clave}", responses={404: {"model": RespuestaError}})
def obtener_oferta(clave: str, contenedor: ContenedorDep) -> OfertaDetalleSalida:
    """Detalle con descripción, desglose del puntaje (qué sumó y qué no) y `tambien_en`."""
    return OfertaDetalleSalida.desde_agrupada(contenedor.consultar.obtener(clave))
