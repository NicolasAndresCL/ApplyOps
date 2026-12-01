"""Endpoints de los contratos de mantención, el MRR y las métricas del módulo Servicios.

Registran lo que la persona pactó y trabajó (firmó, pausó, cambió de plan, anotó horas);
ninguno factura, cobra ni contacta a nadie (ADR 0003 y 0005). Cero lógica de negocio: las
transiciones permitidas las decide el dominio y salen en `siguientes`, y las horas del mes
en curso salen en `resumen_horas_mes`. Las rutas fijas (`/contratos` sin id, `/metricas/...`)
se declaran antes de `/contratos/{id}` para que no las capture.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-01
"""

from __future__ import annotations

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from applyops.adapters.inbound.api.contenedor import Contenedor, obtener_contenedor
from applyops.adapters.inbound.api.esquemas import (
    CambioEstadoContratoEntrada,
    CambioPlanEntrada,
    ContratoEntrada,
    ContratoSalida,
    HorasEntrada,
    MetricasServiciosSalida,
    PuntoMrrSalida,
    RespuestaError,
)
from applyops.domain.servicios.contratos import EstadoContrato

router = APIRouter(tags=["contratos"])

ContenedorDep = Annotated[Contenedor, Depends(obtener_contenedor)]

MESES_MIN = 1
MESES_MAX = 36
MESES_DEFECTO = 12


@router.post(
    "/contratos",
    status_code=201,
    responses={
        404: {"model": RespuestaError},
        409: {"model": RespuestaError},
        422: {"model": RespuestaError},
    },
)
def abrir_contrato(entrada: ContratoEntrada, contenedor: ContenedorDep) -> ContratoSalida:
    """Firma la mantención de una oportunidad ganada. 409 si no está ganada o ya tiene una."""
    return ContratoSalida.desde(
        contenedor.contratos.abrir(entrada.oportunidad_id, entrada.plan, entrada.inicio)
    )


@router.get("/contratos")
def listar_contratos(
    contenedor: ContenedorDep, estado: EstadoContrato | None = None
) -> list[ContratoSalida]:
    """Los de actividad más reciente primero; `estado` deja solo los de ese estado."""
    return [ContratoSalida.desde(x) for x in contenedor.contratos.listar(estado)]


@router.get("/metricas/servicios")
def metricas_servicios(
    contenedor: ContenedorDep, semana: date | None = None
) -> MetricasServiciosSalida:
    """Métricas de la semana (lunes a lunes, hora de Chile) que contiene `semana`."""
    return MetricasServiciosSalida.desde(contenedor.contratos.metricas_semana(semana))


@router.get("/metricas/mrr")
def serie_mrr(
    contenedor: ContenedorDep,
    meses: Annotated[int, Query(ge=MESES_MIN, le=MESES_MAX)] = MESES_DEFECTO,
) -> list[PuntoMrrSalida]:
    """MRR al cierre de cada uno de los últimos `meses` meses (el último, medido hoy)."""
    return [PuntoMrrSalida.desde(p) for p in contenedor.contratos.serie_mrr(meses)]


@router.get("/contratos/{id}", responses={404: {"model": RespuestaError}})
def obtener_contrato(id: str, contenedor: ContenedorDep) -> ContratoSalida:
    return ContratoSalida.desde(contenedor.contratos.obtener(id))


@router.post(
    "/contratos/{id}/estado",
    responses={
        404: {"model": RespuestaError},
        409: {"model": RespuestaError},
        422: {"model": RespuestaError},
    },
)
def cambiar_estado_contrato(
    id: str, entrada: CambioEstadoContratoEntrada, contenedor: ContenedorDep
) -> ContratoSalida:
    """Pausa, reanuda (`activo` desde pausado) o termina (con `motivo`). 409 si no se permite."""
    return ContratoSalida.desde(
        contenedor.contratos.mover(
            id, entrada.destino, fecha=entrada.fecha, motivo=entrada.motivo, nota=entrada.nota
        )
    )


@router.post(
    "/contratos/{id}/plan",
    responses={
        404: {"model": RespuestaError},
        409: {"model": RespuestaError},
        422: {"model": RespuestaError},
    },
)
def cambiar_plan_contrato(
    id: str, entrada: CambioPlanEntrada, contenedor: ContenedorDep
) -> ContratoSalida:
    """Upgrade o downgrade desde `fecha`: el nuevo precio rige desde ese día."""
    return ContratoSalida.desde(
        contenedor.contratos.cambiar_plan(id, entrada.plan, fecha=entrada.fecha, nota=entrada.nota)
    )


@router.post(
    "/contratos/{id}/horas",
    responses={404: {"model": RespuestaError}, 422: {"model": RespuestaError}},
)
def registrar_horas_contrato(
    id: str, entrada: HorasEntrada, contenedor: ContenedorDep
) -> ContratoSalida:
    """Suma las horas trabajadas un día (por defecto, hoy)."""
    return ContratoSalida.desde(
        contenedor.contratos.registrar_horas(
            id, entrada.horas, fecha=entrada.fecha, nota=entrada.nota
        )
    )


@router.get("/oportunidades/{id}/contratos")
def contratos_de_oportunidad(id: str, contenedor: ContenedorDep) -> list[ContratoSalida]:
    """Los contratos de una oportunidad (lista vacía si no tiene): el detalle elige el botón."""
    return [ContratoSalida.desde(x) for x in contenedor.contratos.de_oportunidad(id)]
