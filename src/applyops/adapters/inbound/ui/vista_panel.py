"""Vista NiceGUI del panel del módulo Servicios: métricas de la semana, MRR y avisos.

Todo sale de la API (`GET /metricas/servicios` y `GET /metricas/mrr`): la vista solo
pinta. Muestra el esfuerzo comercial de la semana contra la meta de contactos (ADR 0003),
lo vendido y facturado en desarrollo, las altas y bajas de contratos, el MRR contra su
meta, un gráfico de línea del MRR de los últimos 12 meses (SVG) y los avisos que
piden atención: capacidad, horas excedidas y tarifa efectiva bajo el mínimo. La semana va de
lunes a lunes en la hora de Chile (la calcula la API). Nada de esto contacta a nadie.

El gráfico es un SVG armado en el servidor (`grafico_mrr_svg`, función pura) y no
ECharts: NiceGUI importa `ui.echart` de forma perezosa y su módulo ESM no llegaba al import
map cuando el gráfico se creaba tras un `await` en una sub-página (el panel quedaba en
blanco). Sus colores son variables CSS del tema.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-01
"""

from __future__ import annotations

from html import escape
from typing import Any

from nicegui import ui

from applyops.adapters.inbound.ui.cliente import ApiNoDisponibleError, ClienteApi
from applyops.adapters.inbound.ui.comunes import Marcar, fecha_local, pildora, tarjeta_error
from applyops.adapters.inbound.ui.vistas_contratos import tarjeta_mrr
from applyops.adapters.inbound.ui.vistas_embudo import texto_monto

MESES_GRAFICO = 12


def texto_contactos(metricas: dict[str, Any]) -> str:
    """«12 / meta 25», contactos de la semana contra la meta."""
    return f"{metricas['contactos']} / meta {metricas['meta_contactos_semana']}"


def fila_semana(metricas: dict[str, Any]) -> list[tuple[str, str]]:
    """Las cifras de la semana, ya legibles: (etiqueta, valor)."""
    return [
        ("Contactos", texto_contactos(metricas)),
        ("Reuniones", str(metricas["reuniones"])),
        ("Propuestas", str(metricas["propuestas"])),
        ("Ganadas", str(metricas["ganadas"])),
        ("Perdidas", str(metricas["perdidas"])),
        ("Facturado en desarrollo", texto_monto(metricas["facturado_desarrollo_usd"])),
        ("Altas de contrato", str(metricas["altas"])),
        ("Bajas de contrato", str(metricas["bajas"])),
    ]


# Geometría del gráfico (unidades del viewBox; el SVG escala al ancho de la tarjeta).
ANCHO_SVG = 900
ALTO_SVG = 260
MARGEN_IZQ = 64
MARGEN_DER = 24
MARGEN_SUP = 24
MARGEN_INF = 36
LINEAS_GRILLA = 4
# La escala llega al menos un 10 % sobre la meta, para que la línea punteada no toque el borde.
HOLGURA_META = 1.1
RADIO_PUNTO = 4


