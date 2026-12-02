"""Endpoint de estado de las fuentes de ofertas (0.11.0).

`GET /fuentes` responde, para cada fuente de ofertas, si está habilitada, qué dejó su último ciclo
en ESTE proceso (encontradas, nuevas, error) y el estado de su circuit breaker. Todo vive en
memoria, igual que `/oportunidades-externas/fuentes`: tras reiniciar, la última recolección
aparece vacía hasta el primer ciclo. Cero lógica de negocio: traduce el estado del caso de uso.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-02
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from applyops.adapters.inbound.api.contenedor import Contenedor, obtener_contenedor
from applyops.adapters.inbound.api.esquemas import FuenteOfertasSalida

router = APIRouter(prefix="/fuentes", tags=["fuentes"])


@router.get("")
def listar_fuentes(
    contenedor: Annotated[Contenedor, Depends(obtener_contenedor)],
) -> list[FuenteOfertasSalida]:
    """Cada fuente de ofertas: habilitada, última recolección y circuito (`cerrado`/`abierto`)."""
    return [FuenteOfertasSalida.desde(e) for e in contenedor.recolectar.estado_fuentes()]
