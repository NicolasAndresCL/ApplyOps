"""Piezas de UI que comparten las vistas de ofertas, del embudo y de postulaciones.

Viven aparte para que `vistas.py` (layout y bandeja), `vistas_embudo.py` y
`vistas_postulaciones.py` las usen sin importarse entre sí.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-01
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from nicegui import ui

# Resalta el ítem del menú (o ninguno con None) y fija el título del header.
Marcar = Callable[[str | None, str], None]


def pildora(texto: str, icono: str) -> ui.row:
    """Dato corto con icono, neutro: legible con cualquier acento (en Gear 5 es casi blanco).

    Devuelve la fila para que quien la necesite le ponga un `.mark(...)` en los tests.
    """
    with ui.row().classes("ao-pildora items-center no-wrap gap-1") as fila:
        ui.icon(icono, size="16px").classes("ao-accent")
        ui.label(texto)
    return fila


def tarjeta_error(mensaje: str, reintentar: Callable[[], Awaitable[None]]) -> None:
    with ui.card().classes("ao-card w-full q-pa-lg"):
        ui.label("No se pudo hablar con la API").classes("text-h6")
        ui.label(mensaje).classes("ao-dim")
        ui.button("Reintentar", icon="refresh", on_click=reintentar).classes("ao-btn")
