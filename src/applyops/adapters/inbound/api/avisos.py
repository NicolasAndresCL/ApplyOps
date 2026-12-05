"""Endpoint del resumen diario: `GET /avisos/diario` (0.12.0, ADR 0009).

Lo consulta un flujo de n8n cada mañana (pull): si `hay_novedades`, reenvía `texto` por Telegram.
La API no envía nada por su cuenta. Los parámetros se validan aquí (422 con el contrato común) y el
dominio vuelve a comprobarlos. Cero lógica de negocio.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-04
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from applyops.adapters.inbound.api.contenedor import Contenedor, obtener_contenedor
from applyops.adapters.inbound.api.esquemas import ResumenDiarioSalida
from applyops.domain.avisos import (
    HORAS_POR_DEFECTO,
    MIN_PUNTAJE_POR_DEFECTO,
    PUNTAJE_MAXIMO,
    TOPE_POR_DEFECTO,
)

router = APIRouter(prefix="/avisos", tags=["avisos"])

# Una semana como ventana máxima; más que eso ya no es un aviso diario.
HORAS_MAXIMAS = 168
TOPE_MAXIMO = 20


@router.get("/diario")
def resumen_diario(
    contenedor: Annotated[Contenedor, Depends(obtener_contenedor)],
    horas: Annotated[int, Query(ge=1, le=HORAS_MAXIMAS)] = HORAS_POR_DEFECTO,
    min_puntaje: Annotated[int, Query(ge=0, le=PUNTAJE_MAXIMO)] = MIN_PUNTAJE_POR_DEFECTO,
    tope: Annotated[int, Query(ge=1, le=TOPE_MAXIMO)] = TOPE_POR_DEFECTO,
) -> ResumenDiarioSalida:
    """Ofertas y oportunidades nuevas en la ventana y seguimientos pendientes, con su texto."""
    resumen = contenedor.resumir_dia.ejecutar(horas=horas, min_puntaje=min_puntaje, tope=tope)
    return ResumenDiarioSalida.desde_dominio(resumen)
