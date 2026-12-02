"""Piezas de UI que comparten las vistas de ofertas, del embudo, postulaciones y contratos.

Viven aparte para que `vistas.py` (layout y bandeja), `vistas_embudo.py`,
`vistas_postulaciones.py`, `vistas_contratos.py` y `vista_panel.py` las usen sin
importarse entre sí. `fecha_local` pasa un instante ISO de la API (UTC) a la fecha
`AAAA-MM-DD` de la zona de la persona y `fecha_hora_local` le suma la hora (`HH:MM`), para
distinguir las versiones de un mismo día del CV y la carta.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-01
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import datetime
from zoneinfo import ZoneInfo

from nicegui import ui

ZONA_UI = ZoneInfo("America/Santiago")

# Resalta el ítem del menú (o ninguno con None) y fija el título del header.
Marcar = Callable[[str | None, str], None]


def fecha_local(instante: str) -> str:
    """Instante ISO (UTC) de la API → `AAAA-MM-DD` en America/Santiago.

    Cortar el ISO UTC movería a otro día lo que ocurre de noche en Chile.
    """
    return datetime.fromisoformat(instante).astimezone(ZONA_UI).strftime("%Y-%m-%d")


def fecha_hora_local(instante: str) -> str:
    """Instante ISO (UTC) de la API → `AAAA-MM-DD HH:MM` en America/Santiago."""
    return datetime.fromisoformat(instante).astimezone(ZONA_UI).strftime("%Y-%m-%d %H:%M")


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
