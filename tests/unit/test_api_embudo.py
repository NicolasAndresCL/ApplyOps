"""API del embudo comercial con el contenedor de fakes: contrato y errores.

Refactor: Nicolás Cano Leal / Fecha: 2026-11-29
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from applyops.main import crear_app
from tests.fakes import RepoEnMemoria, contenedor_de_prueba


@pytest.fixture
def cliente() -> Iterator[TestClient]:
    app = crear_app(contenedor_de_prueba(RepoEnMemoria()))
    with TestClient(app, raise_server_exceptions=False) as c:
        yield c


def _abrir(cliente: TestClient) -> dict[str, Any]:
    p = cliente.post("/prospectos", json={"empresa": "Distribuidora Sur", "canal": "linkedin"})
    assert p.status_code == 201
    o = cliente.post(
        "/oportunidades",
        json={"prospecto_id": p.json()["id"], "titulo": "Despachos", "monto_estimado_usd": 3000},
    )
    assert o.status_code == 201
    datos: dict[str, Any] = o.json()
    return datos


def test_abrir_oportunidad_trae_prospecto_y_siguientes(cliente: TestClient) -> None:
    o = _abrir(cliente)
    assert o["etapa"] == "identificado"
    assert o["siguientes"] == ["contactado", "perdido"]
    assert o["prospecto"]["empresa"] == "Distribuidora Sur"
    assert o["prospecto"]["pais"] == "Chile"
    assert o["historial"] == []


def test_mover_y_listar_por_etapa(cliente: TestClient) -> None:
    o = _abrir(cliente)
    r = cliente.patch(f"/oportunidades/{o['id']}/etapa", json={"etapa": "contactado"})
    assert r.status_code == 200
    assert r.json()["siguientes"] == ["reunion", "propuesta", "perdido"]
    assert r.json()["historial"][0]["desde"] == "identificado"
    assert len(cliente.get("/oportunidades", params={"etapa": "contactado"}).json()) == 1
    assert cliente.get("/oportunidades", params={"etapa": "reunion"}).json() == []
    assert cliente.get(f"/oportunidades/{o['id']}").json()["etapa"] == "contactado"


def test_transicion_invalida_es_409(cliente: TestClient) -> None:
    o = _abrir(cliente)
    r = cliente.patch(f"/oportunidades/{o['id']}/etapa", json={"etapa": "ganado"})
    assert r.status_code == 409
    assert r.json()["error"]["codigo"] == "transicion_invalida"
    sin_motivo = cliente.patch(f"/oportunidades/{o['id']}/etapa", json={"etapa": "perdido"})
    assert sin_motivo.status_code == 409


def test_no_encontrados_son_404(cliente: TestClient) -> None:
    r = cliente.post("/oportunidades", json={"prospecto_id": "nadie", "titulo": "Algo"})
    assert (r.status_code, r.json()["error"]["codigo"]) == (404, "prospecto_no_encontrado")
    r = cliente.get("/oportunidades/nada")
    assert (r.status_code, r.json()["error"]["codigo"]) == (404, "oportunidad_no_encontrada")
    assert cliente.delete("/prospectos/nadie").status_code == 404


def test_validacion_de_entrada(cliente: TestClient) -> None:
    r = cliente.post("/prospectos", json={"empresa": "", "canal": "fax"})
    assert r.status_code == 422
    assert r.json()["error"]["codigo"] == "entrada_invalida"
    # Empresa con solo espacios pasa el largo mínimo, pero la invariante del dominio la corta.
    r = cliente.post("/prospectos", json={"empresa": "   "})
    assert (r.status_code, r.json()["error"]["codigo"]) == (422, "prospecto_invalido")


def test_borrar_prospecto_borra_sus_oportunidades(cliente: TestClient) -> None:
    o = _abrir(cliente)
    assert cliente.delete(f"/prospectos/{o['prospecto']['id']}").status_code == 204
    assert cliente.get("/prospectos").json() == []
    assert cliente.get("/oportunidades").json() == []
