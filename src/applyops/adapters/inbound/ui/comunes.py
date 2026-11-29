"""Piezas de UI que comparten las vistas de ofertas y del embudo comercial.

Viven aparte para que `vistas.py` (layout y bandeja) y `vistas_embudo.py` las usen
sin importarse entre sí.

Refactor: Nicolás Cano Leal / Fecha: 2026-11-29
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from nicegui import ui

# Resalta el ítem del menú (o ninguno con None) y fija el título del header.
Marcar = Callable[[str | None, str], None]


def pildora(texto: str, icono: str) -> None:
    """Dato corto con icono, neutro: legible con cualquier acento (en Gear 5 es casi blanco)."""
    with ui.row().classes("ao-pildora items-center no-wrap gap-1"):
        ui.icon(icono, size="16px").classes("ao-accent")
        ui.label(texto)


def tarjeta_error(mensaje: str, reintentar: Callable[[], Awaitable[None]]) -> None:
    with ui.card().classes("ao-card w-full q-pa-lg"):
        ui.label("No se pudo hablar con la API").classes("text-h6")
        ui.label(mensaje).classes("ao-dim")
        ui.button("Reintentar", icon="refresh", on_click=reintentar).classes("ao-btn")