def _escala_usd(maximo: int) -> int:
    """Tope del eje redondeado hacia arriba a un múltiplo «limpio» (100, 250, 500, 1000…)."""
    for paso in (100, 250, 500, 1000, 2500, 5000):
        if maximo <= paso * LINEAS_GRILLA:
            return paso * LINEAS_GRILLA
    return -(-maximo // 5000) * 5000


def grafico_mrr_svg(serie: list[dict[str, Any]], meta_usd: int) -> str:
    """Serie de la API → SVG de línea del MRR por mes, con la meta punteada.

    Función pura (sin NiceGUI ni JavaScript): reemplaza a ECharts, que NiceGUI importa de
    forma perezosa y cuyo módulo no llegaba al import map de la página cuando el gráfico se
    creaba tras un `await`. Los colores son variables CSS del tema (`--accent`, `--warning`,
    `--text-dim`, `--border`), así que el gráfico cambia en vivo con el tema elegido.
    """
    if not serie:
        return ""
    ancho = ANCHO_SVG - MARGEN_IZQ - MARGEN_DER
    alto = ALTO_SVG - MARGEN_SUP - MARGEN_INF
    tope = _escala_usd(max(max(p["mrr_usd"] for p in serie), round(meta_usd * HOLGURA_META)))
    paso_x = ancho / max(len(serie) - 1, 1)

    def x(i: int) -> float:
        return MARGEN_IZQ + i * paso_x

    def y(usd: float) -> float:
        return MARGEN_SUP + alto - usd / tope * alto

    partes = [
        f'<svg viewBox="0 0 {ANCHO_SVG} {ALTO_SVG}" width="100%" role="img" '
        f'aria-label="MRR de los últimos {len(serie)} meses" style="font-size:12px">'
    ]
    for k in range(LINEAS_GRILLA + 1):
        valor = tope * k // LINEAS_GRILLA
        yy = y(valor)
        partes.append(
            f'<line x1="{MARGEN_IZQ}" x2="{ANCHO_SVG - MARGEN_DER}" y1="{yy:.1f}" y2="{yy:.1f}" '
            'style="stroke:var(--border);stroke-width:1"/>'
            f'<text x="{MARGEN_IZQ - 8}" y="{yy + 4:.1f}" text-anchor="end" '
            f'style="fill:var(--text-dim)">{valor:,}</text>'.replace(",", ".")
        )
    for i, punto in enumerate(serie):
        partes.append(
            f'<text x="{x(i):.1f}" y="{ALTO_SVG - 12}" text-anchor="middle" '
            f'style="fill:var(--text-dim)">{escape(str(punto["mes"]))}</text>'
        )
    ym = y(meta_usd)
    partes.append(
        f'<line x1="{MARGEN_IZQ}" x2="{ANCHO_SVG - MARGEN_DER}" y1="{ym:.1f}" y2="{ym:.1f}" '
        'style="stroke:var(--warning);stroke-width:1.5;stroke-dasharray:6 4"/>'
        f'<text x="{ANCHO_SVG - MARGEN_DER}" y="{ym - 6:.1f}" text-anchor="end" '
        f'style="fill:var(--warning)">Meta USD {meta_usd:,}</text>'.replace(",", ".")
    )
    coords = " ".join(f"{x(i):.1f},{y(p['mrr_usd']):.1f}" for i, p in enumerate(serie))
    partes.append(
        f'<polyline points="{coords}" '
        'style="fill:none;stroke:var(--accent);stroke-width:3;stroke-linejoin:round"/>'
    )
    for i, punto in enumerate(serie):
        partes.append(
            f'<circle cx="{x(i):.1f}" cy="{y(punto["mrr_usd"]):.1f}" r="{RADIO_PUNTO}" '
            'style="fill:var(--accent)">'
            f"<title>{escape(str(punto['mes']))}: USD {punto['mrr_usd']}</title></circle>"
        )
    partes.append("</svg>")
    return "".join(partes)


async def vista_panel(cliente: ClienteApi, marcar: Marcar) -> None:
    marcar("/panel", "Panel de Servicios")

    async def cargar() -> None:
        try:
            metricas = await cliente.metricas_servicios()
            serie = await cliente.serie_mrr(MESES_GRAFICO)
        except ApiNoDisponibleError as error:
            tablero.clear()
            with tablero:
                tarjeta_error(str(error), cargar)
            return
        tablero.clear()
        with tablero:
            _tarjeta_semana(metricas)
            tarjeta_mrr(metricas)
            with ui.card().classes("ao-card w-full q-pa-md").mark("grafico-mrr"):
                ui.label(f"MRR de los últimos {MESES_GRAFICO} meses").classes("ao-titulo text-h6")
                ui.html(grafico_mrr_svg(serie, metricas["meta_mrr_usd"])).classes("w-full")
            _avisos(metricas)

    tablero = ui.column().classes("w-full gap-4")
    await cargar()


def _tarjeta_semana(metricas: dict[str, Any]) -> None:
    with ui.card().classes("ao-card w-full q-pa-md").mark("metricas-semana"):
        ui.label("Esta semana").classes("ao-titulo text-h6")
        ui.label(
            f"Semana del {fecha_local(metricas['inicio'])} (lunes a lunes, hora de Chile)"
        ).classes("ao-mute text-caption")
        with ui.row().classes("w-full gap-6"):
            for etiqueta, valor in fila_semana(metricas):
                with ui.column().classes("gap-0"):
                    ui.label(valor).classes("text-h5 text-weight-bold")
                    ui.label(etiqueta).classes("ao-mute text-caption")
        if metricas["en_meta_contactos"]:
            ui.label("Meta de contactos cumplida.").classes("text-positive")


def _avisos(metricas: dict[str, Any]) -> None:
    excedidas = metricas["contratos_horas_excedidas"]
    bajo_minimo = metricas["contratos_bajo_minimo"]
    with ui.card().classes("ao-card w-full q-pa-md").mark("avisos"):
        ui.label("Avisos").classes("ao-titulo text-h6")
        if not (metricas["avisos_capacidad"] or excedidas or bajo_minimo):
            ui.label("Sin avisos: la mantención va dentro de lo previsto.").classes("ao-mute")
        for aviso in metricas["avisos_capacidad"]:
            pildora(aviso, "warning").classes("text-warning").mark("aviso-capacidad")
        for c in excedidas:
            pildora(f"{c['empresa']}: horas excedidas este mes", "schedule").classes(
                "text-warning cursor-pointer"
            ).on("click", lambda _, i=c["contrato_id"]: ui.navigate.to(f"/contrato/{i}")).mark(
                f"excedidas-{c['contrato_id']}"
            )
        for c in bajo_minimo:
            pildora(f"{c['empresa']}: tarifa efectiva bajo el mínimo", "trending_down").classes(
                "text-warning cursor-pointer"
            ).on("click", lambda _, i=c["contrato_id"]: ui.navigate.to(f"/contrato/{i}")).mark(
                f"bajo-minimo-{c['contrato_id']}"
            )
