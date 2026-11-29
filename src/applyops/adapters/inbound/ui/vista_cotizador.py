"""Vista NiceGUI del cotizador: armar, guardar en una oportunidad y ver la propuesta.

Todo el cálculo lo hace la API (`POST /cotizaciones/simular`): la vista solo
arma la selección y pinta el resultado. Cada cambio de control pide una
simulación nueva; como en la bandeja, se numera cada pedido y solo se pinta la
respuesta del último. La propuesta se muestra en Markdown con un botón para
copiarla: el envío lo hace la persona (ADR 0003).

Refactor: Nicolás Cano Leal / Fecha: 2026-11-29
"""

from __future__ import annotations

from typing import Any

from nicegui import ui

from applyops.adapters.inbound.ui.cliente import ApiNoDisponibleError, ApiRechazoError, ClienteApi
from applyops.adapters.inbound.ui.comunes import Marcar, pildora, tarjeta_error


def miles(n: float) -> str:
    return f"{n:,.0f}".replace(",", ".")


def opciones_catalogo(catalogo: dict[str, Any]) -> dict[str, dict[str, str]]:
    """Catálogo de la API → opciones legibles para los selectores (clave → etiqueta)."""
    return {
        "paquetes": {
            p["clave"]: f"{p['nombre']}: USD {miles(p['precio_usd'])}" for p in catalogo["paquetes"]
        },
        "extras": {
            e["clave"]: f"{e['nombre']} (+USD {miles(e['precio_usd'])})" for e in catalogo["extras"]
        },
        "planes": {
            "": "Sin mantención",
            **{
                p["clave"]: f"{p['nombre']} — USD {miles(p['precio_mensual_usd'])}/mes"
                for p in catalogo["planes"]
            },
        },
    }


def seleccion_desde(estado: dict[str, Any]) -> dict[str, Any]:
    """Estado de los controles → cuerpo de la API (vacíos → None, número → int)."""
    return {
        "paquete": estado["paquete"],
        "extras": list(estado.get("extras") or []),
        "plan": estado.get("plan") or None,
        "descuento_pct": int(estado.get("descuento_pct") or 0),
    }


