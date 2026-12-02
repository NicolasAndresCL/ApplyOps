"""Endpoint para lanzar una recolección a mano.

Es síncrono (`def`, corre en el threadpool de FastAPI): con una fuente tarda
segundos, y devolver el resumen en la misma respuesta es más útil que un id
para consultar después. Si hay otra corriendo responde 409. Desde la 0.10.0 suma
`POST /recolecciones/oportunidades` para las licitaciones y encargos freelance, con su propio
candado: una recolección de ofertas en curso no bloquea la de oportunidades.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-02
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from applyops.adapters.inbound.api.contenedor import Contenedor, obtener_contenedor
from applyops.adapters.inbound.api.esquemas import (
    RespuestaError,
    ResumenRecoleccionOportunidadesSalida,
    ResumenRecoleccionSalida,
)

router = APIRouter(prefix="/recolecciones", tags=["recolección"])


@router.post("", responses={409: {"model": RespuestaError}})
def recolectar(
    contenedor: Annotated[Contenedor, Depends(obtener_contenedor)],
) -> ResumenRecoleccionSalida:
    """Recorre todas las fuentes con las consultas del perfil y guarda lo nuevo, ya puntuado."""
    return ResumenRecoleccionSalida.desde(contenedor.recolectar.ejecutar())


@router.post("/oportunidades", responses={409: {"model": RespuestaError}})
def recolectar_oportunidades(
    contenedor: Annotated[Contenedor, Depends(obtener_contenedor)],
) -> ResumenRecoleccionOportunidadesSalida:
    """Recorre las fuentes de licitaciones y encargos freelance y guarda lo encontrado, puntuado.

    Una fuente sin configurar (p. ej. Mercado Público sin ticket) sale `no_configurada` y no corre.
    """
    return ResumenRecoleccionOportunidadesSalida.desde(
        contenedor.recolectar_oportunidades.ejecutar()
    )
