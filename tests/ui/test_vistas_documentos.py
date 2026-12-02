"""Tarjeta «CV y carta» del detalle de una postulación, con la API REAL montada sobre fakes.

Congela: el estado del redactor, el aviso con o sin Claude, el botón que se deshabilita mientras
genera (un doble clic no puede crear dos versiones), el mensaje del 409 cuando falta el perfil
sin romper el resto de la página y la descarga de los PDF.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-01
"""

from __future__ import annotations

import asyncio
import threading
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import pytest
from nicegui import ui
from nicegui.testing import User
from nicegui.testing.user_simulation import user_simulation

from applyops.adapters.inbound.api.contenedor import Contenedor
from applyops.adapters.inbound.ui.cliente import ClienteApi
from applyops.adapters.inbound.ui.temas import AssetsTema
from applyops.adapters.inbound.ui.vistas import construir_raiz
from applyops.adapters.inbound.ui.vistas_documentos import texto_aviso, texto_redactor
from applyops.domain.cv import Redaccion
from applyops.domain.errores import PerfilCvNoConfiguradoError
from applyops.domain.postulaciones import Postulacion
from applyops.main import crear_app
from tests.fakes import (
    AHORA,
    FuentePerfilCvFalsa,
    RedactorFalso,
    RepoDocumentosEnMemoria,
    RepoEnMemoria,
    RepoPostulacionesEnMemoria,
    contenedor_de_prueba,
    una_puntuada,
)

CLAUDE_OK = Redaccion(
    "Resumen escrito por Claude.", ("Uno.", "Dos con FastAPI.", "Tres."), ("a1", "a2")
)
SIN_PERFIL = PerfilCvNoConfiguradoError("perfil/perfil.yaml")


class TransporteFallable(httpx.AsyncBaseTransport):
    """Delega en la API real, salvo las rutas («MÉTODO /ruta», por prefijo) que se hacen fallar."""

    def __init__(self, api: httpx.AsyncBaseTransport) -> None:
        self._api = api
        self.fallar: set[str] = set()

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if any(f"{request.method} {request.url.path}".startswith(ruta) for ruta in self.fallar):
            raise httpx.ConnectError("sin conexión", request=request)
        return await self._api.handle_async_request(request)


class Escenario:
    """Una sesión de UI con la postulación `po1` ya creada sobre la oferta `falsa:1`."""

    def __init__(self, usuario: User, contenedor: Contenedor, documentos: RepoDocumentosEnMemoria):
        self.usuario = usuario
        self.contenedor = contenedor
        self.documentos = documentos
        self.transporte: TransporteFallable


@asynccontextmanager
async def _sesion(tmp_path: Path, **kwargs: object) -> AsyncIterator[Escenario]:
    repo = RepoEnMemoria()
    repo.guardar([una_puntuada()])
    postulaciones = RepoPostulacionesEnMemoria()
    postulaciones.guardar(
        Postulacion(
            id="po1",
            oferta_clave="falsa:1",
            titulo="Backend Developer Python",
            empresa="ACME",
            url="https://ejemplo.cl/ofertas/1",
            creada_en=AHORA,
            actualizada_en=AHORA,
        )
    )
    documentos = RepoDocumentosEnMemoria()
    contenedor = contenedor_de_prueba(
        repo, repo_postulaciones=postulaciones, repo_documentos=documentos, **kwargs
    )
    transporte = TransporteFallable(httpx.ASGITransport(app=crear_app(contenedor)))
    cliente = ClienteApi("http://api", transporte=transporte)
    async with user_simulation(
        root=construir_raiz(cliente, AssetsTema(tmp_path / "sin-assets"))
    ) as usuario:
        escenario = Escenario(usuario, contenedor, documentos)
        escenario.transporte = transporte
        yield escenario
    await cliente.cerrar()


def _elemento(usuario: User, marcador: str) -> ui.element:
    return next(iter(usuario.find(marker=marcador).elements))


# --- Helpers ---------------------------------------------------------------------------------


def test_textos_del_estado_y_del_aviso() -> None:
    assert texto_redactor({"redactor": "claude", "modelo": "claude-opus-5-5"}) == (
        "Redacción: Claude (claude-opus-5-5)"
    )
    assert texto_redactor({"redactor": "plantilla", "modelo": None}) == (
        "Redacción: plantilla (sin ANTHROPIC_API_KEY)"
    )
    assert texto_aviso({"origen": "claude", "motivo_respaldo": None}) == "Generado con Claude"
    assert texto_aviso({"origen": "plantilla", "motivo_respaldo": "timeout"}) == (
        "Generado con plantilla: timeout"
    )


# --- Recorridos ------------------------------------------------------------------------------