async def vista_cotizador(cliente: ClienteApi, marcar: Marcar, id: str | None = None) -> None:
    marcar("/cotizador", "Cotizador")
    try:
        catalogo = await cliente.catalogo()
        oportunidad = await cliente.obtener_oportunidad(id) if id else None
        abiertas = [o for o in await cliente.listar_oportunidades() if o["siguientes"]]
    except ApiRechazoError as error:
        with ui.card().classes("ao-card w-full q-pa-lg"):
            ui.label(error.mensaje).classes("text-h6")
            ui.button("Ir al cotizador", on_click=lambda: ui.navigate.to("/cotizador")).classes(
                "ao-btn"
            )
        return
    except ApiNoDisponibleError as error:
        tarjeta_error(str(error), lambda: vista_cotizador(cliente, marcar, id))
        return

    opciones = opciones_catalogo(catalogo)
    previa = (oportunidad or {}).get("seleccion") or {}
    estado: dict[str, Any] = {
        "paquete": previa.get("paquete") or catalogo["paquetes"][0]["clave"],
        "extras": previa.get("extras", []),
        "plan": previa.get("plan") or "",
        "descuento_pct": previa.get("descuento_pct", 0),
    }
    pedidos = 0

    if oportunidad:
        marcar("/cotizador", f"Cotizar: {oportunidad['prospecto']['empresa']}")

    async def recalcular() -> None:
        nonlocal pedidos
        pedidos += 1
        mio = pedidos
        try:
            c = await cliente.simular_cotizacion(seleccion_desde(estado))
        except (ApiRechazoError, ApiNoDisponibleError) as error:
            if mio == pedidos:
                ui.notify(str(error), type="negative")
            return
        if mio != pedidos:
            return  # llegó tarde: ya hay un cálculo más nuevo
        resumen.clear()
        with resumen:
            _pintar_cotizacion(c, catalogo["tarifa_minima_usd"])

    async def guardar() -> None:
        if oportunidad is None:  # el botón solo existe con oportunidad
            return
        try:
            await cliente.guardar_cotizacion(oportunidad["id"], seleccion_desde(estado))
            texto = await cliente.propuesta(oportunidad["id"])
        except (ApiRechazoError, ApiNoDisponibleError) as error:
            ui.notify(str(error), type="negative")
            return
        ui.notify("Cotización guardada; el monto de la oportunidad se actualizó", type="positive")

        def copiar() -> None:
            ui.clipboard.write(texto)
            ui.notify("Propuesta copiada")

        propuesta.clear()
        with propuesta, ui.card().classes("ao-card w-full q-pa-lg").mark("propuesta"):
            with ui.row().classes("w-full items-center"):
                ui.label("Propuesta (borrador)").classes("ao-titulo text-h6")
                ui.space()
                ui.button("Copiar Markdown", icon="content_copy", on_click=copiar).classes(
                    "ao-btn"
                ).props("flat")
            ui.markdown(texto)
            ui.label("Revísala y envíala tú: ApplyOps no envía nada.").classes("ao-mute")

    async def cambiar(clave: str, valor: Any) -> None:
        estado[clave] = valor
        await recalcular()

    with ui.card().classes("ao-card w-full q-pa-lg gap-3"):
        if oportunidad:
            with ui.row().classes("items-center gap-2"):
                pildora(oportunidad["prospecto"]["empresa"], "business")
                pildora(oportunidad["titulo"], "work")
        else:
            ui.label(
                "Simula una cotización. Para guardarla y sacar la propuesta, elige una oportunidad."
            ).classes("ao-dim")
            ui.select(
                {o["id"]: f"{o['prospecto']['empresa']} — {o['titulo']}" for o in abiertas},
                label="Oportunidad",
                on_change=lambda e: ui.navigate.to(f"/cotizador/{e.value}") if e.value else None,
            ).props("outlined").classes("w-full").mark("c-oportunidad")
        with ui.grid(columns=2).classes("w-full gap-4"):
            ui.select(
                opciones["paquetes"], value=estado["paquete"], label="Paquete",
                on_change=lambda e: cambiar("paquete", e.value),
            ).props("outlined").mark("c-paquete")  # fmt: skip
            ui.select(
                opciones["planes"], value=estado["plan"], label="Mantención",
                on_change=lambda e: cambiar("plan", e.value or ""),
            ).props("outlined").mark("c-plan")  # fmt: skip
            ui.select(
                opciones["extras"], value=estado["extras"], label="Extras", multiple=True,
                on_change=lambda e: cambiar("extras", e.value or []),
            ).props("outlined use-chips").mark("c-extras")  # fmt: skip
            ui.number(
                "Descuento (%)", value=estado["descuento_pct"], min=0, max=30, step=5,
                on_change=lambda e: cambiar("descuento_pct", e.value or 0),
            ).props("outlined").mark("c-descuento")  # fmt: skip
        if oportunidad:
            ui.button("Guardar y ver propuesta", icon="description", on_click=guardar).classes(
                "ao-btn ao-btn-primary"
            ).mark("c-guardar")
    resumen = ui.column().classes("w-full")
    propuesta = ui.column().classes("w-full")
    await recalcular()


def _pintar_cotizacion(c: dict[str, Any], tarifa_minima: int) -> None:
    with ui.card().classes("ao-card w-full q-pa-lg gap-2").mark("c-resumen"):
        with ui.row().classes("w-full items-end gap-6"):
            with ui.column().classes("gap-0"):
                ui.label("Total desarrollo").classes("ao-mute text-caption")
                ui.label(f"USD {miles(c['total_desarrollo_usd'])}").classes(
                    "ao-titulo text-h4"
                ).mark("c-total")
            with ui.column().classes("gap-0"):
                ui.label("Mensual").classes("ao-mute text-caption")
                ui.label(f"USD {miles(c['mensual_usd'])}").classes("text-h6")
            with ui.column().classes("gap-0"):
                ui.label("Primer año").classes("ao-mute text-caption")
                ui.label(f"USD {miles(c['primer_anio_usd'])}").classes("text-h6")
            with ui.column().classes("gap-0"):
                ui.label("Tarifa efectiva").classes("ao-mute text-caption")
                tarifa = c["tarifa_efectiva_usd"]
                ui.label(f"USD {tarifa:g}/h").classes(
                    "text-h6 " + ("text-warning" if tarifa < tarifa_minima else "")
                ).mark("c-tarifa")
            with ui.column().classes("gap-0"):
                ui.label("Horas estimadas").classes("ao-mute text-caption")
                ui.label(f"{c['horas_min']}–{c['horas_max']} h").classes("text-h6")
        for linea in c["lineas"]:
            ui.label(f"{linea['concepto']}: USD {miles(linea['monto_usd'])}").classes("ao-dim")
        if c["descuento_usd"]:
            ui.label(f"Descuento: −USD {miles(c['descuento_usd'])}").classes("ao-dim")
        ui.label(
            "Pagos: "
            + " · ".join(
                f"{h['nombre']} {h['porcentaje']} % (USD {miles(h['monto_usd'])})"
                for h in c["hitos"]
            )
        ).classes("ao-dim")
        for aviso in c["advertencias"]:
            ui.label(aviso).classes("text-warning text-weight-medium")
