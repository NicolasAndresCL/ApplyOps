"""Recorridos del seguimiento de postulaciones en la UI, con la API real sobre fakes.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-01
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import timedelta
from pathlib import Path

import httpx
import pytest
from nicegui import ui
from nicegui.testing import User
from nicegui.testing.user_simulation import user_simulation

from applyops.adapters.inbound.ui.cliente import ClienteApi
from applyops.adapters.inbound.ui.temas import AssetsTema
from applyops.adapters.inbound.ui.vistas import construir_raiz
from applyops.adapters.inbound.ui.vistas_postulaciones import (
    fila_resumen,
    texto_meta,
    texto_tasa,
)
from applyops.domain.postulaciones import EstadoPostulacion, Postulacion
from applyops.main import crear_app
from tests.fakes import (
    AHORA,
    RepoEnMemoria,
    RepoPostulacionesEnMemoria,
    contenedor_de_prueba,
    una_puntuada,
)

DIAS_SIN_NOVEDADES = 20


@pytest.fixture
async def usuario_con_vencida(tmp_path: Path) -> AsyncIterator[User]:
    """Una postulada hace 20 días sin novedades (toca seguimiento) y una guardada reciente."""
    antes = AHORA - timedelta(days=DIAS_SIN_NOVEDADES)
    repo_postulaciones = RepoPostulacionesEnMemoria()
    repo_postulaciones.guardar(
        Postulacion(
            id="vieja", oferta_clave="falsa:1", titulo="Backend vieja", empresa="ACME",
            url="https://ejemplo.cl/1", creada_en=antes, actualizada_en=antes,
        ).avanzar(EstadoPostulacion.POSTULADA, antes)
    )  # fmt: skip
    repo_postulaciones.guardar(
        Postulacion(
            id="nueva", oferta_clave="falsa:2", titulo="Data nueva", empresa="Beta",
            url="https://ejemplo.cl/2", creada_en=AHORA, actualizada_en=AHORA,
        )
    )  # fmt: skip
    api = crear_app(contenedor_de_prueba(RepoEnMemoria(), repo_postulaciones=repo_postulaciones))
    cliente = ClienteApi("http://api", transporte=httpx.ASGITransport(app=api))
    async with user_simulation(
        root=construir_raiz(cliente, AssetsTema(tmp_path / "sin-assets"))
    ) as user:
        yield user
    await cliente.cerrar()


def _escribir(user: User, marcador: str, valor: str) -> None:
    elemento = next(iter(user.find(marker=marcador).elements))
    assert isinstance(elemento, ui.input)
    elemento.value = valor


def test_helpers() -> None:
    assert texto_tasa(None) == "sin datos"
    assert texto_tasa(0.0) == "0 %"
    assert texto_tasa(0.5) == "50 %"
    resumen = {
        "postuladas": 3, "meta_min": 5, "meta_max": 10, "entrevistas": 1, "ofertas": 0,
        "tasa_respuesta": None, "pendientes_seguimiento": 2,
    }  # fmt: skip
    assert texto_meta(resumen) == "3 / meta 5–10"
    assert fila_resumen(resumen) == [
        ("Postuladas", "3 / meta 5–10"),
        ("Entrevistas", "1"),
        ("Ofertas", "0"),
        ("Tasa de respuesta", "sin datos"),
        ("Toca seguimiento", "2"),
    ]


async def test_lista_vacia_y_resumen(usuario: User) -> None:
    await usuario.open("/postulaciones")
    await usuario.should_see(marker="resumen-semanal")
    await usuario.should_see("sin datos")
    await usuario.should_see(marker="postulaciones-vacias")


async def test_seguir_desde_el_detalle_de_oferta_y_avanzar(
    usuario: User, repo: RepoEnMemoria
) -> None:
    repo.guardar([una_puntuada()])
    await usuario.open("/oferta/falsa:1")
    await usuario.should_see(marker="abrir-oferta")
    usuario.find(marker="seguir-postulacion").click()
    await usuario.should_see("Postulación creada")
    await usuario.should_see(marker="abrir-original")
    await usuario.should_see("Backend Developer Python")
    _escribir(usuario, "nota", "Postulé por LinkedIn")
    usuario.find(marker="a-postulada").click()
    await usuario.should_see("Ahora en «Postulada»")
    await usuario.should_see("Guardada → Postulada · Postulé por LinkedIn")
    await usuario.should_see(marker="a-entrevista")
    _escribir(usuario, "nota", "Ronda técnica el jueves")
    usuario.find(marker="anotar").click()
    await usuario.should_see("Nota anotada")
    await usuario.should_see("Nota · Ronda técnica el jueves")


async def test_cerrar_con_motivo_y_seguir_anotando(usuario: User, repo: RepoEnMemoria) -> None:
    repo.guardar([una_puntuada()])
    await usuario.open("/oferta/falsa:1")
    await usuario.should_see(marker="seguir-postulacion")
    usuario.find(marker="seguir-postulacion").click()
    await usuario.should_see("Postulación creada")
    await usuario.should_see(marker="a-retirada")
    _escribir(usuario, "motivo", "Sueldo bajo")
    usuario.find(marker="a-retirada").click()
    await usuario.should_see("Motivo: Sueldo bajo")
    await usuario.should_see("Postulación cerrada: aún puedes anotar.")
    await usuario.should_see(marker="anotar")


async def test_oferta_ya_seguida_muestra_ver_postulacion(
    usuario: User, repo: RepoEnMemoria
) -> None:
    repo.guardar([una_puntuada()])
    await usuario.open("/oferta/falsa:1")
    await usuario.should_see(marker="seguir-postulacion")
    usuario.find(marker="seguir-postulacion").click()
    await usuario.should_see("Postulación creada")
    await usuario.open("/oferta/falsa:1")
    await usuario.should_see(marker="ver-postulacion")
    await usuario.should_not_see(marker="seguir-postulacion")
    usuario.find(marker="ver-postulacion").click()
    await usuario.should_see(marker="abrir-original")


async def test_lista_con_postulacion_y_resumen(usuario: User, repo: RepoEnMemoria) -> None:
    repo.guardar([una_puntuada()])
    await usuario.open("/oferta/falsa:1")
    await usuario.should_see(marker="seguir-postulacion")
    usuario.find(marker="seguir-postulacion").click()
    await usuario.should_see("Postulación creada")
    await usuario.should_see(marker="a-postulada")
    usuario.find(marker="a-postulada").click()
    await usuario.should_see("Ahora en «Postulada»")
    await usuario.open("/postulaciones")
    await usuario.should_see(marker="post-po1")
    await usuario.should_see("1 / meta 5–10")
    await usuario.should_see("Backend Developer Python")


async def test_borrar_postulacion(usuario: User, repo: RepoEnMemoria) -> None:
    repo.guardar([una_puntuada()])
    await usuario.open("/oferta/falsa:1")
    await usuario.should_see(marker="seguir-postulacion")
    usuario.find(marker="seguir-postulacion").click()
    await usuario.should_see("Postulación creada")
    await usuario.should_see(marker="borrar-postulacion")
    usuario.find(marker="borrar-postulacion").click()
    usuario.find(marker="confirmar-borrado").click()
    await usuario.should_see("Postulación borrada")
    await usuario.should_see(marker="postulaciones-vacias")


async def test_postulacion_inexistente(usuario: User) -> None:
    await usuario.open("/postulacion/nada")
    await usuario.should_see("No existe una postulación con id 'nada'")


async def test_postulaciones_sin_api(usuario_sin_api: User) -> None:
    await usuario_sin_api.open("/postulaciones")
    await usuario_sin_api.should_see("No se pudo hablar con la API")


async def test_marca_las_que_tocan_seguimiento_y_filtra(usuario_con_vencida: User) -> None:
    usuario = usuario_con_vencida
    await usuario.open("/postulaciones")
    await usuario.should_see(marker="post-vieja")
    await usuario.should_see(marker="post-nueva")
    await usuario.should_see(marker="toca-vieja")
    await usuario.should_not_see(marker="toca-nueva")
    switch = next(iter(usuario.find(marker="solo-seguimiento").elements))
    assert isinstance(switch, ui.switch)
    switch.value = True
    await usuario.should_not_see(marker="post-nueva")
    await usuario.should_see(marker="post-vieja")
    switch.value = False
    estado = next(iter(usuario.find(marker="filtro-estado").elements))
    assert isinstance(estado, ui.select)
    estado.value = "guardada"
    await usuario.should_not_see(marker="post-vieja")
    await usuario.should_see(marker="post-nueva")
    estado.value = "oferta"
    await usuario.should_see(marker="postulaciones-vacias")


async def test_detalle_vencido_avisa_que_toca_seguimiento(usuario_con_vencida: User) -> None:
    await usuario_con_vencida.open("/postulacion/vieja")
    await usuario_con_vencida.should_see(marker="toca-seguimiento")
    await usuario_con_vencida.open("/postulacion/nueva")
    await usuario_con_vencida.should_see(marker="a-postulada")
    await usuario_con_vencida.should_not_see(marker="toca-seguimiento")


async def test_anotar_vacio_avisa_sin_romper(usuario_con_vencida: User) -> None:
    """Regresión: la nota vacía mostraba el 422 de Pydantic en inglés; ahora avisa la UI."""
    await usuario_con_vencida.open("/postulacion/nueva")
    await usuario_con_vencida.should_see(marker="a-postulada")
    usuario_con_vencida.find(marker="anotar").click()
    await usuario_con_vencida.should_see("Escribe la nota antes de anotar")
    await usuario_con_vencida.should_not_see("String should have at least 1 character")


async def test_detalle_sin_api(usuario_sin_api: User) -> None:
    await usuario_sin_api.open("/postulacion/x")
    await usuario_sin_api.should_see("No se pudo hablar con la API")
