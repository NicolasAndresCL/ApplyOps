"""Recorridos de la bandeja «Licitaciones» en la UI, con la API real sobre fakes.

Mercado Público queda sin ticket (fuente no configurada) y Get on Board freelance aporta un
encargo y uno descartado. Cada espera con `should_see(marker=...)` precede al clic: la vista carga
sus datos después del primer render.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-02
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
from nicegui import ui
from nicegui.testing import User
from nicegui.testing.user_simulation import user_simulation

from applyops.adapters.inbound.ui.cliente import ClienteApi
from applyops.adapters.inbound.ui.temas import AssetsTema
from applyops.adapters.inbound.ui.vistas import NAV, construir_raiz
from applyops.adapters.inbound.ui.vistas_licitaciones import (
    ATRIBUCION,
    fila_licitacion,
    texto_monto_externo,
    texto_plazo,
)
from applyops.main import crear_app
from tests.fakes import (
    FuenteOportunidadesCaida,
    FuenteOportunidadesFalsa,
    RepoEnMemoria,
    contenedor_de_prueba,
    una_externa,
)

CLAVE = "mercadopublico:1000-1-LE26"


def _gob(**cambios: object):  # type: ignore[no-untyped-def]
    base: dict[str, object] = {
        "fuente": "getonboard_freelance",
        "id_externo": "g1",
        "titulo": "Encargo API en Python",
        "comprador": "Lisit",
        "tipo": "freelance",
        "monto": None,
        "moneda": None,
        "region": None,
        "unidad": None,
        "cierra_en": None,
        "url": "https://www.getonbrd.com/jobs/g1",
    }
    return una_externa(**{**base, **cambios})


@pytest.fixture
async def usuario(tmp_path: Path) -> AsyncIterator[User]:
    fuentes = [
        FuenteOportunidadesFalsa("mercadopublico", [una_externa()], configurada=False),
        FuenteOportunidadesFalsa(
            "getonboard_freelance", [_gob(), _gob(id_externo="g2", titulo="Obras civiles")]
        ),
    ]
    api = crear_app(contenedor_de_prueba(RepoEnMemoria(), fuentes_oportunidades=fuentes))
    cliente = ClienteApi("http://api", transporte=httpx.ASGITransport(app=api))
    async with user_simulation(
        root=construir_raiz(cliente, AssetsTema(tmp_path / "sin-assets"))
    ) as user:
        yield user
    await cliente.cerrar()


@pytest.fixture
async def usuario_con_mp_configurada(tmp_path: Path) -> AsyncIterator[User]:
    fuentes = [
        FuenteOportunidadesFalsa("mercadopublico", [una_externa()]),
        FuenteOportunidadesCaida("getonboard_freelance", "HTTP 503 tras 3 intentos"),
    ]
    api = crear_app(contenedor_de_prueba(RepoEnMemoria(), fuentes_oportunidades=fuentes))
    cliente = ClienteApi("http://api", transporte=httpx.ASGITransport(app=api))
    async with user_simulation(
        root=construir_raiz(cliente, AssetsTema(tmp_path / "sin-assets"))
    ) as user:
        yield user
    await cliente.cerrar()


def test_helpers_de_texto() -> None:
    assert texto_monto_externo(None, "CLP") == "—"
    assert texto_monto_externo(8_000_000.0, "CLP") == "CLP 8.000.000"
    assert texto_monto_externo(1500.5, "CLF") == "CLF 1.500,50"
    assert texto_monto_externo(2500.0, None) == "2.500"
    assert texto_plazo(None) == "Sin fecha de cierre"
    assert texto_plazo(0) == "Cierra hoy"
    assert texto_plazo(1) == "Cierra mañana"
    assert texto_plazo(10) == "Cierra en 10 días"
    assert texto_plazo(-1) == "Cerró ayer"
    assert texto_plazo(-4) == "Cerró hace 4 días"


def test_fila_licitacion() -> None:
    fila = fila_licitacion(
        {
            "clave": CLAVE,
            "puntaje": 82,
            "titulo": "T",
            "comprador": "C",
            "monto": 1_000_000.0,
            "moneda": "CLP",
            "dias_al_cierre": 3,
            "fuente": "mercadopublico",
            "descarte": None,
            "oportunidad_embudo_id": "op1",
            "vencida": False,
        }
    )
    assert (fila["monto"], fila["cierre"], fila["fuente"]) == (
        "CLP 1.000.000",
        "Cierra en 3 días",
        "Mercado Público",
    )
    assert fila["en_embudo"] is True
    assert fila["tramo"]


def test_el_menu_tiene_licitaciones_antes_del_embudo() -> None:
    rutas = [n[0] for n in NAV]
    assert "/licitaciones" in rutas
    assert rutas.index("/licitaciones") < rutas.index("/embudo")


async def test_bandeja_vacia_avisa_que_mercadopublico_no_esta_configurado(usuario: User) -> None:
    await usuario.open("/licitaciones")
    await usuario.should_see(marker="licitaciones-vacia")
    await usuario.should_see(marker="aviso-mercadopublico")
    await usuario.should_see("MERCADOPUBLICO_TICKET")
    await usuario.should_see("Mercado Público: no configurada")
    await usuario.should_see(ATRIBUCION)


async def test_recolectar_llena_la_bandeja_y_oculta_la_descartada(usuario: User) -> None:
    await usuario.open("/licitaciones")
    await usuario.should_see(marker="recolectar-licitaciones")
    usuario.find(marker="recolectar-licitaciones").click()
    await usuario.should_see(marker="tabla-licitaciones")
    await usuario.should_see("1 oportunidades")
    await usuario.should_see("Get on Board (freelance): Al día, 2 encontradas")
    tabla = next(iter(usuario.find(marker="tabla-licitaciones").elements))
    assert isinstance(tabla, ui.table)
    assert [r["titulo"] for r in tabla.rows] == ["Encargo API en Python"]
    assert tabla.rows[0]["monto"] == "—"
    assert tabla.rows[0]["cierre"] == "Sin fecha de cierre"


async def test_filtros_de_la_bandeja(usuario: User) -> None:
    await usuario.open("/licitaciones")
    await usuario.should_see(marker="recolectar-licitaciones")
    usuario.find(marker="recolectar-licitaciones").click()
    await usuario.should_see(marker="tabla-licitaciones")

    switch = next(iter(usuario.find(marker="ver-descartadas-licitaciones").elements))
    assert isinstance(switch, ui.switch)
    switch.value = True
    await usuario.should_see("2 oportunidades")
    switch.value = False

    fuente = next(iter(usuario.find(marker="filtro-fuente").elements))
    assert isinstance(fuente, ui.select)
    fuente.value = "mercadopublico"
    await usuario.should_see(marker="sin-coincidencias")
    fuente.value = ""
    await usuario.should_see(marker="tabla-licitaciones")

    minimo = next(iter(usuario.find(marker="min-puntaje-licitaciones").elements))
    assert isinstance(minimo, ui.slider)
    minimo.value = 100
    await usuario.should_see(marker="sin-coincidencias")


async def test_detalle_con_desglose_y_llevar_al_embudo(usuario: User) -> None:
    await usuario.open("/licitaciones")
    await usuario.should_see(marker="recolectar-licitaciones")
    usuario.find(marker="recolectar-licitaciones").click()
    await usuario.should_see(marker="tabla-licitaciones")

    await usuario.open("/licitaciones/getonboard_freelance:g1")
    await usuario.should_see(marker="llevar-embudo")
    await usuario.should_see("Encargo API en Python")
    await usuario.should_see("ApplyOps no contacta a nadie")
    await usuario.should_see(marker="abrir-portal")
    await usuario.should_see(marker="desglose")

    usuario.find(marker="llevar-embudo").click()
    await usuario.should_see("Llevada al embudo")
    await usuario.should_see(marker="ver-en-embudo")
    await usuario.should_not_see(marker="llevar-embudo")

    await usuario.open("/embudo")
    await usuario.should_see("Encargo API en Python")


async def test_detalle_inexistente(usuario: User) -> None:
    await usuario.open("/licitaciones/mercadopublico:no-existe")
    await usuario.should_see("Volver a licitaciones")


async def test_detalle_de_mercadopublico_lleva_la_atribucion(
    usuario_con_mp_configurada: User,
) -> None:
    usuario = usuario_con_mp_configurada
    await usuario.open("/licitaciones")
    await usuario.should_see(marker="recolectar-licitaciones")
    await usuario.should_not_see(marker="aviso-mercadopublico")
    usuario.find(marker="recolectar-licitaciones").click()
    await usuario.should_see(marker="tabla-licitaciones")
    await usuario.should_see("Con error")
    await usuario.open(f"/licitaciones/{CLAVE}")
    await usuario.should_see(marker="llevar-embudo")
    await usuario.should_see(ATRIBUCION)
    await usuario.should_see("Dirección de Tecnología")


async def test_licitaciones_sin_api(usuario_sin_api: User) -> None:
    await usuario_sin_api.open("/licitaciones")
    await usuario_sin_api.should_see("No se pudo hablar con la API")
