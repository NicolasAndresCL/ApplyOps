"""Endpoints del embudo comercial del módulo Servicios (ADR 0003).

Registran lo que la persona hizo con un prospecto; ninguno contacta a nadie.
Cero lógica de negocio: las transiciones permitidas las decide el dominio y
salen en `siguientes`.

Refactor: Nicolás Cano Leal / Fecha: 2026-11-29
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Response

from applyops.adapters.inbound.api.contenedor import Contenedor, obtener_contenedor
from applyops.adapters.inbound.api.esquemas import (
    CambioEtapaEntrada,
    OportunidadEntrada,
    OportunidadSalida,
    ProspectoEntrada,
    ProspectoSalida,
    RespuestaError,
)
from applyops.domain.servicios.embudo import Etapa

router = APIRouter(tags=["embudo"])

ContenedorDep = Annotated[Contenedor, Depends(obtener_contenedor)]


@router.get("/prospectos")
def listar_prospectos(contenedor: ContenedorDep) -> list[ProspectoSalida]:
    """Prospectos, los más recientes primero."""
    return [ProspectoSalida.desde(p) for p in contenedor.embudo.listar_prospectos()]


@router.post("/prospectos", status_code=201, responses={422: {"model": RespuestaError}})
def registrar_prospecto(entrada: ProspectoEntrada, contenedor: ContenedorDep) -> ProspectoSalida:
    return ProspectoSalida.desde(contenedor.embudo.registrar_prospecto(entrada.a_datos()))


@router.delete("/prospectos/{id}", status_code=204, responses={404: {"model": RespuestaError}})
def borrar_prospecto(id: str, contenedor: ContenedorDep) -> Response:
    """Borrado real del prospecto y sus oportunidades (solicitud de supresión, Ley 21.719)."""
    contenedor.embudo.borrar_prospecto(id)
    return Response(status_code=204)


@router.get("/oportunidades")
def listar_oportunidades(
    contenedor: ContenedorDep, etapa: Etapa | None = None
) -> list[OportunidadSalida]:
    """Oportunidades con su prospecto, las movidas más recientemente primero."""
    return [OportunidadSalida.desde(x) for x in contenedor.embudo.listar(etapa)]


@router.post(
    "/oportunidades",
    status_code=201,
    responses={404: {"model": RespuestaError}, 422: {"model": RespuestaError}},
)
def abrir_oportunidad(entrada: OportunidadEntrada, contenedor: ContenedorDep) -> OportunidadSalida:
    """Abre una oportunidad en «identificado» para un prospecto existente."""
    return OportunidadSalida.desde(
        contenedor.embudo.abrir_oportunidad(
            entrada.prospecto_id, entrada.titulo, entrada.monto_estimado_usd
        )
    )


@router.get("/oportunidades/{id}", responses={404: {"model": RespuestaError}})
def obtener_oportunidad(id: str, contenedor: ContenedorDep) -> OportunidadSalida:
    return OportunidadSalida.desde(contenedor.embudo.obtener(id))


@router.patch(
    "/oportunidades/{id}/etapa",
    responses={404: {"model": RespuestaError}, 409: {"model": RespuestaError}},
)
def mover_oportunidad(
    id: str, entrada: CambioEtapaEntrada, contenedor: ContenedorDep
) -> OportunidadSalida:
    """Registra el paso a otra etapa. 409 si no está permitido o falta el motivo de pérdida."""
    return OportunidadSalida.desde(
        contenedor.embudo.mover(id, entrada.etapa, motivo=entrada.motivo, nota=entrada.nota)
    )
