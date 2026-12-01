"""La semana compartida (lunes a lunes en la zona de la persona), sin reloj ni I/O.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-01
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

import pytest

from applyops.domain.semanas import semana_que_contiene

SANTIAGO = ZoneInfo("America/Santiago")


def test_cualquier_dia_de_la_semana_da_el_mismo_lunes_a_lunes() -> None:
    esperado = (
        datetime(2026, 11, 23, tzinfo=SANTIAGO),
        datetime(2026, 11, 30, tzinfo=SANTIAGO),
    )
    for dia in range(23, 30):  # lunes 23 a domingo 29
        assert semana_que_contiene(date(2026, 11, dia), SANTIAGO) == esperado


def test_el_lunes_siguiente_abre_otra_semana() -> None:
    inicio, fin = semana_que_contiene(date(2026, 11, 30), SANTIAGO)
    assert inicio == datetime(2026, 11, 30, tzinfo=SANTIAGO)
    assert fin == datetime(2026, 12, 7, tzinfo=SANTIAGO)


def test_domingo_2330_en_chile_sigue_en_la_semana_anterior() -> None:
    """En UTC ya es lunes 02:30: tomar el día en UTC caería en la semana equivocada."""
    instante = datetime(2026, 11, 29, 23, 30, tzinfo=SANTIAGO)
    assert instante.astimezone(UTC).date() == date(2026, 11, 30)  # lunes en UTC
    inicio, fin = semana_que_contiene(instante.date(), SANTIAGO)
    assert inicio <= instante < fin
    assert inicio == datetime(2026, 11, 23, tzinfo=SANTIAGO)


def test_el_fin_es_exclusivo_y_los_extremos_llevan_zona() -> None:
    inicio, fin = semana_que_contiene(date(2026, 12, 2), SANTIAGO)
    assert inicio.tzinfo is not None
    assert fin.tzinfo is not None
    assert inicio <= inicio < fin
    assert not (inicio <= fin < fin)


@pytest.mark.parametrize("zona", ["UTC", "America/Santiago", "Asia/Tokyo"])
def test_dura_siete_dias_calendario_en_cualquier_zona(zona: str) -> None:
    inicio, fin = semana_que_contiene(date(2026, 3, 4), ZoneInfo(zona))
    assert (fin.date() - inicio.date()).days == 7
    assert inicio.weekday() == 0
