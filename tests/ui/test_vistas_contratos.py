"""Recorridos de los contratos de mantención en la UI, con la API real sobre fakes.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-01
"""

from __future__ import annotations

from nicegui import ui
from nicegui.testing import User

from applyops.adapters.inbound.ui.comunes import fecha_local
from applyops.adapters.inbound.ui.vistas_contratos import (
    fecha_valida,
    texto_clientes,
    texto_horas,
    texto_mrr,
    texto_tarifa,
)


def _poner(user: User, marcador: str, valor: object) -> None:
    elemento = next(iter(user.find(marker=marcador).elements))
    assert isinstance(elemento, ui.input | ui.number | ui.select)
    elemento.value = valor


def test_helpers() -> None:
    metricas = {
        "mrr_usd": 650,
        "meta_mrr_usd": 1500,
        "clientes_mantencion": 2,
        "meta_clientes_mantencion": 3,
    }
    assert texto_mrr(metricas) == "USD 650 / meta USD 1.500"
    assert texto_clientes(metricas) == "2 / meta 3"
    assert texto_tarifa({"tarifa_efectiva_usd": None}) == "sin horas"
    assert texto_tarifa({"tarifa_efectiva_usd": 38.5}) == "USD 38.5/h"
    assert texto_tarifa({"tarifa_efectiva_usd": 60.0}) == "USD 60/h"
    assert texto_horas({"horas_usadas": 5.0, "horas_plan": 4.0}) == "5 / 4 h"
    assert fecha_valida("") is True
    assert fecha_valida(" 2026-12-01 ") is True
    assert fecha_valida("2026-13-01") is False
    assert fecha_valida("mañana") is False


def test_fecha_local_convierte_a_santiago() -> None:
    # 01:30 UTC del 26 es 22:30 del 25 en Chile: cortar el ISO UTC mostraría el día equivocado.
    assert fecha_local("2026-11-26T01:30:00Z") == "2026-11-25"
    assert fecha_local("2026-11-26T12:00:00+00:00") == "2026-11-26"


async def test_lista_vacia(usuario: User) -> None:
    await usuario.open("/contratos")
    await usuario.should_see(marker="tarjeta-mrr")
    await usuario.should_see("USD 0 / meta USD 1.500")
    await usuario.should_see(marker="contratos-vacios")


async def test_lista_con_tarjeta_de_mrr_y_avisos(usuario_con_servicios: User) -> None:
    usuario = usuario_con_servicios
    await usuario.open("/contratos")
    await usuario.should_see(marker="tarjeta-mrr")
    await usuario.should_see("USD 800 / meta USD 1.500")
    await usuario.should_see("2 / meta 3")
    await usuario.should_see(marker="contrato-c-acme")
    await usuario.should_see(marker="contrato-c-beta")
    await usuario.should_see("USD 300/mes")
    await usuario.should_see(marker="excedidas-c-acme")
    await usuario.should_see(marker="excedidas-c-beta")
    await usuario.should_not_see(marker="aviso-capacidad")


async def test_filtra_por_estado(usuario_con_servicios: User) -> None:
    usuario = usuario_con_servicios
    await usuario.open("/contratos")
    await usuario.should_see(marker="contrato-c-acme")
    _poner(usuario, "filtro-estado", "pausado")
    await usuario.should_see(marker="contratos-vacios")
    await usuario.should_not_see(marker="contrato-c-acme")
    _poner(usuario, "filtro-estado", "activo")
    await usuario.should_see(marker="contrato-c-acme")


async def test_detalle_con_horas_excedidas_y_tarifa(usuario_con_servicios: User) -> None:
    usuario = usuario_con_servicios
    await usuario.open("/contrato/c-acme")
    await usuario.should_see(marker="resumen-horas")
    await usuario.should_see("5 / 4 h")
    await usuario.should_see("USD 60/h")
    await usuario.should_see(marker="horas-excedidas")
    await usuario.should_not_see(marker="bajo-minimo")
    await usuario.should_see("Desde el 2026-11-24")
    await usuario.should_see("Alta · Estándar")
    await usuario.should_see("2026-11-24 · 5 h")


