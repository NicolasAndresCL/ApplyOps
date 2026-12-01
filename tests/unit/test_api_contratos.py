"""API de los contratos de mantención, el MRR y las métricas: contrato HTTP y cada error.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-01
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from applyops.main import crear_app
from tests.fakes import RepoEnMemoria, contenedor_de_prueba

# El reloj de las pruebas es el 25-nov-2026 12:00 UTC (09:00 en Santiago).
HOY = "2026-11-25"


@pytest.fixture
def cliente() -> Iterator[TestClient]:
    app = crear_app(contenedor_de_prueba(RepoEnMemoria()))
    with TestClient(app, raise_server_exceptions=False) as c:
        yield c


def _oportunidad(
    cliente: TestClient,
    empresa: str = "Acme",
    plan: str | None = "estandar",
    etapas: tuple[str, ...] = ("contactado", "propuesta", "ganado"),
) -> str:
    p = cliente.post("/prospectos", json={"empresa": empresa}).json()
    o = cliente.post("/oportunidades", json={"prospecto_id": p["id"], "titulo": "App"}).json()
    if plan is not None:
        r = cliente.put(
            f"/oportunidades/{o['id']}/cotizacion", json={"paquete": "mvp", "plan": plan}
        )
        assert r.status_code == 200, r.text
    for etapa in etapas:
        r = cliente.patch(f"/oportunidades/{o['id']}/etapa", json={"etapa": etapa})
        assert r.status_code == 200, r.text
    return str(o["id"])


def _abrir(cliente: TestClient, op: str | None = None, **cuerpo: Any) -> dict[str, Any]:
    op = op or _oportunidad(cliente)
    r = cliente.post("/contratos", json={"oportunidad_id": op, **cuerpo})
    assert r.status_code == 201, r.text
    datos: dict[str, Any] = r.json()
    return datos


def _codigo(r: Any) -> tuple[int, str]:
    return r.status_code, r.json()["error"]["codigo"]


def test_abrir_devuelve_201_con_la_foto_del_plan_y_los_siguientes(cliente: TestClient) -> None:
    c = _abrir(cliente)
    assert c["id"] == "ct1"
    assert (c["empresa"], c["plan_clave"], c["plan_nombre"]) == ("Acme", "estandar", "Estándar")
    assert (c["precio_mensual_usd"], c["horas_mes"]) == (300, 4)
    assert (c["inicio"], c["fin"], c["estado"], c["motivo_termino"]) == (HOY, None, "activo", None)
    assert c["siguientes"] == ["pausado", "terminado"]
    assert c["resumen_horas_mes"] == {
        "horas_usadas": 0,
        "horas_plan": 4,
        "excedidas": False,
        "tarifa_efectiva_usd": None,
        "bajo_minimo": False,
    }
    assert c["horas"] == []
    assert [(e["tipo"], e["fecha"], e["precio_mensual_usd"]) for e in c["historial"]] == [
        ("alta", HOY, 300)
    ]
    assert c["historial"][0]["estado_resultante"] == "activo"
    assert {"creado_en", "actualizado_en", "oportunidad_id", "prospecto_id"} <= c.keys()


def test_abrir_con_plan_e_inicio_explicitos(cliente: TestClient) -> None:
    c = _abrir(cliente, plan="pro", inicio="2026-12-01")
    assert (c["plan_clave"], c["precio_mensual_usd"], c["inicio"]) == ("pro", 500, "2026-12-01")


def test_abrir_errores(cliente: TestClient) -> None:
    r = cliente.post("/contratos", json={"oportunidad_id": "nada"})
    assert _codigo(r) == (404, "oportunidad_no_encontrada")
    en_propuesta = _oportunidad(cliente, "Beta", etapas=("contactado", "propuesta"))
    r = cliente.post("/contratos", json={"oportunidad_id": en_propuesta})
    assert _codigo(r) == (409, "oportunidad_no_ganada")
    sin_plan = _oportunidad(cliente, "Gamma", plan=None)
    r = cliente.post("/contratos", json={"oportunidad_id": sin_plan})
    assert _codigo(r) == (422, "cotizacion_invalida")
    r = cliente.post("/contratos", json={"oportunidad_id": sin_plan, "plan": "platino"})
    assert _codigo(r) == (422, "cotizacion_invalida")
    r = cliente.post("/contratos", json={"oportunidad_id": ""})
    assert _codigo(r) == (422, "entrada_invalida")
    r = cliente.post("/contratos", json={"oportunidad_id": sin_plan, "inicio": "ayer"})
    assert _codigo(r) == (422, "entrada_invalida")
    ganada = _oportunidad(cliente, "Delta")
    _abrir(cliente, ganada)
    r = cliente.post("/contratos", json={"oportunidad_id": ganada})
    assert _codigo(r) == (409, "contrato_duplicado")


def test_obtener_y_listar_con_filtro_de_estado(cliente: TestClient) -> None:
    _abrir(cliente, _oportunidad(cliente, "Acme"))
    _abrir(cliente, _oportunidad(cliente, "Beta"))
    cliente.post("/contratos/ct2/estado", json={"destino": "pausado"})
    assert cliente.get("/contratos/ct1").json()["empresa"] == "Acme"
    # Con el reloj fijo empatan en actividad: desempata el id.
    assert [c["id"] for c in cliente.get("/contratos").json()] == ["ct1", "ct2"]
    assert [c["id"] for c in cliente.get("/contratos?estado=pausado").json()] == ["ct2"]
    assert cliente.get("/contratos?estado=terminado").json() == []
    assert _codigo(cliente.get("/contratos/nada")) == (404, "contrato_no_encontrado")
    assert _codigo(cliente.get("/contratos?estado=raro")) == (422, "entrada_invalida")


def test_cambiar_estado_pausa_reanuda_y_termina(cliente: TestClient) -> None:
    _abrir(cliente)
    pausado = cliente.post("/contratos/ct1/estado", json={"destino": "pausado", "nota": "Viaje"})
    assert pausado.status_code == 200
    assert pausado.json()["estado"] == "pausado"
    assert pausado.json()["siguientes"] == ["activo", "terminado"]
    assert pausado.json()["historial"][-1]["tipo"] == "pausa"
    assert pausado.json()["historial"][-1]["nota"] == "Viaje"
    activo = cliente.post("/contratos/ct1/estado", json={"destino": "activo"}).json()
    assert (activo["estado"], activo["historial"][-1]["tipo"]) == ("activo", "reanudacion")
    termino = cliente.post(
        "/contratos/ct1/estado",
        json={"destino": "terminado", "motivo": "Cerró el negocio", "fecha": "2026-11-30"},
    ).json()
    assert (termino["estado"], termino["fin"], termino["motivo_termino"]) == (
        "terminado",
        "2026-11-30",
        "Cerró el negocio",
    )
    assert termino["siguientes"] == []


def test_cambiar_estado_errores(cliente: TestClient) -> None:
    _abrir(cliente)
    r = cliente.post("/contratos/ct1/estado", json={"destino": "activo"})
    assert _codigo(r) == (409, "transicion_invalida")  # ya está activo
    r = cliente.post("/contratos/ct1/estado", json={"destino": "terminado"})
    assert _codigo(r) == (422, "contrato_invalido")  # sin motivo
    r = cliente.post("/contratos/ct1/estado", json={"destino": "pausado", "fecha": "2020-01-01"})
    assert _codigo(r) == (422, "contrato_invalido")  # antes del inicio
    r = cliente.post("/contratos/nada/estado", json={"destino": "pausado"})
    assert _codigo(r) == (404, "contrato_no_encontrado")
    r = cliente.post("/contratos/ct1/estado", json={"destino": "volando"})
    assert _codigo(r) == (422, "entrada_invalida")
    assert cliente.get("/contratos/ct1").json()["estado"] == "activo"


def test_cambiar_plan(cliente: TestClient) -> None:
    _abrir(cliente)
    r = cliente.post(
        "/contratos/ct1/plan", json={"plan": "pro", "fecha": "2026-12-01", "nota": "Sube"}
    )
    assert r.status_code == 200
    c = r.json()
    assert (c["plan_clave"], c["precio_mensual_usd"], c["horas_mes"]) == ("pro", 500, 8)
    # El nuevo plan rige desde el 1-dic: las horas de noviembre siguen siendo las del Estándar.
    assert c["resumen_horas_mes"]["horas_plan"] == 4
    # Un cambio con fecha de hoy ya sería anterior al del 1-dic: las fechas no van hacia atrás.
    atras = cliente.post("/contratos/ct1/plan", json={"plan": "basico"})
    assert _codigo(atras) == (422, "contrato_invalido")
    evento = c["historial"][-1]
    assert (evento["tipo"], evento["fecha"], evento["precio_mensual_usd"]) == (
        "cambio_plan",
        "2026-12-01",
        500,
    )


def test_cambiar_plan_errores(cliente: TestClient) -> None:
    _abrir(cliente)
    assert _codigo(cliente.post("/contratos/ct1/plan", json={"plan": "platino"})) == (
        422,
        "cotizacion_invalida",
    )
    assert _codigo(cliente.post("/contratos/ct1/plan", json={"plan": "estandar"})) == (
        422,
        "contrato_invalido",
    )
    assert _codigo(cliente.post("/contratos/nada/plan", json={"plan": "pro"})) == (
        404,
        "contrato_no_encontrado",
    )
    cliente.post("/contratos/ct1/estado", json={"destino": "terminado", "motivo": "Fin"})
    assert _codigo(cliente.post("/contratos/ct1/plan", json={"plan": "pro"})) == (
        409,
        "transicion_invalida",
    )


def test_registrar_horas_y_resumen_del_mes(cliente: TestClient) -> None:
    _abrir(cliente, inicio="2026-11-01")
    r = cliente.post("/contratos/ct1/horas", json={"horas": 3, "nota": "Parche"})
    assert r.status_code == 200
    r = cliente.post("/contratos/ct1/horas", json={"horas": 2, "fecha": "2026-11-10"})
    c = r.json()
    assert c["resumen_horas_mes"] == {
        "horas_usadas": 5,
        "horas_plan": 4,
        "excedidas": True,
        "tarifa_efectiva_usd": 60,
        "bajo_minimo": False,
    }
    assert [(h["fecha"], h["horas"], h["nota"]) for h in c["horas"]] == [
        (HOY, 3, "Parche"),
        ("2026-11-10", 2, ""),
    ]


def test_registrar_horas_errores(cliente: TestClient) -> None:
    _abrir(cliente)
    for horas in (0, -1, 25):
        r = cliente.post("/contratos/ct1/horas", json={"horas": horas})
        assert _codigo(r) == (422, "entrada_invalida")
    r = cliente.post("/contratos/ct1/horas", json={"horas": 1, "fecha": "2020-01-01"})
    assert _codigo(r) == (422, "contrato_invalido")  # antes del inicio
    r = cliente.post("/contratos/nada/horas", json={"horas": 1})
    assert _codigo(r) == (404, "contrato_no_encontrado")


def test_contratos_de_una_oportunidad(cliente: TestClient) -> None:
    op = _oportunidad(cliente)
    assert cliente.get(f"/oportunidades/{op}/contratos").json() == []
    _abrir(cliente, op)
    lista = cliente.get(f"/oportunidades/{op}/contratos").json()
    assert [c["id"] for c in lista] == ["ct1"]
    # La ruta no choca con el detalle de la oportunidad.
    assert cliente.get(f"/oportunidades/{op}").status_code == 200


def test_metricas_de_servicios(cliente: TestClient) -> None:
    _abrir(cliente, _oportunidad(cliente, "Acme"))
    m = cliente.get("/metricas/servicios").json()
    assert (m["contactos"], m["propuestas"], m["ganadas"], m["altas"], m["bajas"]) == (
        1,
        1,
        1,
        1,
        0,
    )
    assert (m["mrr_usd"], m["clientes_mantencion"]) == (300, 1)
    assert (m["meta_mrr_usd"], m["meta_clientes_mantencion"], m["meta_contactos_semana"]) == (
        1500,
        3,
        25,
    )
    assert m["facturado_desarrollo_usd"] == 1500
    assert m["en_meta_contactos"] is False
    assert (m["avisos_capacidad"], m["contratos_horas_excedidas"], m["contratos_bajo_minimo"]) == (
        [],
        [],
        [],
    )
    assert m["inicio"].startswith("2026-11-23")
    assert m["fin"].startswith("2026-11-30")
    otra = cliente.get("/metricas/servicios?semana=2026-12-02").json()
    assert (otra["contactos"], otra["altas"], otra["mrr_usd"]) == (0, 0, 300)
    assert _codigo(cliente.get("/metricas/servicios?semana=hoy")) == (422, "entrada_invalida")


def test_metricas_senalan_contratos_con_aviso(cliente: TestClient) -> None:
    _abrir(cliente, _oportunidad(cliente, "Acme"), inicio="2026-11-01")
    cliente.post("/contratos/ct1/horas", json={"horas": 9})  # 300 / 9 = 33,3 h: bajo el mínimo
    m = cliente.get("/metricas/servicios").json()
    assert m["contratos_horas_excedidas"] == [{"contrato_id": "ct1", "empresa": "Acme"}]
    assert m["contratos_bajo_minimo"] == [{"contrato_id": "ct1", "empresa": "Acme"}]


def test_serie_de_mrr(cliente: TestClient) -> None:
    _abrir(cliente, inicio="2026-09-15")
    serie = cliente.get("/metricas/mrr").json()
    assert len(serie) == 12
    assert serie[-1] == {"mes": "2026-11", "mrr_usd": 300}
    assert serie[0] == {"mes": "2025-12", "mrr_usd": 0}
    corta = cliente.get("/metricas/mrr?meses=3").json()
    assert [p["mes"] for p in corta] == ["2026-09", "2026-10", "2026-11"]
    for meses in (0, 37, "x"):
        assert _codigo(cliente.get(f"/metricas/mrr?meses={meses}")) == (422, "entrada_invalida")
    assert len(cliente.get("/metricas/mrr?meses=36").json()) == 36


def test_borrar_el_prospecto_borra_el_contrato(cliente: TestClient) -> None:
    _abrir(cliente)
    assert cliente.delete("/prospectos/id1").status_code == 204
    assert cliente.get("/contratos").json() == []
    assert _codigo(cliente.get("/contratos/ct1")) == (404, "contrato_no_encontrado")


def test_las_rutas_fijas_no_las_captura_el_id(cliente: TestClient) -> None:
    assert cliente.get("/metricas/servicios").status_code == 200
    assert cliente.get("/metricas/mrr").status_code == 200
    assert cliente.get("/contratos").status_code == 200