async def test_la_tarjeta_muestra_el_estado_del_redactor_y_que_no_hay_versiones(
    tmp_path: Path,
) -> None:
    async with _sesion(tmp_path) as e:
        await e.usuario.open("/postulacion/po1")
        await e.usuario.should_see(marker="documentos")
        await e.usuario.should_see("Redacción: plantilla (sin ANTHROPIC_API_KEY)")
        await e.usuario.should_see("Aún no hay versiones generadas")
        await e.usuario.should_see(marker="generar-documentos")
        await e.usuario.should_see("ApplyOps no envía nada")


async def test_generar_con_plantilla_avisa_el_motivo_y_lista_la_version(tmp_path: Path) -> None:
    async with _sesion(tmp_path) as e:
        await e.usuario.open("/postulacion/po1")
        await e.usuario.should_see(marker="generar-documentos")
        e.usuario.find(marker="generar-documentos").click()
        await e.usuario.should_see(marker="doc-doc1")
        await e.usuario.should_see(
            "Generado con plantilla: Claude no está configurado (sin ANTHROPIC_API_KEY)"
        )
        await e.usuario.should_see(marker="bajar-cv-doc1")
        await e.usuario.should_see(marker="bajar-carta-doc1")
        await e.usuario.should_see("Plantilla")
        assert [d.id for d in e.documentos.filas.values()] == ["doc1"]


async def test_con_claude_muestra_el_modelo_el_aviso_y_el_texto_redactado(tmp_path: Path) -> None:
    redactor = RedactorFalso(CLAUDE_OK, modelo="claude-opus-5-5")
    async with _sesion(tmp_path, redactor=redactor) as e:
        await e.usuario.open("/postulacion/po1")
        await e.usuario.should_see("Redacción: Claude (claude-opus-5-5)")
        e.usuario.find(marker="generar-documentos").click()
        await e.usuario.should_see("Generado con Claude")
        await e.usuario.should_see("Resumen escrito por Claude.")
        await e.usuario.should_see("Dos con FastAPI.")
        await e.usuario.should_see("Claude (claude-opus-5-5)")


async def test_si_claude_falla_el_aviso_dice_por_que_se_uso_la_plantilla(tmp_path: Path) -> None:
    async with _sesion(tmp_path, redactor=RedactorFalso(motivo_error="timeout")) as e:
        await e.usuario.open("/postulacion/po1")
        await e.usuario.should_see(marker="generar-documentos")
        e.usuario.find(marker="generar-documentos").click()
        await e.usuario.should_see("Generado con plantilla: Claude no respondió: timeout")
        await e.usuario.should_see(marker="doc-doc1")


async def test_perfil_no_configurado_muestra_el_mensaje_sin_romper_la_pagina(
    tmp_path: Path,
) -> None:
    async with _sesion(tmp_path, fuente_perfil_cv=FuentePerfilCvFalsa(error=SIN_PERFIL)) as e:
        await e.usuario.open("/postulacion/po1")
        await e.usuario.should_see(marker="perfil-no-configurado")
        await e.usuario.should_see("perfil/perfil.example.yaml")
        e.usuario.find(marker="generar-documentos").click()
        await e.usuario.should_see(marker="error-documentos")
        await e.usuario.should_not_see(marker="aviso-documentos")
        await e.usuario.should_not_see(marker="doc-doc1")
        # El resto del detalle de la postulación sigue ahí.
        await e.usuario.should_see(marker="historial")
        await e.usuario.should_see(marker="abrir-original")
        assert e.documentos.filas == {}


async def test_el_idioma_elegido_viaja_a_la_api(tmp_path: Path) -> None:
    async with _sesion(tmp_path) as e:
        await e.usuario.open("/postulacion/po1")
        await e.usuario.should_see(marker="idioma-documentos")
        selector = _elemento(e.usuario, "idioma-documentos")
        assert isinstance(selector, ui.select)
        selector.value = "en"
        e.usuario.find(marker="generar-documentos").click()
        await e.usuario.should_see(marker="doc-doc1")
        assert e.documentos.obtener("doc1").idioma.value == "en"
        # Tras repintar, el selector recuerda la elección.
        assert _elemento(e.usuario, "idioma-documentos").value == "en"  # type: ignore[attr-defined]


async def test_idioma_automatico_no_fuerza_ninguno(tmp_path: Path) -> None:
    async with _sesion(tmp_path) as e:
        await e.usuario.open("/postulacion/po1")
        await e.usuario.should_see(marker="generar-documentos")
        e.usuario.find(marker="generar-documentos").click()
        await e.usuario.should_see(marker="doc-doc1")
        assert e.documentos.obtener("doc1").idioma.value == "es"  # la oferta es en español


async def test_las_versiones_anteriores_aparecen_al_abrir(tmp_path: Path) -> None:
    async with _sesion(tmp_path) as e:
        e.contenedor.documentos.generar("po1")
        e.contenedor.documentos.generar("po1")
        await e.usuario.open("/postulacion/po1")
        await e.usuario.should_see(marker="doc-doc1")
        await e.usuario.should_see(marker="doc-doc2")


