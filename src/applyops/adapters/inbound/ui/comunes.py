"""Piezas de UI que comparten las vistas de ofertas, del embudo, postulaciones y contratos.

Viven aparte para que `vistas.py` (layout y bandeja), `vistas_embudo.py`,
`vistas_postulaciones.py`, `vistas_contratos.py` y `vista_panel.py` las usen sin
importarse entre sí. `fecha_local` pasa un instante ISO de la API (UTC) a la fecha
`AAAA-MM-DD` de la zona de la persona y `fecha_hora_local` le suma la hora (`HH:MM`), para
distinguir las versiones de un mismo día del CV y la carta. Desde la 0.10.0 incluye `tramo()` (el
color del puntaje) y `tarjeta_desglose()` (las barras de «Por qué este puntaje»), que comparten el
detalle de una oferta y el de una licitación. Desde la 0.11.0 trae los nombres legibles de las
fuentes de ofertas (`nombre_fuente`, en UN solo lugar), cuáles exigen atribución visible
(`FUENTES_CON_ATRIBUCION`: Remotive y Himalayas, por las condiciones de sus APIs) y el texto de la
pastilla «También en» (`texto_tambien_en`).

Refactor: Nicolás Cano Leal / Fecha: 2026-12-02
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from nicegui import ui

ZONA_UI = ZoneInfo("America/Santiago")

# Tramos de color del puntaje (bandeja de ofertas y de licitaciones).
UMBRAL_ALTO = 75
UMBRAL_MEDIO = 50

# Nombre legible de cada fuente de ofertas; una fuente que no esté acá se muestra con su clave.
NOMBRES_FUENTE = {
    "getonboard": "Get on Board",
    "remotive": "Remotive",
    "himalayas": "Himalayas",
    "greenhouse": "Greenhouse",
    "lever": "Lever",
    "ashby": "Ashby",
    "manual": "Carga manual",
}
# Fuentes cuyas condiciones de uso exigen enlazar a su página y nombrarlas como fuente: en el
# detalle se muestra «Vía <fuente>» con el enlace (la `url` de esas ofertas ya es la de la fuente).
FUENTES_CON_ATRIBUCION = frozenset({"remotive", "himalayas"})

# Resalta el ítem del menú (o ninguno con None) y fija el título del header.
Marcar = Callable[[str | None, str], None]


def nombre_fuente(clave: str) -> str:
    """Nombre legible de una fuente de ofertas (`remotive` → «Remotive»)."""
    return NOMBRES_FUENTE.get(clave, clave)


def texto_tambien_en(publicaciones: list[dict[str, Any]]) -> str:
    """«También en: Remotive, Himalayas» (sin repetir fuentes), o vacío si no hay otras."""
    nombres = list(dict.fromkeys(nombre_fuente(p["fuente"]) for p in publicaciones))
    return f"También en: {', '.join(nombres)}" if nombres else ""


def tramo(puntaje: int) -> str:
    """Clase CSS del puntaje: alto, medio o bajo."""
    if puntaje >= UMBRAL_ALTO:
        return "alto"
    return "medio" if puntaje >= UMBRAL_MEDIO else "bajo"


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


def tarjeta_desglose(componentes: list[dict[str, Any]]) -> None:
    """Tarjeta «Por qué este puntaje»: una barra y su explicación por componente."""
    with ui.card().classes("ao-card w-full q-pa-lg").mark("desglose"):
        ui.label("Por qué este puntaje").classes("ao-titulo text-h6")
        for c in componentes:
            with ui.row().classes("w-full items-center no-wrap gap-3"):
                ui.label(c["nombre"].capitalize()).style("width:90px").classes("text-weight-medium")
                ui.linear_progress(
                    value=c["puntos"] / c["maximo"] if c["maximo"] else 0, show_value=False
                ).props("rounded size=10px").classes("col")
                ui.label(f"{c['puntos']:g}/{c['maximo']:g}").style("width:64px").classes("ao-dim")
            ui.label(c["detalle"]).classes("ao-mute text-caption").style("margin-left:102px")


def tarjeta_error(mensaje: str, reintentar: Callable[[], Awaitable[None]]) -> None:
    with ui.card().classes("ao-card w-full q-pa-lg"):
        ui.label("No se pudo hablar con la API").classes("text-h6")
        ui.label(mensaje).classes("ao-dim")
        ui.button("Reintentar", icon="refresh", on_click=reintentar).classes("ao-btn")
