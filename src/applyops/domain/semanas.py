"""Semanas de trabajo: de lunes 00:00 a lunes 00:00 en la zona horaria de la persona.

Es la única definición de «semana» del sistema: la usan el resumen semanal de las
postulaciones y las métricas del módulo Servicios. Va en la zona del usuario y no en
UTC porque un domingo 23:30 en Chile ya es lunes en UTC, y ese cierre de semana caería
en la semana equivocada. Es pura: recibe el día y la zona, no lee el reloj.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-01
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

DIAS_SEMANA = 7


def semana_que_contiene(dia: date, zona: ZoneInfo) -> tuple[datetime, datetime]:
    """(inicio, fin) de la semana que contiene `dia`: lunes 00:00 inclusive a lunes 00:00 exclusive.

    Ambos extremos llevan la zona, así que se comparan sin ambigüedad con instantes UTC.
    """
    lunes = dia - timedelta(days=dia.weekday())
    inicio = datetime.combine(lunes, time.min, tzinfo=zona)
    fin = datetime.combine(lunes + timedelta(days=DIAS_SEMANA), time.min, tzinfo=zona)
    return inicio, fin
