"""Recorridos del panel de Servicios en la UI, con la API real sobre fakes.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-01
"""

from __future__ import annotations

from typing import Any

from nicegui import ui
from nicegui.testing import User

from applyops.adapters.inbound.ui.vista_panel import (
    fila_semana,
    grafico_mrr_svg,
    texto_contactos,
)


def _metricas(**cambios: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "contactos": 12,
        "meta_contactos_semana": 25,
        "reuniones": 3,
        "propuestas": 2,
        "ganadas": 1,
        "perdidas": 0,
        "facturado_desarrollo_usd": 3000,
        "altas": 1,
        "bajas": 0,
    }
    return {**base, **cambios}


def test_helpers() -> None:
    assert texto_contactos(_metricas()) == "12 / meta 25"
    assert fila_semana(_metricas()) == [
        ("Contactos", "12 / meta 25"),
        ("Reuniones", "3"),
        ("Propuestas", "2"),
        ("Ganadas", "1"),
        ("Perdidas", "0"),
        ("Facturado en desarrollo", "USD 3.000"),
        ("Altas de contrato", "1"),
        ("Bajas de contrato", "0"),
    ]
    svg = grafico_mrr_svg(
        [{"mes": "2026-10", "mrr_usd": 300}, {"mes": "2026-11", "mrr_usd": 800}], 1500
    )
    assert svg.startswith("<svg") and svg.endswith("</svg>")
    assert "2026-10" in svg and "2026-11" in svg
    assert svg.count("<circle") == 2
    assert "Meta USD 1.500" in svg
    # Colores del tema por variables CSS: el gráfico sigue al tema sin recargar.
    assert "var(--accent)" in svg and "var(--warning)" in svg


def test_grafico_mrr_escala_y_casos_borde() -> None:
    """Regresión: con ECharts el panel quedaba en blanco (módulo perezoso fuera del import map)."""
    assert grafico_mrr_svg([], 1500) == ""
    # La escala cubre la meta con holgura aunque el MRR sea 0: la meta queda dentro del gráfico.
    svg = grafico_mrr_svg([{"mes": "2026-01", "mrr_usd": 0}], 1500)
    assert ">2.000</text>" in svg
    # Un MRR sobre la meta agranda la escala.
    assert ">4.000</text>" in grafico_mrr_svg([{"mes": "2026-01", "mrr_usd": 3800}], 1500)
    # Los textos se escapan aunque vengan de la API.
    assert "&lt;b&gt;" in grafico_mrr_svg([{"mes": "<b>", "mrr_usd": 1}], 1500)


async def test_panel_sin_datos(usuario: User) -> None:
    await usuario.open("/panel")
    await usuario.should_see(marker="metricas-semana")
    await usuario.should_see("0 / meta 25")
    await usuario.should_see("USD 0 / meta USD 1.500")
    await usuario.should_see("Sin avisos: la mantención va dentro de lo previsto.")
    await usuario.should_see("Semana del 2026-11-23")
    await usuario.should_not_see("Meta de contactos cumplida.")


async def test_panel_con_las_cifras_de_la_semana(usuario_con_servicios: User) -> None:
    usuario = usuario_con_servicios
    await usuario.open("/panel")
    await usuario.should_see(marker="metricas-semana")
    await usuario.should_see("5 / meta 25")  # cuatro ganadas y una en propuesta, todas contactadas
    await usuario.should_see("USD 4.500")  # 1.500 + 2.000 + 1.000 + (sin monto = 0)
    await usuario.should_see("USD 800 / meta USD 1.500")
    await usuario.should_see("2 / meta 3")
    await usuario.should_see("Semana del 2026-11-23")


async def test_panel_avisos_de_horas_excedidas_y_bajo_minimo(usuario_con_servicios: User) -> None:
    usuario = usuario_con_servicios
    await usuario.open("/panel")
    await usuario.should_see(marker="avisos")
    await usuario.should_see("Acme: horas excedidas este mes")
    await usuario.should_see(marker="excedidas-c-beta")
    await usuario.should_see("Beta: tarifa efectiva bajo el mínimo")
    await usuario.should_see(marker="bajo-minimo-c-beta")
    await usuario.should_not_see(marker="bajo-minimo-c-acme")
    usuario.find(marker="excedidas-c-acme").click()
    await usuario.should_see(marker="resumen-horas")


async def test_panel_grafica_el_mrr_de_los_ultimos_12_meses(usuario_con_servicios: User) -> None:
    usuario = usuario_con_servicios
    await usuario.open("/panel")
    await usuario.should_see(marker="grafico-mrr")
    grafico = next(iter(usuario.find(ui.html).elements))
    assert isinstance(grafico, ui.html)
    svg = grafico.content
    # 12 meses, de dic-2025 a nov-2026, un punto por mes con su valor en el título.
    assert svg.count("<circle") == 12
    assert "2025-12" in svg and "2026-11" in svg
    # Beta (Pro) empezó el 1-oct y Acme el 24-nov: septiembre 0, octubre 500, noviembre 800.
    assert "2026-09: USD 0<" in svg
    assert "2026-10: USD 500<" in svg
    assert "2026-11: USD 800<" in svg


async def test_panel_sin_api(usuario_sin_api: User) -> None:
    await usuario_sin_api.open("/panel")
    await usuario_sin_api.should_see("No se pudo hablar con la API")
