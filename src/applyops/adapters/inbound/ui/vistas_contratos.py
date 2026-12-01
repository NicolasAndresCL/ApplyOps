"""Vistas NiceGUI de los contratos de mantención: lista con MRR y detalle de un contrato.

Registran lo que la persona pactó y trabajó (firmó, pausó, terminó, cambió de plan, anotó
horas); ningún botón factura, cobra ni contacta a nadie (ADR 0003 y 0005). La lista muestra
el MRR y los clientes contra las metas del plan de negocio y los avisos de capacidad. El
detalle ofrece solo los pasos que la API dice en `siguientes` (la UI no repite las reglas del
dominio), el cambio de plan con los planes del catálogo, el registro de horas y el resumen
del mes con la tarifa efectiva (en amarillo si cae bajo el mínimo). Las fechas efectivas se
escriben `AAAA-MM-DD`; vacías, la API usa hoy en la zona de Chile.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-01
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import date
from typing import Any

from nicegui import ui

from applyops.adapters.inbound.ui.cliente import ApiNoDisponibleError, ApiRechazoError, ClienteApi
from applyops.adapters.inbound.ui.comunes import Marcar, pildora, tarjeta_error
from applyops.adapters.inbound.ui.vistas_embudo import texto_monto

ESTADOS = {"activo": "Activo", "pausado": "Pausado", "terminado": "Terminado"}
FILTRO_ESTADO = {"": "Todos", **ESTADOS}
EVENTOS = {
    "alta": "Alta",
    "pausa": "Pausa",
    "reanudacion": "Reanudación",
    "termino": "Término",
    "cambio_plan": "Cambio de plan",
}
# Texto del botón de cada destino: «activo» desde un pausado es reanudar.
ACCIONES = {"pausado": "Pausar", "activo": "Reanudar", "terminado": "Terminar"}
# El término es el único paso que cierra el contrato: va como botón secundario.
DESTINO_SECUNDARIO = "terminado"


def texto_mrr(metricas: dict[str, Any]) -> str:
    """«USD 650 / meta USD 1.500», para la tarjeta del MRR."""
    return f"{texto_monto(metricas['mrr_usd'])} / meta {texto_monto(metricas['meta_mrr_usd'])}"


def texto_clientes(metricas: dict[str, Any]) -> str:
    """«2 / meta 3», clientes con mantención activa contra la meta."""
    return f"{metricas['clientes_mantencion']} / meta {metricas['meta_clientes_mantencion']}"


def texto_tarifa(resumen: dict[str, Any]) -> str:
    """Tarifa efectiva del mes, o «sin horas» (no es lo mismo que una tarifa infinita)."""
    tarifa = resumen["tarifa_efectiva_usd"]
    return "sin horas" if tarifa is None else f"USD {tarifa:g}/h"


def texto_horas(resumen: dict[str, Any]) -> str:
    """«5 / 4 h» (usadas contra las del plan)."""
    return f"{resumen['horas_usadas']:g} / {resumen['horas_plan']:g} h"


def fecha_valida(texto: str) -> bool:
    """Vacío vale (la API usa hoy); si no, debe ser una fecha AAAA-MM-DD real."""
    if not texto.strip():
        return True
    try:
        date.fromisoformat(texto.strip())
    except ValueError:
        return False
    return True


def tarjeta_mrr(metricas: dict[str, Any]) -> None:
    """MRR y clientes contra las metas, más los avisos de capacidad."""
    with ui.card().classes("ao-card w-full q-pa-md").mark("tarjeta-mrr"):
        ui.label("Mantención").classes("ao-titulo text-h6")
        with ui.row().classes("w-full gap-6"):
            for etiqueta, valor in (
                ("MRR actual", texto_mrr(metricas)),
                ("Clientes en mantención", texto_clientes(metricas)),
            ):
                with ui.column().classes("gap-0"):
                    ui.label(valor).classes("text-h5 text-weight-bold")
                    ui.label(etiqueta).classes("ao-mute text-caption")
        for aviso in metricas["avisos_capacidad"]:
            pildora(aviso, "warning").classes("text-warning").mark("aviso-capacidad")


async def vista_contratos(cliente: ClienteApi, marcar: Marcar) -> None:
    marcar("/contratos", "Contratos")
    filtros: dict[str, Any] = {"estado": ""}
    pedidos = 0  # cada carga toma un número; solo pinta la respuesta del último pedido

    async def cargar() -> None:
        nonlocal pedidos
        pedidos += 1
        mio = pedidos
        try:
            metricas = await cliente.metricas_servicios()
            contratos = await cliente.listar_contratos(estado=filtros["estado"] or None)
        except ApiNoDisponibleError as error:
            if mio == pedidos:
                tablero.clear()
                with tablero:
                    tarjeta_error(str(error), cargar)
            return
        if mio != pedidos:
            return
        tablero.clear()
        with tablero:
            tarjeta_mrr(metricas)
            if not contratos:
                with ui.card().classes("ao-card w-full q-pa-lg").mark("contratos-vacios"):
                    ui.label("No hay contratos con este filtro").classes("text-h6")
                    ui.label(
                        "Abre una oportunidad ganada del embudo y pulsa «Abrir contrato de "
                        "mantención» para empezar a medir el MRR."
                    ).classes("ao-dim")
                return
            for c in contratos:
                with (
                    ui.card()
                    .classes("ao-card w-full q-pa-md cursor-pointer")
                    .on("click", lambda _, i=c["id"]: ui.navigate.to(f"/contrato/{i}"))
                    .mark(f"contrato-{c['id']}"),
                    ui.row().classes("w-full items-center no-wrap gap-3"),
                ):
                    with ui.column().classes("col gap-0"):
                        ui.label(c["empresa"]).classes("text-weight-medium")
                        ui.label(c["plan_nombre"]).classes("ao-dim text-caption")
                    ui.label(f"{texto_monto(c['precio_mensual_usd'])}/mes").classes(
                        "text-weight-medium"
                    )
                    pildora(ESTADOS.get(c["estado"], c["estado"]), "flag")
                    if c["resumen_horas_mes"]["excedidas"]:
                        pildora("Horas excedidas", "schedule").classes("text-warning").mark(
                            f"excedidas-{c['id']}"
                        )

    async def cambiar(valor: Any) -> None:
        filtros["estado"] = valor or ""
        await cargar()

    with ui.row().classes("w-full items-center gap-3"):
        ui.select(
            FILTRO_ESTADO,
            value="",
            label="Estado",
            on_change=lambda e: cambiar(e.value),
        ).props("outlined dense options-dense").style("width:170px").mark("filtro-estado")
    # Después de los controles: si se crea antes, quedarían bajo la lista.
    tablero = ui.column().classes("w-full gap-3")
    await cargar()


async def vista_contrato(cliente: ClienteApi, marcar: Marcar, id: str) -> None:
    marcar(None, "Contrato")
    caja = ui.column().classes("w-full gap-4")

    async def pintar() -> None:
        # Navegar a la misma ruta no vuelve a dibujar la sub-página: tras un cambio se
        # repinta este contenedor con los datos frescos de la API.
        caja.clear()
        with caja:
            await _detalle(cliente, marcar, id, pintar)

    await pintar()


async def _detalle(
    cliente: ClienteApi, marcar: Marcar, id: str, repintar: Callable[[], Awaitable[None]]
) -> None:
    try:
        c = await cliente.obtener_contrato(id)
        catalogo = await cliente.catalogo()
    except ApiRechazoError as error:
        with ui.card().classes("ao-card w-full q-pa-lg"):
            ui.label(error.mensaje).classes("text-h6")
            ui.button("Volver a contratos", on_click=lambda: ui.navigate.to("/contratos")).classes(
                "ao-btn"
            )
        return
    except ApiNoDisponibleError as error:
        tarjeta_error(str(error), repintar)
        return
    marcar(None, c["empresa"])
    planes = {
        p["clave"]: f"{p['nombre']} — {texto_monto(p['precio_mensual_usd'])}/mes"
        for p in catalogo["planes"]
        if p["clave"] != c["plan_clave"]
    }
    estado: dict[str, Any] = {
        "nota": "",
        "motivo": "",
        "fecha": "",
        "plan": next(iter(planes), None),
        "horas": None,
        "nota_horas": "",
    }

    async def llamar(accion: Awaitable[Any], exito: str) -> None:
        try:
            await accion
        except ApiRechazoError as error:
            ui.notify(error.mensaje, type="warning", multi_line=True)
            return
        except ApiNoDisponibleError as error:
            ui.notify(str(error), type="negative")
            return
        ui.notify(exito, type="positive")
        await repintar()

    def fecha_o_none() -> str | None:
        return estado["fecha"].strip() or None

    def revisar_fecha() -> bool:
        if fecha_valida(estado["fecha"]):
            return True
        ui.notify("La fecha va como AAAA-MM-DD", type="warning")
        return False

    async def mover(destino: str) -> None:
        if not revisar_fecha():
            return
        await llamar(
            cliente.cambiar_estado_contrato(
                id,
                destino,
                motivo=estado["motivo"] or None,
                nota=estado["nota"],
                fecha=fecha_o_none(),
            ),
            f"Ahora «{ESTADOS.get(destino, destino)}»",
        )

    async def cambiar_plan() -> None:
        if not estado["plan"]:
            ui.notify("Elige el plan al que cambias", type="warning")
            return
        if not revisar_fecha():
            return
        await llamar(
            cliente.cambiar_plan_contrato(
                id, estado["plan"], nota=estado["nota"], fecha=fecha_o_none()
            ),
            "Plan cambiado",
        )

    async def registrar_horas() -> None:
        # Sin esto, un campo vacío llegaría a la API como null y volvería un 422 en inglés.
        if not estado["horas"]:
            ui.notify("Escribe las horas trabajadas", type="warning")
            return
        if not revisar_fecha():
            return
        await llamar(
            cliente.registrar_horas_contrato(
                id, float(estado["horas"]), nota=estado["nota_horas"], fecha=fecha_o_none()
            ),
            "Horas registradas",
        )

    r = c["resumen_horas_mes"]
    with ui.card().classes("ao-card w-full q-pa-lg gap-2"):
        ui.label(c["empresa"]).classes("ao-titulo text-h5")
        ui.label(f"{c['plan_nombre']} · {texto_monto(c['precio_mensual_usd'])}/mes").classes(
            "ao-dim text-subtitle1"
        )
        with ui.row().classes("gap-2"):
            pildora(ESTADOS.get(c["estado"], c["estado"]), "flag").mark("estado-contrato")
            pildora(f"Desde el {c['inicio']}", "event")
            if c["fin"]:
                pildora(f"Terminado el {c['fin']}", "event_busy")
        if c["motivo_termino"]:
            ui.label(f"Motivo: {c['motivo_termino']}").classes("text-warning text-weight-medium")
        ui.button(
            "Ver la oportunidad",
            icon="view_kanban",
            on_click=lambda: ui.navigate.to(f"/embudo/{c['oportunidad_id']}"),
        ).classes("ao-btn").props("flat").mark("ver-oportunidad")

        if c["siguientes"]:
            ui.label("Registrar cambio").classes("ao-titulo text-h6 q-mt-md")
            ui.input("Fecha efectiva (AAAA-MM-DD; vacío = hoy)").bind_value(estado, "fecha").props(
                "outlined"
            ).classes("w-full").mark("fecha")
            ui.input("Nota").bind_value(estado, "nota").props("outlined").classes("w-full").mark(
                "nota"
            )
            if "terminado" in c["siguientes"]:
                ui.input("Motivo si se termina (obligatorio)").bind_value(estado, "motivo").props(
                    "outlined"
                ).classes("w-full").mark("motivo")
            with ui.row().classes("gap-2"):
                for destino in c["siguientes"]:
                    secundario = destino == DESTINO_SECUNDARIO
                    ui.button(
                        ACCIONES.get(destino, destino),
                        on_click=lambda _, d=destino: mover(d),
                    ).classes("ao-btn" if secundario else "ao-btn ao-btn-primary").props(
                        "outline" if secundario else ""
                    ).mark(f"a-{destino}")
            if planes:
                ui.label("Cambiar de plan").classes("ao-titulo text-h6 q-mt-md")
                with ui.row().classes("items-center gap-2"):
                    ui.select(planes, label="Nuevo plan").bind_value(estado, "plan").props(
                        "outlined dense"
                    ).style("min-width:260px").mark("plan-nuevo")
                    ui.button("Cambiar plan", icon="swap_vert", on_click=cambiar_plan).classes(
                        "ao-btn"
                    ).props("outline").mark("cambiar-plan")
        else:
            ui.label(
                "Contrato terminado: aún puedes anotar horas hasta su fecha de término."
            ).classes("ao-mute")

        ui.label("Registrar horas trabajadas").classes("ao-titulo text-h6 q-mt-md")
        with ui.row().classes("items-center gap-2"):
            ui.number("Horas", min=0, max=24, step=0.5).bind_value(estado, "horas").props(
                "outlined dense"
            ).mark("horas")
            ui.input("Nota de las horas").bind_value(estado, "nota_horas").props(
                "outlined dense"
            ).style("min-width:260px").mark("nota-horas")
            ui.button("Registrar horas", icon="schedule", on_click=registrar_horas).classes(
                "ao-btn ao-btn-primary"
            ).mark("registrar-horas")
        ui.label("ApplyOps no factura ni cobra: solo registra lo pactado y lo trabajado.").classes(
            "ao-mute"
        )

    with ui.card().classes("ao-card w-full q-pa-lg gap-1").mark("resumen-horas"):
        ui.label("Horas de este mes").classes("ao-titulo text-h6")
        with ui.row().classes("gap-6"):
            with ui.column().classes("gap-0"):
                ui.label(texto_horas(r)).classes("text-h5 text-weight-bold").mark("horas-mes")
                ui.label("Usadas / del plan").classes("ao-mute text-caption")
            with ui.column().classes("gap-0"):
                tarifa = ui.label(texto_tarifa(r)).classes("text-h5 text-weight-bold")
                tarifa.mark("tarifa-efectiva")
                if r["bajo_minimo"]:
                    tarifa.classes("text-warning")
                ui.label("Tarifa efectiva").classes("ao-mute text-caption")
        if r["excedidas"]:
            pildora("Horas excedidas", "schedule").classes("text-warning").mark("horas-excedidas")
        if r["bajo_minimo"]:
            pildora("Tarifa bajo el mínimo del catálogo", "trending_down").classes(
                "text-warning"
            ).mark("bajo-minimo")

    with ui.card().classes("ao-card w-full q-pa-lg").mark("historial"):
        ui.label("Historial").classes("ao-titulo text-h6")
        for e in c["historial"]:
            ui.label(
                f"{e['fecha']} · {EVENTOS.get(e['tipo'], e['tipo'])} · {e['plan_nombre']} · "
                f"{texto_monto(e['precio_mensual_usd'])}/mes"
                + (f" · {e['nota']}" if e["nota"] else "")
            ).classes("ao-dim")

    with ui.card().classes("ao-card w-full q-pa-lg").mark("lista-horas"):
        ui.label("Horas registradas").classes("ao-titulo text-h6")
        if not c["horas"]:
            ui.label("Sin horas registradas todavía.").classes("ao-mute")
        for h in sorted(c["horas"], key=lambda x: x["fecha"], reverse=True):
            ui.label(
                f"{h['fecha']} · {h['horas']:g} h" + (f" · {h['nota']}" if h["nota"] else "")
            ).classes("ao-dim")

    ui.button(
        "Volver a contratos", icon="arrow_back", on_click=lambda: ui.navigate.to("/contratos")
    ).classes("ao-btn").props("flat")
