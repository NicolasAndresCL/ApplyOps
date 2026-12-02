"""Endpoints de la bandeja «Licitaciones»: oportunidades externas puntuadas (0.10.0).

Valida la entrada, llama al caso de uso y traduce a esquemas de salida; cero lógica de negocio.
OJO con el prefijo: `/oportunidades` ya es del embudo comercial (no se toca), por eso las de
fuentes públicas viven en `/oportunidades-externas`. La recolección manual cuelga de
`/recolecciones/oportunidades` (ver `recolecciones.py`).

`/fuentes` se declara antes de `/{clave}` para que no la capture como una clave.
«Llevar al embudo» es el clic humano del ADR 0003: crea prospecto y oportunidad en «identificado»
y no contacta a nadie.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-02
"""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query

from applyops.adapters.inbound.api.contenedor import Contenedor, obtener_contenedor
from applyops.adapters.inbound.api.esquemas import (
    FuenteOportunidadesSalida,
    LlevadaAlEmbudoSalida,
    OportunidadExternaDetalleSalida,
    OportunidadExternaResumenSalida,
    RespuestaError,
)
from applyops.domain.servicios.puertos import FiltroOportunidades

router = APIRouter(prefix="/oportunidades-externas", tags=["oportunidades externas"])

ContenedorDep = Annotated[Contenedor, Depends(obtener_contenedor)]


@router.get("")
def listar_oportunidades_externas(
    contenedor: ContenedorDep,
    min_puntaje: Annotated[int, Query(ge=0, le=100)] = 0,
    fuente: Annotated[
        Literal["mercadopublico", "getonboard_freelance"] | None,
        Query(description="Solo las de esa fuente; sin valor, todas."),
    ] = None,
    incluir_descartadas: bool = False,
    incluir_vencidas: bool = False,
    limite: Annotated[int, Query(ge=1, le=500)] = 50,
) -> list[OportunidadExternaResumenSalida]:
    """Bandeja: mayor puntaje primero; a igual puntaje, las que cierran antes."""
    filtro = FiltroOportunidades(
        min_puntaje=min_puntaje,
        fuente=fuente,
        incluir_descartadas=incluir_descartadas,
        incluir_vencidas=incluir_vencidas,
        limite=limite,
    )
    return [
        OportunidadExternaResumenSalida.desde(x)
        for x in contenedor.consultar_oportunidades.listar(filtro)
    ]


@router.get("/fuentes")
def listar_fuentes(contenedor: ContenedorDep) -> list[FuenteOportunidadesSalida]:
    """Cada fuente, si está configurada y lo que pasó la última vez que corrió en este proceso."""
    return [
        FuenteOportunidadesSalida.desde(e)
        for e in contenedor.recolectar_oportunidades.estado_fuentes()
    ]


@router.get("/{clave}", responses={404: {"model": RespuestaError}})
def obtener_oportunidad_externa(
    clave: str, contenedor: ContenedorDep
) -> OportunidadExternaDetalleSalida:
    """Detalle con descripción y desglose del puntaje (qué sumó y qué no)."""
    return OportunidadExternaDetalleSalida.desde(contenedor.consultar_oportunidades.obtener(clave))


@router.post(
    "/{clave}/embudo",
    status_code=201,
    responses={404: {"model": RespuestaError}, 409: {"model": RespuestaError}},
)
def llevar_al_embudo(clave: str, contenedor: ContenedorDep) -> LlevadaAlEmbudoSalida:
    """Crea el prospecto y la oportunidad en «identificado». 409 si ya se llevó.

    Es un clic humano: no envía mensajes ni propuestas a nadie (ADR 0003).
    """
    llevada = contenedor.llevar_al_embudo.ejecutar(clave)
    return LlevadaAlEmbudoSalida(
        prospecto_id=llevada.prospecto_id, oportunidad_id=llevada.oportunidad_id
    )
