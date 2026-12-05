"""Caso de uso del resumen diario que consume n8n (0.12.0, ADR 0009).

Junta lo que ya exponen los otros casos de uso —ofertas agrupadas y sin vencer, la bandeja de
oportunidades y las postulaciones con seguimiento pendiente— y se lo pasa al dominio
(`armar_resumen_diario`), que decide la ventana, el umbral y el orden. Reusa `ConsultarOfertas`
para que el resumen herede la deduplicación (una vacante en tres fuentes sale una vez) y el
ocultamiento de lo vencido. La ventana (`vistas_desde`) se aplica en los repositorios, ANTES del
límite de lectura: ordenadas por puntaje, las antiguas llenaban el cupo y dejaban fuera las nuevas
(revisión Sourcery, PR #16).

Refactor: Nicolás Cano Leal / Fecha: 2026-12-05
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from applyops.application.consultar import ConsultarOfertas
from applyops.application.postulaciones import SeguirPostulaciones
from applyops.application.servicios.oportunidades_externas import ConsultarOportunidades
from applyops.domain.avisos import (
    HORAS_POR_DEFECTO,
    MIN_PUNTAJE_POR_DEFECTO,
    TOPE_POR_DEFECTO,
    ResumenDiario,
    armar_resumen_diario,
)
from applyops.domain.puertos import FiltroOfertas
from applyops.domain.servicios.puertos import FiltroOportunidades

ZONA_DEFECTO = "America/Santiago"
# Cuántas se leen como máximo antes de filtrar por la ventana: un día normal trae decenas.
LIMITE_LECTURA = 500


class ResumirDia:
    """Arma el resumen diario con el reloj del servidor."""

    def __init__(
        self,
        consultar_ofertas: ConsultarOfertas,
        consultar_oportunidades: ConsultarOportunidades,
        postulaciones: SeguirPostulaciones,
        reloj: Callable[[], datetime],
        zona: ZoneInfo | None = None,
    ) -> None:
        self._ofertas = consultar_ofertas
        self._oportunidades = consultar_oportunidades
        self._postulaciones = postulaciones
        self._reloj = reloj
        self._zona = zona if zona is not None else ZoneInfo(ZONA_DEFECTO)

    def ejecutar(
        self,
        horas: int = HORAS_POR_DEFECTO,
        min_puntaje: int = MIN_PUNTAJE_POR_DEFECTO,
        tope: int = TOPE_POR_DEFECTO,
    ) -> ResumenDiario:
        ahora = self._reloj()
        desde = ahora - timedelta(hours=horas)
        ofertas = self._ofertas.listar(
            FiltroOfertas(min_puntaje=min_puntaje, limite=LIMITE_LECTURA, vistas_desde=desde)
        )
        oportunidades = self._oportunidades.listar(
            FiltroOportunidades(min_puntaje=min_puntaje, limite=LIMITE_LECTURA, vistas_desde=desde)
        )
        seguimientos = self._postulaciones.listar(solo_seguimiento=True)
        return armar_resumen_diario(
            ofertas=[o.representante for o in ofertas],
            oportunidades=[o.puntuada for o in oportunidades],
            seguimientos=[s.postulacion for s in seguimientos],
            ahora=ahora,
            zona=self._zona,
            horas=horas,
            min_puntaje=min_puntaje,
            tope=tope,
        )