async def test_mientras_genera_el_boton_queda_deshabilitado_y_no_se_duplica_la_version(
    tmp_path: Path,
) -> None:
    class RedactorLento(RedactorFalso):
        def __init__(self) -> None:
            super().__init__(CLAUDE_OK)
            self.liberar = threading.Event()

        def redactar(self, contexto):  # type: ignore[no-untyped-def]
            self.liberar.wait(timeout=10)
            return super().redactar(contexto)

    lento = RedactorLento()
    async with _sesion(tmp_path, redactor=lento) as e:
        await e.usuario.open("/postulacion/po1")
        await e.usuario.should_see(marker="generar-documentos")
        boton = _elemento(e.usuario, "generar-documentos")
        e.usuario.find(marker="generar-documentos").click()
        for _ in range(50):  # espera a que la llamada esté en vuelo
            if lento.contextos or not boton.enabled:
                break
            await asyncio.sleep(0.05)
        assert not boton.enabled
        assert boton.props.get("loading")
        e.usuario.find(marker="generar-documentos").click()  # el doble clic no hace nada
        lento.liberar.set()
        await e.usuario.should_see("Generado con Claude")
        assert len(e.documentos.filas) == 1
        assert _elemento(e.usuario, "generar-documentos").enabled


async def test_bajar_el_cv_y_la_carta_entrega_los_pdf_generados(tmp_path: Path) -> None:
    async with _sesion(tmp_path) as e:
        e.contenedor.documentos.generar("po1")
        await e.usuario.open("/postulacion/po1")
        await e.usuario.should_see(marker="bajar-cv-doc1")
        e.usuario.find(marker="bajar-cv-doc1").click()
        cv = await e.usuario.download.next()
        assert cv.content == b"%PDF-falso CV Ada Ejemplo es"
        e.usuario.find(marker="bajar-carta-doc1").click()
        carta = await e.usuario.download.next()
        assert carta.content == b"%PDF-falso CARTA ACME"


async def test_si_la_api_de_documentos_no_responde_la_tarjeta_ofrece_reintentar(
    tmp_path: Path,
) -> None:
    async with _sesion(tmp_path) as e:
        e.transporte.fallar = {"GET /documentos"}
        await e.usuario.open("/postulacion/po1")
        await e.usuario.should_see(marker="documentos-sin-api")
        await e.usuario.should_see("Reintentar")
        await e.usuario.should_see(marker="historial")  # el resto del detalle no se cae


async def test_si_la_api_falla_al_generar_o_al_bajar_avisa_sin_romper(tmp_path: Path) -> None:
    async with _sesion(tmp_path) as e:
        e.contenedor.documentos.generar("po1")
        await e.usuario.open("/postulacion/po1")
        await e.usuario.should_see(marker="bajar-cv-doc1")
        e.transporte.fallar = {"POST /postulaciones/po1/documentos"}
        e.usuario.find(marker="generar-documentos").click()
        await e.usuario.should_see(marker="error-documentos")
        e.transporte.fallar = {"GET /documentos/doc1/cv.pdf"}
        e.usuario.find(marker="bajar-cv-doc1").click()
        await e.usuario.should_see("No se pudo conectar con la API")
        e.transporte.fallar = set()
        e.documentos.filas.clear()  # el documento desapareció: la API responde 404
        e.usuario.find(marker="bajar-cv-doc1").click()
        await e.usuario.should_see("No existe el documento")


async def test_borrar_la_postulacion_desde_la_ui_borra_tambien_sus_documentos(
    tmp_path: Path,
) -> None:
    async with _sesion(tmp_path) as e:
        e.contenedor.documentos.generar("po1")
        await e.usuario.open("/postulacion/po1")
        await e.usuario.should_see(marker="borrar-postulacion")
        e.usuario.find(marker="borrar-postulacion").click()
        e.usuario.find(marker="confirmar-borrado").click()
        await e.usuario.should_see("Postulación borrada")
        assert e.documentos.filas == {}


async def test_descargar_pdf_sin_cabecera_usa_un_nombre_por_defecto() -> None:
    def responder(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"%PDF-x", headers={"content-type": "application/pdf"})

    cliente = ClienteApi("http://api", transporte=httpx.MockTransport(responder))
    assert await cliente.descargar_pdf("d1", "cv") == (b"%PDF-x", "cv.pdf")
    await cliente.cerrar()


@pytest.mark.parametrize("tipo", ["cv", "carta"])
async def test_descargar_pdf_toma_el_nombre_de_la_cabecera(tipo: str) -> None:
    def responder(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            content=b"%PDF-x",
            headers={"content-disposition": f'attachment; filename="{tipo}_Acme.pdf"'},
        )

    cliente = ClienteApi("http://api", transporte=httpx.MockTransport(responder))
    assert await cliente.descargar_pdf("d1", tipo) == (b"%PDF-x", f"{tipo}_Acme.pdf")
    await cliente.cerrar()
