"""Endpoints del cotizador del módulo Servicios.

Simular no guarda nada; guardar deja la selección en la oportunidad y fija su
monto estimado. La propuesta sale en Markdown para revisarla y enviarla a mano
(ADR 0003). Cero lógica de negocio: todo lo calcula `cotizar()`.

Refactor: Nicolás Cano Leal / Fecha: 2026-11-29
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import PlainTextResponse

from applyops.adapters.inbound.api.contenedor import Contenedor, obtener_contenedor
from applyops.adapters.inbound.api.esquemas import (
    CatalogoSalida,
    CotizacionSalida,
    OportunidadSalida,
    RespuestaError,
    SeleccionEntrada,
)

router = APIRouter(tags=["cotizador"])

ContenedorDep = Annotated[Contenedor, Depends(obtener_contenedor)]


@router.get("/catalogo")
def ver_catalogo(contenedor: ContenedorDep) -> CatalogoSalida:
    """Paquetes, extras, planes de mantención, hitos de pago y tarifas."""
    return CatalogoSalida.desde(contenedor.cotizador.catalogo)


@router.post("/cotizaciones/simular", responses={422: {"model": RespuestaError}})
def simular(entrada: SeleccionEntrada, contenedor: ContenedorDep) -> CotizacionSalida:
    """Cotiza sin guardar. 422 si una clave no existe en el catálogo."""
    return CotizacionSalida.desde(contenedor.cotizador.simular(entrada.a_dominio()))


@router.put(
    "/oportunidades/{id}/cotizacion",
    responses={404: {"model": RespuestaError}, 422: {"model": RespuestaError}},
)
def guardar_cotizacion(
    id: str, entrada: SeleccionEntrada, contenedor: ContenedorDep
) -> OportunidadSalida:
    """Guarda la cotización en la oportunidad; su monto estimado pasa a ser el total."""
    oportunidad, _ = contenedor.cotizador.guardar(id, entrada.a_dominio())
    return OportunidadSalida.desde(oportunidad)


@router.get("/oportunidades/{id}/cotizacion", responses={404: {"model": RespuestaError}})
def ver_cotizacion(id: str, contenedor: ContenedorDep) -> CotizacionSalida:
    """La cotización guardada, recalculada con el catálogo vigente."""
    return CotizacionSalida.desde(contenedor.cotizador.de_oportunidad(id))


@router.get(
    "/oportunidades/{id}/propuesta",
    response_class=PlainTextResponse,
    responses={200: {"content": {"text/markdown": {}}}, 404: {"model": RespuestaError}},
)
def ver_propuesta(id: str, contenedor: ContenedorDep) -> PlainTextResponse:
    """Borrador de propuesta en Markdown, para revisar y enviar a mano."""
    return PlainTextResponse(
        contenedor.cotizador.propuesta(id), media_type="text/markdown; charset=utf-8"
    )
