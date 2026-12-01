"""API del seguimiento de postulaciones con el contenedor de fakes: contrato y errores.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-01
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from applyops.main import crear_app
from tests.fakes import RepoEnMemoria, contenedor_de_prueba, una_puntuada


@pytest.fixture
def cliente() -> Iterator[TestClient]:
    repo = RepoEnMemoria()
    repo.guardar([una_puntuada(), una_puntuada(id_externo="2", titulo="Data Engineer")])
    app = crear_app(contenedor_de_prueba(repo))
    with TestClient(app, raise_server_exceptions=False) as c:
        yield c


def _crear(cliente: TestClient, clave: str = "falsa:1", **cuerpo: Any) -> dict[str, Any]:
    r = cliente.post("/postulaciones", json={"oferta_clave": clave, **cuerpo})
    assert r.status_code == 201, r.text
    datos: dict[str, Any] = r.json()
    return datos


def test_crear_devuelve_201_con_la_foto_y_los_siguientes(cliente: TestClient) -> None:
    p = _crear(cliente, nota="Me la pasó Ana")
    assert p["id"] == "po1"
    assert p["estado"] == "guardada"
    assert p["siguientes"] == ["postulada", "retirada"]
    assert p["cerrada"] is False
    assert (p["titulo"], p["empresa"], p["oferta_clave"]) == (
        "Backend Developer Python",
        "ACME",
        "falsa:1",
    )
    assert p["url"] == "https://ejemplo.cl/ofertas/1"
    assert p["postulada_en"] is None
    assert p["motivo_cierre"] is None
    assert p["proximo_seguimiento"] is None
    assert p["toca_seguimiento"] is False
    assert [(e["desde"], e["hacia"], e["nota"]) for e in p["historial"]] == [
        ("guardada", "guardada", "Me la pasó Ana")
    ]


def test_crear_errores(cliente: TestClient) -> None:
    r = cliente.post("/postulaciones", json={"oferta_clave": "falsa:99"})
    assert (r.status_code, r.json()["error"]["codigo"]) == (404, "oferta_no_encontrada")
    _crear(cliente)
    r = cliente.post("/postulaciones", json={"oferta_clave": "falsa:1"})
    assert (r.status_code, r.json()["error"]["codigo"]) == (409, "postulacion_duplicada")
    r = cliente.post("/postulaciones", json={"oferta_clave": ""})
    assert (r.status_code, r.json()["error"]["codigo"]) == (422, "entrada_invalida")


def test_mover_registra_el_cambio_y_actualiza_siguientes(cliente: TestClient) -> None:
    _crear(cliente)
    r = cliente.post("/postulaciones/po1/estado", json={"destino": "postulada", "nota": "LinkedIn"})
    assert r.status_code == 200
    p = r.json()
    assert p["estado"] == "postulada"
    assert p["siguientes"] == ["entrevista", "oferta", "rechazada", "retirada"]
    assert p["postulada_en"] is not None
    assert p["proximo_seguimiento"] is not None
    assert p["historial"][-1]["nota"] == "LinkedIn"
    cierre = cliente.post(
        "/postulaciones/po1/estado", json={"destino": "rechazada", "motivo": "Buscan senior"}
    ).json()
    assert cierre["cerrada"] is True
    assert cierre["siguientes"] == []
    assert cierre["motivo_cierre"] == "Buscan senior"
    assert cierre["proximo_seguimiento"] is None


def test_mover_errores(cliente: TestClient) -> None:
    _crear(cliente)
    r = cliente.post("/postulaciones/po1/estado", json={"destino": "oferta"})
    assert (r.status_code, r.json()["error"]["codigo"]) == (409, "transicion_invalida")
    r = cliente.post("/postulaciones/po1/estado", json={"destino": "volando"})
    assert (r.status_code, r.json()["error"]["codigo"]) == (422, "entrada_invalida")
    r = cliente.post("/postulaciones/nada/estado", json={"destino": "postulada"})
    assert (r.status_code, r.json()["error"]["codigo"]) == (404, "postulacion_no_encontrada")


def test_notas(cliente: TestClient) -> None:
    _crear(cliente)
    r = cliente.post("/postulaciones/po1/notas", json={"texto": "Ronda técnica el jueves"})
    assert r.status_code == 200
    assert r.json()["historial"][-1] == {
        "momento": r.json()["historial"][-1]["momento"],
        "desde": "guardada",
        "hacia": "guardada",
        "nota": "Ronda técnica el jueves",
    }
    # Solo espacios pasa el largo mínimo del esquema, pero la invariante del dominio la corta.
    r = cliente.post("/postulaciones/po1/notas", json={"texto": "   "})
    assert (r.status_code, r.json()["error"]["codigo"]) == (422, "postulacion_invalida")
    r = cliente.post("/postulaciones/po1/notas", json={"texto": ""})
    assert (r.status_code, r.json()["error"]["codigo"]) == (422, "entrada_invalida")
    r = cliente.post("/postulaciones/nada/notas", json={"texto": "hola"})
    assert r.status_code == 404
    # También en una cerrada.
    cliente.post("/postulaciones/po1/estado", json={"destino": "retirada"})
    assert cliente.post("/postulaciones/po1/notas", json={"texto": "Cerrada"}).status_code == 200


def test_listar_con_filtros(cliente: TestClient) -> None:
    _crear(cliente)
    _crear(cliente, "falsa:2")
    cliente.post("/postulaciones/po2/estado", json={"destino": "postulada"})
    assert {p["id"] for p in cliente.get("/postulaciones").json()} == {"po1", "po2"}
    por_estado = cliente.get("/postulaciones", params={"estado": "postulada"}).json()
    assert [p["id"] for p in por_estado] == ["po2"]
    assert cliente.get("/postulaciones", params={"seguimiento": "true"}).json() == []
    assert cliente.get("/postulaciones", params={"estado": "volando"}).status_code == 422


def test_obtener_y_borrar(cliente: TestClient) -> None:
    _crear(cliente)
    assert cliente.get("/postulaciones/po1").json()["id"] == "po1"
    r = cliente.get("/postulaciones/nada")
    assert (r.status_code, r.json()["error"]["codigo"]) == (404, "postulacion_no_encontrada")
    assert cliente.delete("/postulaciones/po1").status_code == 204
    assert cliente.get("/postulaciones/po1").status_code == 404
    assert cliente.delete("/postulaciones/po1").status_code == 404


def test_resumen_semanal(cliente: TestClient) -> None:
    sin_datos = cliente.get("/postulaciones/resumen-semanal")
    assert sin_datos.status_code == 200  # la ruta fija no la captura `/{id}`
    assert sin_datos.json()["tasa_respuesta"] is None
    _crear(cliente)
    cliente.post("/postulaciones/po1/estado", json={"destino": "postulada"})
    resumen = cliente.get("/postulaciones/resumen-semanal").json()
    assert resumen["postuladas"] == 1
    assert (resumen["meta_min"], resumen["meta_max"]) == (5, 10)
    assert resumen["en_meta"] is False
    assert resumen["activas"] == 1
    assert resumen["tasa_respuesta"] == 0.0
    assert resumen["inicio"].startswith("2026-11-23T00:00:00")
    otra = cliente.get("/postulaciones/resumen-semanal", params={"semana": "2026-12-02"}).json()
    assert otra["postuladas"] == 0
    assert otra["inicio"].startswith("2026-11-30T00:00:00")
    assert cliente.get("/postulaciones/resumen-semanal", params={"semana": "x"}).status_code == 422


def test_postulacion_de_una_oferta(cliente: TestClient) -> None:
    r = cliente.get("/ofertas/falsa:1/postulacion")
    assert (r.status_code, r.json()["error"]["codigo"]) == (404, "postulacion_no_encontrada")
    _crear(cliente)
    r = cliente.get("/ofertas/falsa:1/postulacion")
    assert r.status_code == 200
    assert r.json()["id"] == "po1"
    assert cliente.get("/ofertas/falsa:2/postulacion").status_code == 404
