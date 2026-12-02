"""Vistas NiceGUI del seguimiento de postulaciones: lista con resumen semanal y detalle.

Registran lo que la persona hizo (postuló, tuvo entrevista, recibió respuesta). Ningún
botón postula (ADR 0001): el enlace «Abrir la oferta original» lleva al portal y el
clic final es humano. Los estados a los que se puede pasar vienen de la API
(`siguientes`) y el aviso «toca seguimiento» también: la UI no repite las reglas del
dominio. Desde la 0.9.0 el detalle incluye la tarjeta «CV y carta» (`vistas_documentos.py`).

Refactor: Nicolás Cano Leal / Fecha: 2026-12-01
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from nicegui import ui

from applyops.adapters.inbound.ui.cliente import ApiNoDisponibleError, ApiRechazoError, ClienteApi
from applyops.adapters.inbound.ui.comunes import Marcar, pildora, tarjeta_error
from applyops.adapters.inbound.ui.vistas_documentos import tarjeta_documentos

ESTADOS = {
    "guardada": "Guardada",
    "postulada": "Postulada",
    "entrevista": "Entrevista",
    "oferta": "Oferta",
    "aceptada": "Aceptada",
    "rechazada": "Rechazada",
    "retirada": "Retirada",
}
FILTRO_ESTADO = {"": "Todas", **ESTADOS}
# Estados que cierran con un motivo opcional: se pide el campo solo si el paso lo permite.
ESTADOS_CON_MOTIVO = ("rechazada", "retirada")
# Destinos que se ofrecen como botón secundario (cierres negativos).
ESTADOS_SECUNDARIOS = ESTADOS_CON_MOTIVO
PORCENTAJE = 100


def texto_tasa(tasa: float | None) -> str:
    """Tasa de respuesta en porcentaje, o «sin datos» (no es lo mismo que 0 %)."""
    return "sin datos" if tasa is None else f"{round(tasa * PORCENTAJE)} %"


def texto_meta(resumen: dict[str, Any]) -> str:
    """«3 / meta 5–10», para la tarjeta del resumen."""
    return f"{resumen['postuladas']} / meta {resumen['meta_min']}–{resumen['meta_max']}"


def fila_resumen(resumen: dict[str, Any]) -> list[tuple[str, str]]:
    """Las cifras de la tarjeta del resumen semanal, ya legibles: (etiqueta, valor)."""
    return [
        ("Postuladas", texto_meta(resumen)),
        ("Entrevistas", str(resumen["entrevistas"])),
        ("Ofertas", str(resumen["ofertas"])),
        ("Tasa de respuesta", texto_tasa(resumen["tasa_respuesta"])),
        ("Toca seguimiento", str(resumen["pendientes_seguimiento"])),
    ]


async def vista_postulaciones(cliente: ClienteApi, marcar: Marcar) -> None:
    marcar("/postulaciones", "Postulaciones")
    filtros: dict[str, Any] = {"estado": "", "seguimiento": False}
    pedidos = 0  # cada carga toma un número; solo pinta la respuesta del último pedido

    async def cargar() -> None:
        nonlocal pedidos
        pedidos += 1
        mio = pedidos
        try:
            resumen = await cliente.resumen_semanal()
            postulaciones = await cliente.listar_postulaciones(
                estado=filtros["estado"] or None, seguimiento=filtros["seguimiento"]
            )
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
            _tarjeta_resumen(resumen)
            if not postulaciones:
                with ui.card().classes("ao-card w-full q-pa-lg").mark("postulaciones-vacias"):
                    ui.label("No hay postulaciones con estos filtros").classes("text-h6")
                    ui.label(
                        "Abre una oferta de la bandeja y pulsa «Seguir postulación» para "
                        "empezar a llevar su seguimiento."
                    ).classes("ao-dim")
                return
            for p in postulaciones:
                with (
                    ui.card()
                    .classes("ao-card w-full q-pa-md cursor-pointer")
                    .on("click", lambda _, i=p["id"]: ui.navigate.to(f"/postulacion/{i}"))
                    .mark(f"post-{p['id']}"),
                    ui.row().classes("w-full items-center no-wrap gap-3"),
                ):
                    with ui.column().classes("col gap-0"):
                        ui.label(p["titulo"]).classes("text-weight-medium")
                        ui.label(p["empresa"]).classes("ao-dim text-caption")
                    pildora(ESTADOS.get(p["estado"], p["estado"]), "flag")
                    ui.label(f"Última actividad {p['actualizada_en'][:10]}").classes(
                        "ao-mute text-caption"
                    )
                    if p["toca_seguimiento"]:
                        pildora("Toca seguimiento", "notification_important").mark(
                            f"toca-{p['id']}"
                        )

    async def cambiar(clave: str, valor: Any) -> None:
        filtros[clave] = valor
        await cargar()

    with ui.row().classes("w-full items-center gap-3"):
        ui.select(
            FILTRO_ESTADO,
            value="",
            label="Estado",
            on_change=lambda e: cambiar("estado", e.value or ""),
        ).props("outlined dense options-dense").style("width:170px").mark("filtro-estado")
        ui.switch(
            "Solo toca seguimiento", on_change=lambda e: cambiar("seguimiento", bool(e.value))
        ).mark("solo-seguimiento")
    # Después de los controles: si se crea antes, quedarían bajo la lista.
    tablero = ui.column().classes("w-full gap-3")
    await cargar()


def _tarjeta_resumen(resumen: dict[str, Any]) -> None:
    with ui.card().classes("ao-card w-full q-pa-md").mark("resumen-semanal"):
        ui.label("Esta semana").classes("ao-titulo text-h6")
        with ui.row().classes("w-full gap-6"):
            for etiqueta, valor in fila_resumen(resumen):
                with ui.column().classes("gap-0"):
                    ui.label(valor).classes("text-h5 text-weight-bold")
                    ui.label(etiqueta).classes("ao-mute text-caption")
        if resumen["en_meta"]:
            ui.label("Meta semanal cumplida.").classes("text-positive")


async def vista_postulacion(cliente: ClienteApi, marcar: Marcar, id: str) -> None:
    marcar(None, "Postulación")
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
        p = await cliente.obtener_postulacion(id)
    except ApiRechazoError as error:
        with ui.card().classes("ao-card w-full q-pa-lg"):
            ui.label(error.mensaje).classes("text-h6")
            ui.button(
                "Volver a postulaciones", on_click=lambda: ui.navigate.to("/postulaciones")
            ).classes("ao-btn")
        return
    except ApiNoDisponibleError as error:
        tarjeta_error(str(error), repintar)
        return
    marcar(None, p["empresa"])
    estado: dict[str, Any] = {"nota": "", "motivo": ""}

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

    async def mover(destino: str) -> None:
        await llamar(
            cliente.mover_postulacion(
                id, destino, nota=estado["nota"], motivo=estado["motivo"] or None
            ),
            f"Ahora en «{ESTADOS.get(destino, destino)}»",
        )

    async def anotar() -> None:
        # Sin esto, el 422 de la API llega con el mensaje de Pydantic en inglés.
        if not estado["nota"].strip():
            ui.notify("Escribe la nota antes de anotar", type="warning")
            return
        await llamar(cliente.anotar_postulacion(id, estado["nota"]), "Nota anotada")

    async def borrar() -> None:
        try:
            await cliente.borrar_postulacion(id)
        except (ApiRechazoError, ApiNoDisponibleError) as error:
            ui.notify(str(error), type="negative")
            return
        dialogo.close()
        ui.notify("Postulación borrada", type="positive")
        ui.navigate.to("/postulaciones")

    with ui.card().classes("ao-card w-full q-pa-lg gap-2"):
        ui.label(p["titulo"]).classes("ao-titulo text-h5")
        ui.label(p["empresa"]).classes("ao-dim text-subtitle1")
        with ui.row().classes("gap-2"):
            pildora(ESTADOS.get(p["estado"], p["estado"]), "flag")
            if p["postulada_en"]:
                pildora(f"Postulada el {p['postulada_en'][:10]}", "send")
            if p["toca_seguimiento"]:
                pildora("Toca seguimiento", "notification_important").mark("toca-seguimiento")
            elif p["proximo_seguimiento"]:
                pildora(f"Seguimiento desde el {p['proximo_seguimiento'][:10]}", "event")
        if p["motivo_cierre"]:
            ui.label(f"Motivo: {p['motivo_cierre']}").classes("text-warning text-weight-medium")
        with ui.row().classes("items-center gap-3"):
            ui.button(
                "Abrir la oferta original", icon="open_in_new",
                on_click=lambda: ui.navigate.to(p["url"], new_tab=True),
            ).classes("ao-btn ao-btn-primary").mark("abrir-original")  # fmt: skip
            ui.button(
                "Ver la oferta en ApplyOps",
                icon="travel_explore",
                on_click=lambda: ui.navigate.to(f"/oferta/{p['oferta_clave']}"),
            ).classes("ao-btn").props("outline").mark("ver-oferta")

        ui.label("Registrar avance o nota").classes("ao-titulo text-h6 q-mt-md")
        ui.input("Nota (qué pasó)").bind_value(estado, "nota").props("outlined").classes(
            "w-full"
        ).mark("nota")
        if any(d in p["siguientes"] for d in ESTADOS_CON_MOTIVO):
            ui.input("Motivo si se cierra (opcional)").bind_value(estado, "motivo").props(
                "outlined"
            ).classes("w-full").mark("motivo")
        with ui.row().classes("gap-2"):
            for destino in p["siguientes"]:
                secundario = destino in ESTADOS_SECUNDARIOS
                ui.button(
                    f"→ {ESTADOS.get(destino, destino)}",
                    on_click=lambda _, d=destino: mover(d),
                ).classes("ao-btn" if secundario else "ao-btn ao-btn-primary").props(
                    "outline" if secundario else ""
                ).mark(f"a-{destino}")
            ui.button("Anotar", icon="edit_note", on_click=anotar).classes("ao-btn").props(
                "outline"
            ).mark("anotar")
        if p["cerrada"]:
            ui.label("Postulación cerrada: aún puedes anotar.").classes("ao-mute")
        ui.label("ApplyOps no postula por ti: el clic final es tuyo.").classes("ao-mute")

    with ui.card().classes("ao-card w-full q-pa-lg").mark("historial"):
        ui.label("Historial").classes("ao-titulo text-h6")
        if not p["historial"]:
            ui.label("Sin movimientos todavía.").classes("ao-mute")
        for e in p["historial"]:
            fecha = e["momento"][:10]
            if e["desde"] == e["hacia"]:
                texto = f"{fecha} · Nota · {e['nota']}"
            else:
                texto = (
                    f"{fecha} · {ESTADOS.get(e['desde'], e['desde'])} → "
                    f"{ESTADOS.get(e['hacia'], e['hacia'])}"
                    + (f" · {e['nota']}" if e["nota"] else "")
                )
            ui.label(texto).classes("ao-dim")

    await tarjeta_documentos(cliente, id)

    with ui.dialog() as dialogo, ui.card().classes("q-pa-lg"):
        ui.label("¿Borrar esta postulación, su historial y sus documentos?").classes("text-h6")
        ui.label("Es un borrado real; la oferta de la bandeja no se toca.").classes("ao-dim")
        with ui.row().classes("gap-2"):
            ui.button("Borrar", icon="delete", on_click=borrar).props("color=negative").mark(
                "confirmar-borrado"
            )
            ui.button("Cancelar", on_click=dialogo.close).props("flat")
    with ui.row().classes("gap-2"):
        ui.button(
            "Volver a postulaciones", icon="arrow_back",
            on_click=lambda: ui.navigate.to("/postulaciones"),
        ).classes("ao-btn").props("flat")  # fmt: skip
        ui.button("Borrar postulación", icon="delete", on_click=dialogo.open).classes(
            "ao-btn"
        ).props("flat").mark("borrar-postulacion")