async def test_detalle_con_tarifa_bajo_el_minimo(usuario_con_servicios: User) -> None:
    usuario = usuario_con_servicios
    await usuario.open("/contrato/c-beta")
    await usuario.should_see("13 / 8 h")
    await usuario.should_see("USD 38.5/h")
    await usuario.should_see(marker="bajo-minimo")
    await usuario.should_see(marker="horas-excedidas")


async def test_pausar_reanudar_y_terminar_con_motivo(usuario_con_servicios: User) -> None:
    usuario = usuario_con_servicios
    await usuario.open("/contrato/c-acme")
    await usuario.should_see(marker="a-pausado")
    await usuario.should_not_see(marker="a-activo")
    _poner(usuario, "nota", "Vacaciones del cliente")
    usuario.find(marker="a-pausado").click()
    await usuario.should_see("Ahora «Pausado»")
    await usuario.should_see("Pausa · Estándar")
    await usuario.should_see("Vacaciones del cliente")
    await usuario.should_see(marker="a-activo")
    await usuario.should_not_see(marker="a-pausado")
    usuario.find(marker="a-activo").click()
    await usuario.should_see("Ahora «Activo»")
    await usuario.should_see("Reanudación · Estándar")
    # Terminar sin motivo: la API lo rechaza y el contrato sigue activo.
    usuario.find(marker="a-terminado").click()
    await usuario.should_see("Terminar un contrato exige un motivo")
    await usuario.should_see(marker="a-pausado")
    _poner(usuario, "motivo", "Cambió de proveedor")
    usuario.find(marker="a-terminado").click()
    await usuario.should_see("Motivo: Cambió de proveedor")
    await usuario.should_see("Término · Estándar")
    await usuario.should_see(marker="registrar-horas")  # aún puede anotar horas hasta el término
    await usuario.should_not_see(marker="a-pausado")
    await usuario.should_not_see(marker="cambiar-plan")


async def test_fecha_mal_escrita_avisa_sin_llamar_a_la_api(usuario_con_servicios: User) -> None:
    usuario = usuario_con_servicios
    await usuario.open("/contrato/c-acme")
    await usuario.should_see(marker="a-pausado")
    _poner(usuario, "fecha", "mañana")
    usuario.find(marker="a-pausado").click()
    await usuario.should_see("La fecha va como AAAA-MM-DD")
    await usuario.should_see(marker="a-pausado")  # sigue activo
    _poner(usuario, "fecha", "2026-11-30")
    usuario.find(marker="a-pausado").click()
    await usuario.should_see("Ahora «Pausado»")
    await usuario.should_see("2026-11-30 · Pausa")


async def test_cambiar_de_plan(usuario_con_servicios: User) -> None:
    usuario = usuario_con_servicios
    await usuario.open("/contrato/c-acme")
    await usuario.should_see(marker="cambiar-plan")
    _poner(usuario, "plan-nuevo", "pro")
    usuario.find(marker="cambiar-plan").click()
    await usuario.should_see("Plan cambiado")
    await usuario.should_see("Cambio de plan · Pro")
    await usuario.should_see("5 / 8 h")  # las horas del plan nuevo rigen desde hoy
    await usuario.should_see("USD 100/h")
    await usuario.should_not_see(marker="horas-excedidas")


async def test_registrar_horas_y_ver_horas_excedidas(usuario_con_servicios: User) -> None:
    usuario = usuario_con_servicios
    await usuario.open("/contrato/c-acme")
    await usuario.should_see("5 / 4 h")
    # Sin horas escritas, la UI avisa antes de molestar a la API.
    usuario.find(marker="registrar-horas").click()
    await usuario.should_see("Escribe las horas trabajadas")
    _poner(usuario, "horas", 1.5)
    _poner(usuario, "nota-horas", "Ajuste de reportes")
    usuario.find(marker="registrar-horas").click()
    await usuario.should_see("Horas registradas")
    await usuario.should_see("6.5 / 4 h")
    await usuario.should_see("Ajuste de reportes")
    await usuario.should_see(marker="horas-excedidas")


