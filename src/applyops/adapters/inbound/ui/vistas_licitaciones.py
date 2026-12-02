"""Vistas NiceGUI de «Licitaciones»: la bandeja de oportunidades externas y su detalle (0.10.0).

`/licitaciones` lista lo que recolectaron Mercado Público (licitaciones) y Get on Board (encargos
freelance), puntuado 0–100 con color por tramo como la bandeja de ofertas, y muestra arriba el
estado de cada fuente: una sin configurar (Mercado Público sin su ticket) sale como un aviso
amable con el nombre de la variable, no como un error. `/licitaciones/{clave}` trae el detalle con
el desglose del puntaje, «Abrir en el portal» y «Llevar al embudo» (o «Ver en el embudo» si ya se
llevó).

Ningún botón contacta a nadie: «Llevar al embudo» solo crea el prospecto y la oportunidad en
«identificado» (ADR 0003), y «Abrir en el portal» lleva a la ficha de la fuente. La UI no decide
nada de negocio: todo sale de la API por `ClienteApi`. Pie de atribución: los datos de Mercado
Público son de la Dirección ChileCompra.

Gotchas heredados de la bandeja de ofertas: los controles se crean ANTES que la lista (si no,
quedan bajo la tabla) y cada carga toma un número, así solo se pinta la respuesta del último pedido
(una respuesta lenta no pisa a una más nueva). El detalle se repinta limpiando su contenedor:
navegar a la misma ruta de `ui.sub_pages` no vuelve a dibujar la vista.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-02
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from nicegui import ui

from applyops.adapters.inbound.ui.cliente import ApiNoDisponibleError, ApiRechazoError, ClienteApi
from applyops.adapters.inbound.ui.comunes import (
    Marcar,
    fecha_local,
    pildora,
    tarjeta_desglose,
    tarjeta_error,
    tramo,
)

FUENTES = {
    "mercadopublico": "Mercado Público",
    "getonboard_freelance": "Get on Board (freelance)",
}
FILTRO_FUENTE = {"": "Todas", **FUENTES}
ESTADOS = {
    "ok": "Al día",
    "parcial": "Parcial",
    "error": "Con error",
    "no_configurada": "No configurada",
}
# Nombre de la variable de entorno del ticket: se muestra para que se sepa qué completar.
VARIABLE_TICKET = "MERCADOPUBLICO_TICKET"
ATRIBUCION = "Fuente: Dirección ChileCompra (api.mercadopublico.cl)"
COLUMNAS: list[dict[str, Any]] = [
    {"name": "puntaje", "label": "Puntaje", "field": "puntaje", "sortable": True, "align": "left"},
    {"name": "titulo", "label": "Oportunidad", "field": "titulo", "align": "left"},
    {"name": "comprador", "label": "Comprador", "field": "comprador", "align": "left"},
    {"name": "monto", "label": "Monto", "field": "monto", "align": "left"},
    {"name": "cierre", "label": "Cierre", "field": "cierre", "align": "left"},
    {"name": "fuente", "label": "Fuente", "field": "fuente", "align": "left"},
]


def texto_monto_externo(monto: float | None, moneda: str | None) -> str:
    """Monto con su moneda tal cual y separador de miles chileno; «—» si no se publica."""
    if monto is None:
        return "—"
    if float(monto).is_integer():
        cifra = f"{int(monto):,}".replace(",", ".")
    else:
        entero, _, decimales = f"{monto:,.2f}".partition(".")
        cifra = f"{entero.replace(',', '.')},{decimales}"
    return f"{moneda} {cifra}" if moneda else cifra


def texto_plazo(dias: int | None) -> str:
    """Días al cierre en palabras: «cierra en 3 días», «cierra hoy», «cerró hace 2 días»."""
    if dias is None:
        return "Sin fecha de cierre"
    if dias == 0:
        return "Cierra hoy"
    if dias == 1:
        return "Cierra mañana"
    if dias > 1:
        return f"Cierra en {dias} días"
    return "Cerró ayer" if dias == -1 else f"Cerró hace {-dias} días"


def fila_licitacion(o: dict[str, Any]) -> dict[str, Any]:
    """Oportunidad de la API → fila de la tabla (textos ya legibles)."""
    return {
        "clave": o["clave"],
        "puntaje": o["puntaje"],
        "tramo": tramo(o["puntaje"]),
        "titulo": o["titulo"],
        "comprador": o["comprador"],
        "monto": texto_monto_externo(o["monto"], o["moneda"]),
        "cierre": texto_plazo(o["dias_al_cierre"]),
        "fuente": FUENTES.get(o["fuente"], o["fuente"]),
        "descarte": o["descarte"],
        "en_embudo": o["oportunidad_embudo_id"] is not None,
        "vencida": o["vencida"],
    }


def _fuente_de_texto(fuente: dict[str, Any]) -> str:
    """Una línea por fuente: su nombre y cómo le fue la última vez."""
    nombre = FUENTES.get(fuente["nombre"], fuente["nombre"])
    if not fuente["configurada"]:
        return f"{nombre}: no configurada"
    ultima = fuente["ultima_recoleccion"]
    if ultima is None:
        return f"{nombre}: lista, aún sin recolectar en esta sesión"
    resumen = (
        f"{ESTADOS.get(ultima['estado'], ultima['estado'])}, {ultima['encontradas']} encontradas"
    )
    return f"{nombre}: {resumen}" + (f" ({ultima['detalle']})" if ultima["detalle"] else "")


async def vista_licitaciones(cliente: ClienteApi, marcar: Marcar) -> None:
    marcar("/licitaciones", "Licitaciones")
    filtros: dict[str, Any] = {"min_puntaje": 0, "incluir_descartadas": False, "fuente": ""}
    pedidos = 0  # cada carga toma un número; solo pinta la respuesta del último pedido

    async def cargar_fuentes() -> None:
        try:
            fuentes = await cliente.fuentes_oportunidades()
        except ApiNoDisponibleError, ApiRechazoError:
            return  # la lista de abajo ya muestra el fallo con su botón de reintento
        estado_fuentes.clear()
        with estado_fuentes:
            for fuente in fuentes:
                ui.label(_fuente_de_texto(fuente)).classes("ao-dim").mark(
                    f"fuente-{fuente['nombre']}"
                )
            if any(f["nombre"] == "mercadopublico" and not f["configurada"] for f in fuentes):
                with ui.card().classes("ao-card w-full q-pa-md").mark("aviso-mercadopublico"):
                    ui.label("Mercado Público aún no está configurado").classes(
                        "text-subtitle1 text-weight-medium"
                    )
                    ui.label(
                        f"Falta el ticket: define {VARIABLE_TICKET} en el archivo .env (el ticket "
                        "se solicita en api.mercadopublico.cl) y reinicia la API. "
                        "Mientras tanto se recolectan solo los encargos freelance de Get on Board."
                    ).classes("ao-dim")

    async def cargar() -> None:
        nonlocal pedidos
        pedidos += 1
        mio = pedidos
        try:
            oportunidades = await cliente.listar_oportunidades_externas(
                min_puntaje=filtros["min_puntaje"],
                fuente=filtros["fuente"] or None,
                incluir_descartadas=filtros["incluir_descartadas"],
            )
        except ApiNoDisponibleError as error:
            if mio == pedidos:
                lista.clear()
                with lista:
                    tarjeta_error(str(error), cargar)
            return
        if mio != pedidos:
            return  # cambiaron los filtros mientras esperaba: esta respuesta ya no corresponde
        lista.clear()
        with lista:
            if not oportunidades and (
                filtros["fuente"] or filtros["min_puntaje"] or filtros["incluir_descartadas"]
            ):
                with ui.card().classes("ao-card w-full q-pa-lg").mark("sin-coincidencias"):
                    ui.label("Ninguna oportunidad calza con los filtros").classes("text-h6")
                    ui.label(
                        "Cambia la fuente, baja el puntaje mínimo o ajusta «Ver descartadas»."
                    ).classes("ao-dim")
                return
            if not oportunidades:
                with ui.card().classes("ao-card w-full q-pa-lg").mark("licitaciones-vacia"):
                    ui.label("Aún no hay licitaciones ni encargos").classes("text-h6")
                    ui.label("Pulsa «Recolectar ahora» para buscarlos en las fuentes.").classes(
                        "ao-dim"
                    )
                return
            with ui.card().classes("ao-card w-full q-pa-sm"):
                ui.label(f"{len(oportunidades)} oportunidades, de mayor a menor puntaje").classes(
                    "ao-dim q-px-sm"
                )
                tabla = (
                    ui.table(
                        columns=COLUMNAS,
                        rows=[fila_licitacion(o) for o in oportunidades],
                        row_key="clave",
                        pagination=25,
                    )
                    .classes("w-full")
                    .mark("tabla-licitaciones")
                )
                tabla.add_slot(
                    "body-cell-puntaje",
                    '<q-td :props="props"><span :class="\'ao-puntaje \' + props.row.tramo">'
                    "{{ props.value }}</span></q-td>",
                )
                tabla.add_slot(
                    "body-cell-titulo",
                    '<q-td :props="props"><div class="text-weight-medium">{{ props.value }}</div>'
                    '<q-badge v-if="props.row.en_embudo" color="positive" '
                    'class="q-mr-xs">En el embudo</q-badge>'
                    '<q-badge v-if="props.row.vencida" color="warning" text-color="black">'
                    "Vencida</q-badge>"
                    '<div v-if="props.row.descarte" class="ao-mute text-caption">'
                    "Descartada: {{ props.row.descarte }}</div></q-td>",
                )
                tabla.on(
                    "rowClick", lambda e: ui.navigate.to(f"/licitaciones/{e.args[1]['clave']}")
                )

    async def recolectar() -> None:
        boton.disable()
        boton.props("loading")
        try:
            resumen = await cliente.recolectar_oportunidades()
        except ApiRechazoError as error:
            ui.notify(error.mensaje, type="warning")
        except ApiNoDisponibleError as error:
            ui.notify(str(error), type="negative")
        else:
            problemas = [
                r["fuente"] for r in resumen["resultados"] if r["estado"] in ("error", "parcial")
            ]
            aviso = f"{resumen['total_nuevas']} nuevas"
            if problemas:
                aviso += " · con problemas: " + ", ".join(FUENTES.get(f, f) for f in problemas)
            ui.notify(aviso, type="warning" if problemas else "positive")
            await cargar_fuentes()
            await cargar()
        finally:
            boton.enable()
            boton.props(remove="loading")

    async def cambiar(clave: str, valor: Any) -> None:
        filtros[clave] = valor
        await cargar()

    # Controles ANTES que la lista: si la lista se crea primero, los botones quedan bajo la tabla.
    estado_fuentes = ui.column().classes("w-full gap-2")
    with ui.row().classes("w-full items-center gap-3"):
        boton = (
            ui.button("Recolectar ahora", icon="travel_explore", on_click=recolectar)
            .classes("ao-btn ao-btn-primary")
            .mark("recolectar-licitaciones")
        )
        ui.space()
        ui.select(
            FILTRO_FUENTE,
            value="",
            label="Fuente",
            on_change=lambda e: cambiar("fuente", e.value or ""),
        ).props("outlined dense options-dense").style("width:230px").mark("filtro-fuente")
        ui.label("Puntaje mínimo").classes("ao-dim")
        ui.slider(
            min=0, max=100, step=5, value=0,
            on_change=lambda e: cambiar("min_puntaje", int(e.value)),
        ).props("label-always").style("width:180px").mark("min-puntaje-licitaciones")  # fmt: skip
        ui.switch(
            "Ver descartadas", on_change=lambda e: cambiar("incluir_descartadas", bool(e.value))
        ).mark("ver-descartadas-licitaciones")
    lista = ui.column().classes("w-full")
    ui.label(ATRIBUCION).classes("ao-mute text-caption").mark("atribucion")
    await cargar_fuentes()
    await cargar()


async def vista_licitacion(cliente: ClienteApi, marcar: Marcar, clave: str) -> None:
    marcar("/licitaciones", "Licitación")
    caja = ui.column().classes("w-full gap-4")

    async def pintar() -> None:
        caja.clear()
        with caja:
            await _detalle(cliente, marcar, clave, pintar)

    await pintar()


async def _detalle(
    cliente: ClienteApi, marcar: Marcar, clave: str, repintar: Callable[[], Awaitable[None]]
) -> None:
    try:
        o = await cliente.obtener_oportunidad_externa(clave)
    except ApiRechazoError as error:
        with ui.card().classes("ao-card w-full q-pa-lg"):
            ui.label(error.mensaje).classes("text-h6")
            ui.button(
                "Volver a licitaciones", on_click=lambda: ui.navigate.to("/licitaciones")
            ).classes("ao-btn")
        return
    except ApiNoDisponibleError as error:
        tarjeta_error(str(error), repintar)
        return
    marcar("/licitaciones", o["comprador"])

    async def llevar() -> None:
        try:
            await cliente.llevar_al_embudo(clave)
        except ApiRechazoError as error:
            ui.notify(error.mensaje, type="warning", multi_line=True)
        except ApiNoDisponibleError as error:
            ui.notify(str(error), type="negative")
            return
        else:
            ui.notify("Llevada al embudo en «identificado»", type="positive")
        await repintar()

    with ui.card().classes("ao-card w-full q-pa-lg"):
        with ui.row().classes("w-full items-start no-wrap gap-4"):
            with ui.column().classes("col gap-1"):
                ui.label(o["titulo"]).classes("ao-titulo text-h5")
                comprador = o["comprador"] + (f" · {o['unidad']}" if o.get("unidad") else "")
                ui.label(comprador).classes("ao-dim text-subtitle1")
                with ui.row().classes("gap-2"):
                    pildora(FUENTES.get(o["fuente"], o["fuente"]), "source")
                    if o["tipo"]:
                        pildora(o["tipo"], "label")
                    pildora(texto_monto_externo(o["monto"], o["moneda"]), "payments")
                    if o["region"]:
                        pildora(o["region"], "place")
                    pildora(texto_plazo(o["dias_al_cierre"]), "event")
                    if o["cierra_en"]:
                        pildora(f"Cierre {fecha_local(o['cierra_en'])}", "schedule")
            with ui.column().classes("items-center gap-0"):
                ui.label(str(o["puntaje"])).classes(f"ao-puntaje {tramo(o['puntaje'])} text-h4")
                ui.label("de 100").classes("ao-mute text-caption")
        if o["descarte"]:
            ui.label(f"Descartada: {o['descarte']}").classes("text-warning text-weight-medium")
        if o["vencida"]:
            ui.label(
                "Ya no aparece en su fuente: probablemente cerró. Verifícalo antes de ofertar."
            ).classes("text-warning text-weight-medium").mark("aviso-vencida")
        with ui.row().classes("items-center gap-3"):
            ui.button(
                "Abrir en el portal", icon="open_in_new",
                on_click=lambda: ui.navigate.to(o["url"], new_tab=True),
            ).classes("ao-btn ao-btn-primary").mark("abrir-portal")  # fmt: skip
            id_embudo = o["oportunidad_embudo_id"]
            if id_embudo is None:
                ui.button("Llevar al embudo", icon="view_kanban", on_click=llevar).classes(
                    "ao-btn"
                ).props("outline").mark("llevar-embudo")
            else:
                ui.button(
                    "Ver en el embudo",
                    icon="view_kanban",
                    on_click=lambda: ui.navigate.to(f"/embudo/{id_embudo}"),
                ).classes("ao-btn").props("outline").mark("ver-en-embudo")
            ui.button(
                "Volver", icon="arrow_back", on_click=lambda: ui.navigate.to("/licitaciones")
            ).classes("ao-btn").props("flat")
            ui.label("ApplyOps no contacta a nadie: tú decides si ofertas.").classes("ao-mute")

    tarjeta_desglose(o["componentes"])

    with (
        ui.card().classes("ao-card w-full q-pa-md"),
        ui.expansion("Descripción completa", icon="description").classes("w-full"),
    ):
        ui.label(o["descripcion"] or "Sin descripción").style("white-space:pre-wrap").classes(
            "ao-dim"
        )
        if o["fuente"] == "mercadopublico":
            ui.label(ATRIBUCION).classes("ao-mute text-caption")
