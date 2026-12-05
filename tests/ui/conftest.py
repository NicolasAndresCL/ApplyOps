"""Fixtures de la UI: NiceGUI simulado hablando con la API REAL montada sobre fakes.

El `ClienteApi` de la UI usa `httpx.ASGITransport` contra la app FastAPI de
ApplyOps (con repositorio y fuentes en memoria): se prueba el contrato
UI → HTTP → API completo, sin red ni servidor. `usuario_con_servicios` arranca con un
escenario del módulo Servicios ya sembrado (contratos, oportunidades ganadas y una en
propuesta) para las vistas de contratos y el panel.

`should_see` espera hasta ~3 s (30 reintentos de 0,1 s) en vez de los 0,3 s de NiceGUI: tras un
clic, la vista se repinta después de una llamada a la API, y con la máquina ocupada eso pasaba de
0,3 s (`test_cerrar_con_motivo_y_seguir_anotando` fallaba ~2 de 5 con builds de Docker en paralelo;
el volcado de la falla ya mostraba el texto esperado). Solo alarga las esperas que iban a fallar.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-05
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from nicegui.testing import User
from nicegui.testing.user_simulation import user_simulation

from applyops.adapters.inbound.ui.cliente import ClienteApi
from applyops.adapters.inbound.ui.temas import AssetsTema
from applyops.adapters.inbound.ui.vistas import construir_raiz
from applyops.domain.servicios.contratos import Contrato
from applyops.domain.servicios.cotizacion import SeleccionCotizacion
from applyops.domain.servicios.embudo import Canal, Etapa, Oportunidad, Prospecto
from applyops.main import crear_app
from tests.fakes import (
    AHORA,
    FuenteFalsa,
    RepoContratosEnMemoria,
    RepoEmbudoEnMemoria,
    RepoEnMemoria,
    contenedor_de_prueba,
    un_catalogo,
    una_oferta,
)

# 30 × 0,1 s: margen para el repintado tras una llamada a la API en una máquina cargada.
REINTENTOS_SHOULD_SEE = 30


@pytest.fixture(autouse=True)
def _esperas_tolerantes_a_carga(monkeypatch: pytest.MonkeyPatch) -> None:
    original = User.should_see

    async def should_see(
        self: User, target: Any = None, *, retries: int = REINTENTOS_SHOULD_SEE, **filtros: Any
    ) -> None:
        await original(self, target, retries=retries, **filtros)

    monkeypatch.setattr(User, "should_see", should_see)


@pytest.fixture
def repo() -> RepoEnMemoria:
    return RepoEnMemoria()


@pytest.fixture
def fuente() -> FuenteFalsa:
    return FuenteFalsa(
        "falsa",
        {
            "python": [
                una_oferta(),
                una_oferta(id_externo="2", titulo="Ventas Python"),  # descartada
                una_oferta(id_externo="3", titulo="Diseñador de producto", descripcion="Figma",
                           sueldo_min_usd=None, sueldo_max_usd=None),
            ]
        },
    )  # fmt: skip


@pytest.fixture
async def usuario(repo: RepoEnMemoria, fuente: FuenteFalsa, tmp_path: Path) -> AsyncIterator[User]:
    api = crear_app(contenedor_de_prueba(repo, [fuente]))
    cliente = ClienteApi("http://api", transporte=httpx.ASGITransport(app=api))
    raiz = construir_raiz(cliente, AssetsTema(tmp_path / "sin-assets"))
    async with user_simulation(root=raiz) as user:
        yield user
    await cliente.cerrar()


def _sembrar_oportunidad(
    repo: RepoEmbudoEnMemoria,
    clave: str,
    empresa: str,
    etapa: Etapa,
    monto: int | None = None,
    plan: str | None = None,
) -> None:
    """Prospecto y oportunidad (`o-<clave>`) que recorrieron el embudo ESTA semana."""
    repo.guardar_prospecto(
        Prospecto(id=f"p-{clave}", empresa=empresa, canal=Canal.OTRO, creado_en=AHORA)
    )
    oportunidad = Oportunidad(
        id=f"o-{clave}",
        prospecto_id=f"p-{clave}",
        titulo=f"App de {empresa}",
        creada_en=AHORA,
        actualizada_en=AHORA,
        monto_estimado_usd=monto,
        seleccion=SeleccionCotizacion("mvp", plan=plan) if plan else None,
    )
    camino = [Etapa.CONTACTADO, Etapa.PROPUESTA, Etapa.GANADO]
    for i, paso in enumerate(camino[: camino.index(etapa) + 1]):
        oportunidad = oportunidad.avanzar(paso, AHORA - timedelta(hours=len(camino) - i))
    repo.guardar_oportunidad(oportunidad)


def _sembrar_contrato(
    repo: RepoContratosEnMemoria,
    clave: str,
    empresa: str,
    plan: str,
    inicio: date,
    horas: float,
    dia_horas: date,
) -> None:
    contrato = Contrato.firmar(
        id=f"c-{clave}",
        oportunidad_id=f"o-{clave}",
        prospecto_id=f"p-{clave}",
        empresa=empresa,
        plan=un_catalogo().buscar_plan(plan),
        inicio=inicio,
        momento=AHORA,
    )
    repo.guardar(contrato.registrar_horas(dia_horas, horas, "", AHORA))


@pytest.fixture
async def usuario_con_servicios(tmp_path: Path) -> AsyncIterator[User]:
    """Hoy es el miércoles 25-nov-2026. Contratos: Acme (Estándar, 5 h de 4: excedidas, USD 60/h)
    y Beta (Pro, 13 h de 8: excedidas y a USD 38,5/h, bajo el mínimo). Ganadas sin contrato:
    Gamma (cotizó plan Básico) y Delta (sin plan). Epsilon sigue en propuesta."""
    embudo = RepoEmbudoEnMemoria()
    _sembrar_oportunidad(embudo, "acme", "Acme", Etapa.GANADO, 1500, "estandar")
    _sembrar_oportunidad(embudo, "beta", "Beta", Etapa.GANADO, 2000, "pro")
    _sembrar_oportunidad(embudo, "gamma", "Gamma", Etapa.GANADO, 1000, "basico")
    _sembrar_oportunidad(embudo, "delta", "Delta", Etapa.GANADO)
    _sembrar_oportunidad(embudo, "eps", "Epsilon", Etapa.PROPUESTA, 3000, "basico")
    contratos = RepoContratosEnMemoria()
    _sembrar_contrato(
        contratos, "acme", "Acme", "estandar", date(2026, 11, 24), 5, date(2026, 11, 24)
    )
    _sembrar_contrato(contratos, "beta", "Beta", "pro", date(2026, 10, 1), 13, date(2026, 11, 12))
    api = crear_app(
        contenedor_de_prueba(RepoEnMemoria(), repo_embudo=embudo, repo_contratos=contratos)
    )
    cliente = ClienteApi("http://api", transporte=httpx.ASGITransport(app=api))
    async with user_simulation(
        root=construir_raiz(cliente, AssetsTema(tmp_path / "sin-assets"))
    ) as user:
        yield user
    await cliente.cerrar()


@pytest.fixture
async def usuario_sin_api(tmp_path: Path) -> AsyncIterator[User]:
    """La API no responde: toda llamada falla con error de conexión."""

    def caida(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("conexión rechazada", request=request)

    cliente = ClienteApi("http://api", transporte=httpx.MockTransport(caida))
    async with user_simulation(root=construir_raiz(cliente, AssetsTema(tmp_path))) as user:
        yield user
    await cliente.cerrar()