async def test_horas_de_un_plan_con_holgura_no_avisan(usuario_con_servicios: User) -> None:
    usuario = usuario_con_servicios
    await usuario.open("/contrato/c-acme")
    await usuario.should_see(marker="horas-excedidas")
    _poner(usuario, "plan-nuevo", "pro")
    usuario.find(marker="cambiar-plan").click()
    await usuario.should_see("Plan cambiado")
    await usuario.should_not_see(marker="horas-excedidas")
    await usuario.should_not_see(marker="bajo-minimo")


async def test_abrir_contrato_desde_oportunidad_con_plan_cotizado(
    usuario_con_servicios: User,
) -> None:
    usuario = usuario_con_servicios
    await usuario.open("/embudo/o-gamma")
    await usuario.should_see(marker="abrir-contrato")
    await usuario.should_see("Plan de la cotización: Básico")
    await usuario.should_not_see(marker="plan-contrato")
    await usuario.should_not_see(marker="ver-contrato")
    usuario.find(marker="abrir-contrato").click()
    await usuario.should_see("Contrato de mantención abierto")
    await usuario.should_see(marker="estado-contrato")
    await usuario.should_see("Básico · USD 150/mes")
    # Con contrato vigente, la oportunidad ya no ofrece abrir otro sino verlo.
    await usuario.open("/embudo/o-gamma")
    await usuario.should_see(marker="ver-contrato")
    await usuario.should_not_see(marker="abrir-contrato")
    usuario.find(marker="ver-contrato").click()
    await usuario.should_see(marker="estado-contrato")


async def test_abrir_contrato_sin_plan_en_la_cotizacion_deja_elegir(
    usuario_con_servicios: User,
) -> None:
    usuario = usuario_con_servicios
    await usuario.open("/embudo/o-delta")
    await usuario.should_see("La cotización no tiene plan de mantención: elige uno.")
    await usuario.should_see(marker="plan-contrato")
    _poner(usuario, "plan-contrato", "estandar")
    usuario.find(marker="abrir-contrato").click()
    await usuario.should_see("Contrato de mantención abierto")
    await usuario.should_see("Estándar · USD 300/mes")


async def test_oportunidad_con_contrato_muestra_ver_contrato(usuario_con_servicios: User) -> None:
    usuario = usuario_con_servicios
    await usuario.open("/embudo/o-acme")
    await usuario.should_see(marker="ver-contrato")
    await usuario.should_not_see(marker="abrir-contrato")


async def test_oportunidad_que_no_esta_ganada_no_ofrece_contrato(
    usuario_con_servicios: User,
) -> None:
    usuario = usuario_con_servicios
    await usuario.open("/embudo/o-eps")
    await usuario.should_see(marker="a-ganado")
    await usuario.should_not_see(marker="bloque-contrato")


async def test_el_detalle_enlaza_a_la_oportunidad(usuario_con_servicios: User) -> None:
    usuario = usuario_con_servicios
    await usuario.open("/contrato/c-acme")
    await usuario.should_see(marker="ver-oportunidad")
    usuario.find(marker="ver-oportunidad").click()
    await usuario.should_see("App de Acme")


async def test_contrato_inexistente(usuario: User) -> None:
    await usuario.open("/contrato/nada")
    await usuario.should_see("No existe el contrato 'nada'")


async def test_contratos_sin_api(usuario_sin_api: User) -> None:
    await usuario_sin_api.open("/contratos")
    await usuario_sin_api.should_see("No se pudo hablar con la API")


async def test_detalle_sin_api(usuario_sin_api: User) -> None:
    await usuario_sin_api.open("/contrato/x")
    await usuario_sin_api.should_see("No se pudo hablar con la API")


async def test_menu_lleva_a_contratos_y_panel(usuario: User) -> None:
    await usuario.open("/")
    await usuario.should_see(marker="nav/contratos")
    await usuario.should_see(marker="nav/panel")
    usuario.find(marker="nav/contratos").click()
    await usuario.should_see(marker="tarjeta-mrr")
    usuario.find(marker="nav/panel").click()
    await usuario.should_see(marker="metricas-semana")
