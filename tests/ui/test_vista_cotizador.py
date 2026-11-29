"""Recorridos del cotizador en la UI, con la API real sobre fakes.

Refactor: Nicolás Cano Leal / Fecha: 2026-11-29
"""

from __future__ import annotations

import asyncio

from nicegui import ui
from nicegui.testing import User

from applyops.adapters.inbound.ui.vista_cotizador import (
    miles,
    opciones_catalogo,
    seleccion_desde,
)
from tests.fakes import un_catalogo


def _elemento(user: User, marcador: str) -> ui.element:
    return next(iter(user.find(marker=marcador).elements))


def _texto(user: User, marcador: str) -> str:
    elemento = _elemento(user, marcador)
    assert isinstance(elemento, ui.label)
    return elemento.text


async def _esperar_total(user: User, esperado: str) -> None:
    """Cada control recalcula en segundo plano: se espera a que llegue el total nuevo."""
    for _ in range(50):
        await user.should_see(marker="c-total")
        if _texto(user, "c-total") == esperado:
            return
        await asyncio.sleep(0.02)
    raise AssertionError(f"El total nunca llegó a {esperado} (es {_texto(user, 'c-total')})")


async def _crear_oportunidad(user: User) -> None:
    await user.open("/embudo")
    elementos = {"e-empresa": "Distribuidora Sur", "e-titulo": "Despachos"}
    for marcador, valor in elementos.items():
        elemento = _elemento(user, marcador)
        assert isinstance(elemento, ui.input)
        elemento.value = valor
    user.find(marker="e-guardar").click()
    await user.should_see("Oportunidad abierta con Distribuidora Sur")


def test_helpers() -> None:
    assert miles(12500) == "12.500"
    catalogo = {
        "paquetes": [{"clave": "mvp", "nombre": "MVP", "precio_usd": 1500}],
        "extras": [{"clave": "pwa", "nombre": "PWA", "precio_usd": 500}],
        "planes": [{"clave": "pro", "nombre": "Pro", "precio_mensual_usd": 500}],
    }
    opciones = opciones_catalogo(catalogo)
    assert opciones["paquetes"] == {"mvp": "MVP: USD 1.500"}
    assert opciones["planes"][""] == "Sin mantención"
    assert seleccion_desde({"paquete": "mvp", "plan": "", "descuento_pct": 10.0}) == {
        "paquete": "mvp", "extras": [], "plan": None, "descuento_pct": 10,
    }  # fmt: skip
    assert un_catalogo().paquetes[0].clave == "mvp"


async def test_simular_sin_oportunidad(usuario: User) -> None:
    await usuario.open("/cotizador")
    await _esperar_total(usuario, "USD 1.500")  # el primer paquete del catálogo
    await usuario.should_see("Sin plan de mantención")
    paquete = _elemento(usuario, "c-paquete")
    assert isinstance(paquete, ui.select)
    paquete.value = "esencial"
    await _esperar_total(usuario, "USD 3.000")
    descuento = _elemento(usuario, "c-descuento")
    assert isinstance(descuento, ui.number)
    descuento.value = 20
    await _esperar_total(usuario, "USD 2.400")
    await usuario.should_see("bajo el mínimo")


async def test_cotizar_guardar_y_ver_propuesta(usuario: User) -> None:
    await _crear_oportunidad(usuario)
    await usuario.open("/embudo/id2")
    await usuario.should_see(marker="cotizar")
    usuario.find(marker="cotizar").click()
    await usuario.should_see(marker="c-guardar")
    for marcador, valor in (("c-paquete", "profesional"), ("c-plan", "pro")):
        control = _elemento(usuario, marcador)
        assert isinstance(control, ui.select)
        control.value = valor
    await _esperar_total(usuario, "USD 5.000")
    usuario.find(marker="c-guardar").click()
    await usuario.should_see("Cotización guardada")
    await usuario.should_see(marker="propuesta")
    await usuario.should_see("Propuesta: Despachos")
    # Volver a la oportunidad: ahora dice «Recotizar» y el embudo muestra el monto.
    await usuario.open("/embudo")
    await usuario.should_see("USD 5.000")


async def test_oportunidad_inexistente(usuario: User) -> None:
    await usuario.open("/cotizador/nada")
    await usuario.should_see("No existe la oportunidad 'nada'")


async def test_cotizador_sin_api(usuario_sin_api: User) -> None:
    await usuario_sin_api.open("/cotizador")
    await usuario_sin_api.should_see("No se pudo hablar con la API")
