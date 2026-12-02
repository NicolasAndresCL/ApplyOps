"""UI de las fuentes (0.11.0): «También en», «Vía <fuente>» y la tarjeta «Fuentes» de Ajustes.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-02
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from nicegui import ui
from nicegui.testing import User
from nicegui.testing.user_simulation import user_simulation

from applyops.adapters.inbound.ui.cliente import ClienteApi
from applyops.adapters.inbound.ui.comunes import nombre_fuente, texto_tambien_en
from applyops.adapters.inbound.ui.temas import AssetsTema
from applyops.adapters.inbound.ui.vistas import construir_raiz, lineas_fuente
from applyops.application.recolectar import RecolectarOfertas
from applyops.main import crear_app
from tests.fakes import (
    AHORA,
    FuenteCaida,
    FuenteFalsa,
    RepoEnMemoria,
    contenedor_de_prueba,
    un_perfil,
    una_oferta,
)

URL_REMOTIVE = "https://remotive.com/remote-jobs/software-dev/backend-1"


def _fuentes() -> list[FuenteFalsa]:
    getonboard = FuenteFalsa("getonboard", {"python": [una_oferta(fuente="getonboard")]})
    remotive = FuenteFalsa(
        "remotive", {"python": [una_oferta(fuente="remotive", id_externo="r1", url=URL_REMOTIVE)]}
    )
    return [getonboard, remotive]


@pytest.fixture
async def usuario_multifuente(tmp_path: Path) -> AsyncIterator[User]:
    """Una vacante publicada en Get on Board y Remotive, más una fuente caída y otra apagada."""
    repo = RepoEnMemoria()
    recolectar = RecolectarOfertas(
        [*_fuentes(), FuenteCaida("lever")],
        repo,
        un_perfil(),
        reloj=lambda: AHORA,
        deshabilitadas=("himalayas",),
    )
    api = crear_app(contenedor_de_prueba(repo, recolectar=recolectar))
    cliente = ClienteApi("http://api", transporte=httpx.ASGITransport(app=api))
    async with user_simulation(root=construir_raiz(cliente, AssetsTema(tmp_path))) as user:
        yield user
    await cliente.cerrar()


async def _recolectar(user: User) -> None:
    await user.open("/")
    user.find(marker="recolectar").click()
    await user.should_see("nuevas")


def test_nombre_fuente_legible_y_desconocida_sin_cambios() -> None:
    assert nombre_fuente("remotive") == "Remotive"
    assert nombre_fuente("getonboard") == "Get on Board"
    assert nombre_fuente("fuente-nueva") == "fuente-nueva"


def test_texto_tambien_en_no_repite_fuentes() -> None:
    assert texto_tambien_en([]) == ""
    publicaciones = [{"fuente": "remotive"}, {"fuente": "himalayas"}, {"fuente": "remotive"}]
    assert texto_tambien_en(publicaciones) == "También en: Remotive, Himalayas"


def _fuente(**cambios: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "nombre": "remotive",
        "habilitada": True,
        "ultima_recoleccion": None,
        "circuito": {"estado": "cerrado", "hasta": None, "fallos_seguidos": 0},
    }
    return base | cambios


def test_lineas_de_una_fuente_apagada_o_sin_recolectar() -> None:
    assert lineas_fuente(_fuente(habilitada=False)) == ["Remotive: deshabilitada"]
    assert lineas_fuente(_fuente()) == [
        "Remotive: habilitada",
        "aún sin recolectar en este proceso · circuito cerrado",
    ]


def test_lineas_de_una_fuente_con_error_y_circuito_abierto() -> None:
    ultima = {
        "encontradas": 4,
        "nuevas": 1,
        "vencidas": 0,
        "error": "«python»: HTTP 503",
        "en": "2026-11-25T15:00:00Z",
    }
    circuito = {"estado": "abierto", "hasta": "2026-11-25T15:30:00Z", "fallos_seguidos": 3}
    principal, detalle = lineas_fuente(_fuente(ultima_recoleccion=ultima, circuito=circuito))
    assert principal == "Remotive: habilitada"
    assert "4 encontradas, 1 nuevas" in detalle
    assert "error: «python»: HTTP 503" in detalle
    assert "circuito abierto hasta" in detalle


async def test_la_bandeja_muestra_una_fila_con_la_pildora_tambien_en(
    usuario_multifuente: User,
) -> None:
    await _recolectar(usuario_multifuente)
    tabla = next(iter(usuario_multifuente.find(marker="tabla-ofertas").elements))
    assert isinstance(tabla, ui.table)
    assert len(tabla.rows) == 1
    assert tabla.rows[0]["tambien_en"] in {"También en: Remotive", "También en: Get on Board"}


async def test_el_detalle_nombra_la_fuente_y_lista_donde_mas_esta_publicada(
    usuario_multifuente: User,
) -> None:
    await _recolectar(usuario_multifuente)
    await usuario_multifuente.open("/oferta/remotive:r1")
    await usuario_multifuente.should_see(marker="pildora-fuente")
    await usuario_multifuente.should_see("Vía Remotive")
    enlace = next(iter(usuario_multifuente.find(marker="via-fuente").elements))
    assert isinstance(enlace, ui.link)
    assert enlace.props["href"] == URL_REMOTIVE
    await usuario_multifuente.should_see("También publicada en")
    await usuario_multifuente.should_see(marker="tambien-getonboard:1")


async def test_el_detalle_de_una_fuente_sin_atribucion_no_dice_via(
    usuario_multifuente: User,
) -> None:
    await _recolectar(usuario_multifuente)
    await usuario_multifuente.open("/oferta/getonboard:1")
    await usuario_multifuente.should_see("Get on Board")
    await usuario_multifuente.should_not_see(marker="via-fuente")
    await usuario_multifuente.should_see(marker="tambien-remotive:r1")


async def test_ajustes_lista_las_fuentes_con_su_estado(usuario_multifuente: User) -> None:
    await _recolectar(usuario_multifuente)
    for _ in range(4):  # el circuito de Lever se abre al 3.er ciclo caído
        await usuario_multifuente.open("/")
        usuario_multifuente.find(marker="recolectar").click()
        await usuario_multifuente.should_see("nuevas")
    await usuario_multifuente.open("/ajustes")
    await usuario_multifuente.should_see(marker="estado-fuentes")
    await usuario_multifuente.should_see("Get on Board: habilitada")
    await usuario_multifuente.should_see("Remotive: habilitada")
    await usuario_multifuente.should_see("Himalayas: deshabilitada")
    await usuario_multifuente.should_see("circuito abierto hasta")


async def test_ajustes_avisa_si_no_puede_leer_las_fuentes(tmp_path: Path) -> None:
    class ClienteSinFuentes(ClienteApi):
        async def listar_fuentes(self) -> list[dict[str, Any]]:
            return await super()._pedir("GET", "/no-existe")  # type: ignore[no-any-return]

    api = crear_app(contenedor_de_prueba(RepoEnMemoria()))
    cliente = ClienteSinFuentes("http://api", transporte=httpx.ASGITransport(app=api))
    async with user_simulation(root=construir_raiz(cliente, AssetsTema(tmp_path))) as usuario:
        await usuario.open("/ajustes")
        await usuario.should_see("No se pudo leer el estado de las fuentes")
        await usuario.should_see("Estado del servicio")
    await cliente.cerrar()
