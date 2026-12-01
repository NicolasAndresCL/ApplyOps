"""Recorridos del embudo comercial en la UI, con la API real sobre fakes.

Refactor: Nicolás Cano Leal / Fecha: 2026-11-29
"""

from __future__ import annotations

from nicegui import ui
from nicegui.testing import User

from applyops.adapters.inbound.ui.vistas_embudo import (
    entradas_desde_formulario,
    por_etapa,
    texto_monto,
)


def _escribir(user: User, marcador: str, valor: object) -> None:
    elemento = next(iter(user.find(marker=marcador).elements))
    assert isinstance(elemento, ui.input | ui.number)
    elemento.value = valor


async def _abrir(user: User, empresa: str = "Distribuidora Sur") -> None:
    await user.open("/embudo")
    _escribir(user, "e-empresa", empresa)
    _escribir(user, "e-titulo", "Back-office de despachos")
    _escribir(user, "e-monto", 3000)
    user.find(marker="e-guardar").click()
    await user.should_see(f"Oportunidad abierta con {empresa}")


def test_helpers() -> None:
    assert texto_monto(None) == "sin monto"
    assert texto_monto(5000) == "USD 5.000"
    columnas = por_etapa([{"etapa": "reunion", "id": "a"}])
    assert list(columnas) == ["identificado", "contactado", "reunion", "propuesta", "ganado",
                              "perdido"]  # fmt: skip
    assert columnas["reunion"] == [{"etapa": "reunion", "id": "a"}]
    prospecto, oportunidad = entradas_desde_formulario(
        {"empresa": " ACME ", "titulo": " App ", "monto_estimado_usd": 1500.0}
    )
    assert prospecto["empresa"] == "ACME"
    assert prospecto["canal"] == "otro"
    assert oportunidad == {"titulo": "App", "monto_estimado_usd": 1500}


async def test_embudo_vacio(usuario: User) -> None:
    await usuario.open("/embudo")
    await usuario.should_see("Aún no hay oportunidades")


async def test_abrir_y_avanzar_hasta_perder(usuario: User) -> None:
    await _abrir(usuario)
    await usuario.should_see(marker="col-identificado")
    await usuario.should_see("USD 3.000")
    usuario.find(marker="op-id2").click()  # id1 = prospecto, id2 = oportunidad
    await usuario.should_see("Registrar avance")
    _escribir(usuario, "nota", "DM por LinkedIn")
    usuario.find(marker="a-contactado").click()
    await usuario.should_see("Ahora en «Contactado»")
    await usuario.should_see("Identificado → Contactado · DM por LinkedIn")
    usuario.find(marker="a-perdido").click()  # sin motivo: la API lo rechaza
    await usuario.should_see("perder exige un motivo")
    _escribir(usuario, "motivo", "Sin presupuesto")
    usuario.find(marker="a-perdido").click()
    await usuario.should_see("Perdida: Sin presupuesto")
    await usuario.should_see("Oportunidad cerrada.")


async def test_borrar_prospecto(usuario: User) -> None:
    await _abrir(usuario, "Ferretería Centro")
    await usuario.open("/embudo/id2")
    await usuario.should_see(marker="borrar-prospecto")
    usuario.find(marker="borrar-prospecto").click()
    usuario.find(marker="confirmar-borrado").click()
    await usuario.should_see("Ferretería Centro, sus oportunidades y contratos fueron borrados")
    await usuario.should_see("Aún no hay oportunidades")


async def test_oportunidad_inexistente(usuario: User) -> None:
    await usuario.open("/embudo/nada")
    await usuario.should_see("No existe la oportunidad 'nada'")


async def test_embudo_sin_api(usuario_sin_api: User) -> None:
    await usuario_sin_api.open("/embudo")
    await usuario_sin_api.should_see("No se pudo hablar con la API")
