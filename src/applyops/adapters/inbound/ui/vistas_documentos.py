"""Tarjeta «CV y carta» del detalle de una postulación (hito 3, 0.9.0).

Genera una versión del CV y la carta adaptadas a la oferta, lista las versiones anteriores y
baja los PDF. Solo habla HTTP con la API (`ClienteApi`): qué hechos se muestran, qué redacta
Claude y qué valida lo decide el backend. Ningún botón envía ni postula (ADR 0001): el PDF
se descarga y el clic final es humano.

Detalles que importan:
- El botón se deshabilita y muestra spinner mientras genera (con Claude puede tardar; el
  cliente espera hasta 2 minutos) para que un doble clic no genere dos versiones.
- El estado del redactor sale de la API: «Claude (modelo)» o «plantilla (sin
  ANTHROPIC_API_KEY)». Si falta `perfil/perfil.yaml` se muestra el mensaje de la API (409)
  sin romper la vista del resto de la postulación.
- Todo se repinta limpiando el contenedor (`pintar()`), y el aviso del resultado vive en un
  dict para sobrevivir a ese repintado. No se lee `app.storage` después de un `await`.
- Los PDF se piden a la API y se entregan con `ui.download.content` (NiceGUI 4.1).

Refactor: Nicolás Cano Leal / Fecha: 2026-12-01
"""

from __future__ import annotations

from typing import Any

from nicegui import ui

from applyops.adapters.inbound.ui.cliente import ApiNoDisponibleError, ApiRechazoError, ClienteApi
from applyops.adapters.inbound.ui.comunes import fecha_hora_local, pildora

IDIOMAS_DOCUMENTOS = {"": "Automático", "es": "Español", "en": "Inglés"}
NOMBRE_IDIOMA = {"es": "Español", "en": "Inglés"}
NOMBRE_ORIGEN = {"claude": "Claude", "plantilla": "Plantilla"}
TIPO_PDF = "application/pdf"


def texto_redactor(estado: dict[str, Any]) -> str:
    """«Redacción: Claude (modelo)» o «Redacción: plantilla (sin ANTHROPIC_API_KEY)»."""
    if estado["redactor"] == "claude":
        return f"Redacción: Claude ({estado['modelo']})"
    return "Redacción: plantilla (sin ANTHROPIC_API_KEY)"


def texto_aviso(documento: dict[str, Any]) -> str:
    """El aviso tras generar: con qué se redactó y, si fue plantilla, por qué."""
    if documento["origen"] == "claude":
        return "Generado con Claude"
    return f"Generado con plantilla: {documento['motivo_respaldo']}"


async def tarjeta_documentos(cliente: ClienteApi, postulacion_id: str) -> None:
    """Dibuja la tarjeta y se repinta sola al generar; no repinta el resto del detalle."""
    estado: dict[str, Any] = {"idioma": "", "aviso": None, "error": None}
    with ui.card().classes("ao-card w-full q-pa-lg gap-2").mark("documentos"):
        ui.label("CV y carta").classes("ao-titulo text-h6")
        caja = ui.column().classes("w-full gap-2")

    async def bajar(documento_id: str, tipo: str) -> None:
        try:
            contenido, nombre = await cliente.descargar_pdf(documento_id, tipo)
        except ApiRechazoError as error:
            ui.notify(error.mensaje, type="warning")
            return
        except ApiNoDisponibleError as error:
            ui.notify(str(error), type="negative")
            return
        ui.download.content(contenido, nombre, TIPO_PDF)

    async def pintar() -> None:
        try:
            redactor = await cliente.estado_redactor()
            versiones = await cliente.listar_documentos(postulacion_id)
        except (ApiRechazoError, ApiNoDisponibleError) as error:
            caja.clear()
            with caja:
                ui.label(str(error)).classes("text-warning").mark("documentos-sin-api")
                ui.button("Reintentar", icon="refresh", on_click=pintar).classes("ao-btn")
            return

        async def generar() -> None:
            boton.disable()
            boton.props("loading")
            try:
                documento = await cliente.generar_documentos(
                    postulacion_id, idioma=estado["idioma"] or None
                )
            except ApiRechazoError as error:
                estado["error"], estado["aviso"] = error.mensaje, None
            except ApiNoDisponibleError as error:
                estado["error"], estado["aviso"] = str(error), None
            else:
                estado["error"], estado["aviso"] = None, texto_aviso(documento)
                ui.notify(estado["aviso"], type="positive")
            await pintar()

        caja.clear()
        with caja:
            ui.label(texto_redactor(redactor)).classes("ao-dim").mark("estado-redactor")
            if not redactor["perfil_configurado"] and redactor["problema"]:
                ui.label(redactor["problema"]).classes("text-warning").mark("perfil-no-configurado")
            with ui.row().classes("items-center gap-3"):
                ui.select(
                    IDIOMAS_DOCUMENTOS,
                    value=estado["idioma"],
                    label="Idioma",
                    on_change=lambda e: estado.update(idioma=e.value or ""),
                ).props("outlined dense options-dense").style("width:150px").mark(
                    "idioma-documentos"
                )
                boton = (
                    ui.button("Generar CV y carta", icon="description", on_click=generar)
                    .classes("ao-btn ao-btn-primary")
                    .mark("generar-documentos")
                )
            if estado["error"]:
                ui.label(estado["error"]).classes("text-warning").mark("error-documentos")
            if estado["aviso"]:
                ui.label(estado["aviso"]).classes("text-positive").mark("aviso-documentos")
            if not versiones:
                ui.label("Aún no hay versiones generadas para esta postulación.").classes("ao-mute")
            for d in versiones:
                _version(d, bajar)
            ui.label("ApplyOps no envía nada: descarga los PDF y postula tú en el portal.").classes(
                "ao-mute"
            )

    await pintar()


def _version(d: dict[str, Any], bajar: Any) -> None:
    """Una versión generada: fecha, idioma, origen, su texto y los botones de descarga."""
    contenido = d["contenido"]
    with ui.card().classes("ao-card w-full q-pa-md gap-1").mark(f"doc-{d['id']}"):
        with ui.row().classes("items-center gap-2"):
            ui.label(fecha_hora_local(d["creado_en"])).classes("text-weight-medium")
            pildora(NOMBRE_IDIOMA.get(d["idioma"], d["idioma"]), "translate")
            origen = NOMBRE_ORIGEN.get(d["origen"], d["origen"])
            pildora(f"{origen} ({d['modelo']})" if d["modelo"] else origen, "smart_toy")
        if d["motivo_respaldo"]:
            ui.label(d["motivo_respaldo"]).classes("ao-mute text-caption")
        with ui.expansion("Ver resumen y carta", icon="article").classes("w-full"):
            ui.label(contenido["resumen"]).classes("ao-dim")
            for parrafo in contenido["carta"]["parrafos"]:
                ui.label(parrafo)
        with ui.row().classes("gap-2"):
            ui.button(
                "Bajar CV", icon="download", on_click=lambda _, i=d["id"]: bajar(i, "cv")
            ).classes("ao-btn").props("outline").mark(f"bajar-cv-{d['id']}")
            ui.button(
                "Bajar carta", icon="download", on_click=lambda _, i=d["id"]: bajar(i, "carta")
            ).classes("ao-btn").props("outline").mark(f"bajar-carta-{d['id']}")
