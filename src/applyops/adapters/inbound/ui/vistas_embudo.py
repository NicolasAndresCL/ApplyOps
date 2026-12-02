"""Vistas NiceGUI del embudo comercial: kanban por etapa y detalle de una oportunidad.

Registran lo que la persona hizo (contactó, tuvo reunión, envió propuesta). Ningún
botón envía mensajes ni propuestas (ADR 0003): las etapas a las que se puede pasar
vienen de la API (`siguientes`), la UI no repite las reglas del dominio.

Desde la 0.8.0, el detalle de una oportunidad ganada ofrece «Abrir contrato de mantención»
(con el plan de su cotización o, si no tiene, el que se elija) o «Ver contrato» si ya
tiene uno sin terminar; el contrato lo crea la API, la UI solo lo pide.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-02
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from nicegui import ui

from applyops.adapters.inbound.ui.cliente import ApiNoDisponibleError, ApiRechazoError, ClienteApi
from applyops.adapters.inbound.ui.comunes import Marcar, pildora, tarjeta_error

ETAPAS = {
    "identificado": "Identificado",
    "contactado": "Contactado",
    "reunion": "Reunión",
    "propuesta": "Propuesta",
    "ganado": "Ganado",
    "perdido": "Perdido",
}
CANALES = {
    "linkedin": "LinkedIn",
    "workana": "Workana",
    "referido": "Referido",
    "compra_agil": "Compra Ágil",
    "getonboard": "Get on Board",
    "mercado_publico": "Mercado Público",
    "contra": "Contra",
    "evento": "Evento",
    "otro": "Otro",
}


def texto_monto(monto: int | None) -> str:
    """USD con separador de miles chileno, o «sin monto»."""
    return "sin monto" if monto is None else "USD " + f"{monto:,}".replace(",", ".")


def por_etapa(oportunidades: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """Agrupa en columnas, en el orden del embudo (todas las etapas, aunque estén vacías)."""
    columnas: dict[str, list[dict[str, Any]]] = {etapa: [] for etapa in ETAPAS}
    for o in oportunidades:
        columnas.setdefault(o["etapa"], []).append(o)
    return columnas


def entradas_desde_formulario(f: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """Formulario → cuerpos de `POST /prospectos` y `POST /oportunidades` (sin `prospecto_id`)."""
    monto = f.get("monto_estimado_usd")
    prospecto = {
        clave: (f.get(clave) or "").strip()
        for clave in ("empresa", "contacto", "cargo", "rubro", "medio_contacto")
    }
    prospecto["canal"] = f.get("canal") or "otro"
    oportunidad = {
        "titulo": (f.get("titulo") or "").strip(),
        "monto_estimado_usd": int(monto) if monto not in (None, "") else None,
    }
    return prospecto, oportunidad


async def vista_embudo(cliente: ClienteApi, marcar: Marcar) -> None:
    marcar("/embudo", "Embudo comercial")
    f: dict[str, Any] = {"canal": "linkedin"}

    async def cargar() -> None:
        try:
            oportunidades = await cliente.listar_oportunidades()
        except ApiNoDisponibleError as error:
            tablero.clear()
            with tablero:
                tarjeta_error(str(error), cargar)
            return
        tablero.clear()
        with tablero:
            if not oportunidades:
                with ui.card().classes("ao-card w-full q-pa-lg").mark("embudo-vacio"):
                    ui.label("Aún no hay oportunidades").classes("text-h6")
                    ui.label(
                        "Registra un prospecto con su oportunidad. ApplyOps no contacta a nadie: "
                        "anota aquí lo que hiciste y avanza la etapa."
                    ).classes("ao-dim")
                return
            with ui.row().classes("w-full no-wrap items-start gap-3").style("overflow-x:auto"):
                for etapa, lista in por_etapa(oportunidades).items():
                    with (
                        ui.card()
                        .classes("ao-card q-pa-sm gap-2")
                        .style("min-width:200px; flex:1")
                        .mark(f"col-{etapa}")
                    ):
                        ui.label(f"{ETAPAS.get(etapa, etapa)} ({len(lista)})").classes(
                            "ao-titulo text-subtitle1 text-weight-bold"
                        )
                        for o in lista:
                            with (
                                ui.card()
                                .classes("w-full q-pa-sm cursor-pointer gap-0")
                                .on("click", lambda _, i=o["id"]: ui.navigate.to(f"/embudo/{i}"))
                                .mark(f"op-{o['id']}")
                            ):
                                ui.label(o["prospecto"]["empresa"]).classes("text-weight-medium")
                                ui.label(o["titulo"]).classes("ao-dim text-caption")
                                ui.label(texto_monto(o["monto_estimado_usd"])).classes(
                                    "ao-mute text-caption"
                                )

    async def guardar() -> None:
        prospecto, oportunidad = entradas_desde_formulario(f)
        try:
            creado = await cliente.registrar_prospecto(prospecto)
            await cliente.abrir_oportunidad({**oportunidad, "prospecto_id": creado["id"]})
        except ApiRechazoError as error:
            ui.notify(error.mensaje, type="negative", multi_line=True)
            return
        except ApiNoDisponibleError as error:
            ui.notify(str(error), type="negative")
            return
        ui.notify(f"Oportunidad abierta con {creado['empresa']}", type="positive")
        for clave in ("empresa", "contacto", "cargo", "rubro", "medio_contacto", "titulo"):
            f[clave] = ""
        f["monto_estimado_usd"] = None
        await cargar()

    with (
        ui.expansion("Nueva oportunidad", icon="add_business")
        .classes("ao-card w-full")
        .mark("nueva-oportunidad")
    ):
        with ui.grid(columns=2).classes("w-full gap-4 q-pa-sm"):
            ui.input("Empresa *").bind_value(f, "empresa").props("outlined").mark("e-empresa")
            ui.input("Oportunidad *").bind_value(f, "titulo").props("outlined").mark("e-titulo")
            ui.input("Contacto").bind_value(f, "contacto").props("outlined")
            ui.input("Cargo").bind_value(f, "cargo").props("outlined")
            ui.select(CANALES, label="Canal").bind_value(f, "canal").props("outlined")
            ui.input("Rubro").bind_value(f, "rubro").props("outlined")
            ui.input("Medio de contacto (correo o perfil)").bind_value(f, "medio_contacto").props(
                "outlined"
            )
            ui.number("Monto estimado (USD)", min=0).bind_value(f, "monto_estimado_usd").props(
                "outlined"
            ).mark("e-monto")
        ui.button("Abrir oportunidad", icon="add", on_click=guardar).classes(
            "ao-btn ao-btn-primary q-ma-sm"
        ).mark("e-guardar")
    # Después del formulario: si se crea antes, el tablero queda arriba.
    tablero = ui.column().classes("w-full")
    await cargar()


async def vista_oportunidad(cliente: ClienteApi, marcar: Marcar, id: str) -> None:
    marcar(None, "Oportunidad")
    caja = ui.column().classes("w-full gap-4")

    async def pintar() -> None:
        # Navegar a la misma ruta no vuelve a dibujar la sub-página: tras un cambio de
        # etapa se repinta este contenedor con los datos frescos de la API.
        caja.clear()
        with caja:
            await _detalle(cliente, marcar, id, pintar)

    await pintar()


async def _detalle(
    cliente: ClienteApi, marcar: Marcar, id: str, repintar: Callable[[], Awaitable[None]]
) -> None:
    try:
        o = await cliente.obtener_oportunidad(id)
    except ApiRechazoError as error:
        with ui.card().classes("ao-card w-full q-pa-lg"):
            ui.label(error.mensaje).classes("text-h6")
            ui.button("Volver al embudo", on_click=lambda: ui.navigate.to("/embudo")).classes(
                "ao-btn"
            )
        return
    except ApiNoDisponibleError as error:
        tarjeta_error(str(error), repintar)
        return
    p = o["prospecto"]
    marcar(None, p["empresa"])
    estado: dict[str, Any] = {"nota": "", "motivo": ""}

    async def mover(destino: str) -> None:
        try:
            await cliente.mover_oportunidad(
                id, destino, motivo=estado["motivo"] or None, nota=estado["nota"]
            )
        except ApiRechazoError as error:
            ui.notify(error.mensaje, type="warning", multi_line=True)
            return
        except ApiNoDisponibleError as error:
            ui.notify(str(error), type="negative")
            return
        ui.notify(f"Ahora en «{ETAPAS.get(destino, destino)}»", type="positive")
        await repintar()

    async def borrar() -> None:
        try:
            await cliente.borrar_prospecto(p["id"])
        except (ApiRechazoError, ApiNoDisponibleError) as error:
            ui.notify(str(error), type="negative")
            return
        dialogo.close()
        ui.notify(f"{p['empresa']}, sus oportunidades y contratos fueron borrados", type="positive")
        ui.navigate.to("/embudo")

    with ui.card().classes("ao-card w-full q-pa-lg gap-2"):
        ui.label(o["titulo"]).classes("ao-titulo text-h5")
        ui.label(p["empresa"]).classes("ao-dim text-subtitle1")
        with ui.row().classes("gap-2"):
            pildora(ETAPAS.get(o["etapa"], o["etapa"]), "flag")
            pildora(texto_monto(o["monto_estimado_usd"]), "payments")
            pildora(CANALES.get(p["canal"], p["canal"]), "campaign")
            if p["contacto"]:
                pildora(f"{p['contacto']}" + (f" · {p['cargo']}" if p["cargo"] else ""), "person")
            if p["medio_contacto"]:
                pildora(p["medio_contacto"], "alternate_email")
        if o["motivo_perdida"]:
            ui.label(f"Perdida: {o['motivo_perdida']}").classes("text-warning text-weight-medium")

        if o["siguientes"]:
            ui.label("Registrar avance").classes("ao-titulo text-h6 q-mt-md")
            ui.input("Nota (qué hiciste)").bind_value(estado, "nota").props("outlined").classes(
                "w-full"
            ).mark("nota")
            if "perdido" in o["siguientes"]:
                ui.input("Motivo si se pierde").bind_value(estado, "motivo").props(
                    "outlined"
                ).classes("w-full").mark("motivo")
            with ui.row().classes("gap-2"):
                for destino in o["siguientes"]:
                    ui.button(
                        f"→ {ETAPAS.get(destino, destino)}",
                        on_click=lambda _, d=destino: mover(d),
                    ).classes("ao-btn" if destino == "perdido" else "ao-btn ao-btn-primary").props(
                        "outline" if destino == "perdido" else ""
                    ).mark(f"a-{destino}")
        else:
            ui.label("Oportunidad cerrada.").classes("ao-mute")
        ui.label("ApplyOps no contacta a nadie: el mensaje lo envías tú.").classes("ao-mute")

    with ui.card().classes("ao-card w-full q-pa-lg").mark("historial"):
        ui.label("Historial").classes("ao-titulo text-h6")
        if not o["historial"]:
            ui.label("Sin movimientos todavía.").classes("ao-mute")
        for c in o["historial"]:
            ui.label(
                f"{c['momento'][:10]} · {ETAPAS.get(c['desde'], c['desde'])} → "
                f"{ETAPAS.get(c['hacia'], c['hacia'])}" + (f" · {c['nota']}" if c["nota"] else "")
            ).classes("ao-dim")

    if o["etapa"] == "ganado":
        await _bloque_contrato(cliente, id, o.get("seleccion"))

    with ui.dialog() as dialogo, ui.card().classes("q-pa-lg"):
        ui.label(f"¿Borrar a {p['empresa']}, sus oportunidades y sus contratos?").classes("text-h6")
        ui.label("Es un borrado real (solicitud de supresión de datos).").classes("ao-dim")
        with ui.row().classes("gap-2"):
            ui.button("Borrar", icon="delete", on_click=borrar).props("color=negative").mark(
                "confirmar-borrado"
            )
            ui.button("Cancelar", on_click=dialogo.close).props("flat")
    with ui.row().classes("gap-2"):
        ui.button(
            "Volver al embudo", icon="arrow_back", on_click=lambda: ui.navigate.to("/embudo")
        ).classes("ao-btn").props("flat")
        ui.button(
            "Recotizar" if o.get("seleccion") else "Cotizar",
            icon="request_quote",
            on_click=lambda: ui.navigate.to(f"/cotizador/{id}"),
        ).classes("ao-btn").props("flat").mark("cotizar")
        ui.button("Borrar prospecto", icon="delete", on_click=dialogo.open).classes("ao-btn").props(
            "flat"
        ).mark("borrar-prospecto")


async def _bloque_contrato(
    cliente: ClienteApi, oportunidad_id: str, seleccion: dict[str, Any] | None
) -> None:
    """Para una oportunidad ganada: enlace al contrato vigente o botón para abrir uno.

    Usa el plan de la cotización; si no tiene, deja elegir uno del catálogo.
    """
    try:
        contratos = await cliente.contratos_de_oportunidad(oportunidad_id)
        catalogo = await cliente.catalogo()
    except (ApiRechazoError, ApiNoDisponibleError) as error:
        with ui.card().classes("ao-card w-full q-pa-lg"):
            ui.label(f"No se pudo consultar el contrato: {error}").classes("ao-dim")
        return
    vigente = next((c for c in contratos if c["estado"] != "terminado"), None)
    planes = {
        p["clave"]: f"{p['nombre']} — {texto_monto(p['precio_mensual_usd'])}/mes"
        for p in catalogo["planes"]
    }
    plan_cotizado = (seleccion or {}).get("plan")
    elegido: dict[str, Any] = {"plan": plan_cotizado or next(iter(planes), None)}

    async def abrir() -> None:
        try:
            contrato = await cliente.abrir_contrato(oportunidad_id, plan=elegido["plan"])
        except ApiRechazoError as error:
            ui.notify(error.mensaje, type="warning", multi_line=True)
            return
        except ApiNoDisponibleError as error:
            ui.notify(str(error), type="negative")
            return
        ui.notify("Contrato de mantención abierto", type="positive")
        ui.navigate.to(f"/contrato/{contrato['id']}")

    with ui.card().classes("ao-card w-full q-pa-lg gap-2").mark("bloque-contrato"):
        ui.label("Mantención").classes("ao-titulo text-h6")
        if vigente is not None:
            ui.label(
                f"{vigente['plan_nombre']} · {texto_monto(vigente['precio_mensual_usd'])}/mes"
            ).classes("ao-dim")
            ui.button(
                "Ver contrato",
                icon="handshake",
                on_click=lambda: ui.navigate.to(f"/contrato/{vigente['id']}"),
            ).classes("ao-btn ao-btn-primary").mark("ver-contrato")
            return
        if plan_cotizado in planes:
            ui.label(f"Plan de la cotización: {planes[plan_cotizado]}").classes("ao-dim")
        else:
            ui.label("La cotización no tiene plan de mantención: elige uno.").classes("ao-dim")
            ui.select(planes, label="Plan").bind_value(elegido, "plan").props(
                "outlined dense"
            ).style("min-width:260px").mark("plan-contrato")
        ui.button("Abrir contrato de mantención", icon="handshake", on_click=abrir).classes(
            "ao-btn ao-btn-primary"
        ).mark("abrir-contrato")
