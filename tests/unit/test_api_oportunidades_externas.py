"""API de la bandeja «Licitaciones»: contrato de cada endpoint y errores (0.10.0).

Usa el contenedor de fakes. Verifica que `/oportunidades-externas` no pisa las rutas del embudo
(`/oportunidades`) y que «llevar al embudo» solo crea lo que el humano pidió.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-02
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from applyops.main import crear_app
from tests.fakes import (
    FuenteOportunidadesCaida,
    FuenteOportunidadesFalsa,
    RepoEnMemoria,
    contenedor_de_prueba,
    una_externa,
)

CLAVE = "mercadopublico:1000-1-LE26"


@pytest.fixture
def cliente() -> Iterator[TestClient]:
    fuentes = [
        FuenteOportunidadesFalsa(
            "mercadopublico",
            [
                una_externa(),
                una_externa(id_externo="2", titulo="Servicio de aseo", monto=None, moneda=None),
            ],
        ),
        FuenteOportunidadesFalsa("getonboard_freelance", configurada=False),
    ]
    app = crear_app(contenedor_de_prueba(RepoEnMemoria(), fuentes_oportunidades=fuentes))
    with TestClient(app, raise_server_exceptions=False) as c:
        yield c


def _recolectar(c: TestClient) -> dict[str, Any]:
    r = c.post("/recolecciones/oportunidades")
    assert r.status_code == 200, r.text
    datos: dict[str, Any] = r.json()
    return datos


def test_recolectar_devuelve_el_resumen_por_fuente(cliente: TestClient) -> None:
    resumen = _recolectar(cliente)
    assert resumen["total_nuevas"] == 2
    assert {"inicio", "fin"} <= set(resumen)
    assert [(r["fuente"], r["estado"]) for r in resumen["resultados"]] == [
        ("mercadopublico", "ok"),
        ("getonboard_freelance", "no_configurada"),
    ]
    assert set(resumen["resultados"][0]) == {
        "fuente",
        "estado",
        "encontradas",
        "nuevas",
        "actualizadas",
        "vencidas",
        "detalle",
    }


def test_la_bandeja_oculta_descartadas_y_trae_el_contrato(cliente: TestClient) -> None:
    _recolectar(cliente)
    r = cliente.get("/oportunidades-externas")
    assert r.status_code == 200
    (fila,) = r.json()
    assert set(fila) == {
        "clave",
        "fuente",
        "titulo",
        "comprador",
        "region",
        "tipo",
        "monto",
        "moneda",
        "publicada_en",
        "cierra_en",
        "dias_al_cierre",
        "url",
        "puntaje",
        "descarte",
        "vista_por_primera_vez",
        "vista_por_ultima_vez",
        "vencida",
        "oportunidad_embudo_id",
    }
    assert (fila["clave"], fila["puntaje"], fila["dias_al_cierre"]) == (CLAVE, 100, 10)
    assert (fila["monto"], fila["moneda"], fila["vencida"]) == (8_000_000, "CLP", False)


def test_filtros_de_la_bandeja(cliente: TestClient) -> None:
    _recolectar(cliente)
    todas = cliente.get("/oportunidades-externas", params={"incluir_descartadas": True}).json()
    assert [f["puntaje"] for f in todas] == [100, 0]
    assert todas[1]["descarte"]
    assert cliente.get("/oportunidades-externas", params={"min_puntaje": 101}).status_code == 422
    sin_gob = cliente.get(
        "/oportunidades-externas",
        params={"fuente": "getonboard_freelance", "incluir_descartadas": True},
    )
    assert sin_gob.json() == []
    assert cliente.get("/oportunidades-externas", params={"fuente": "otra"}).status_code == 422
    assert cliente.get("/oportunidades-externas", params={"limite": 0}).status_code == 422


def test_detalle_con_descripcion_y_desglose(cliente: TestClient) -> None:
    _recolectar(cliente)
    r = cliente.get(f"/oportunidades-externas/{CLAVE}")
    assert r.status_code == 200
    d = r.json()
    assert d["unidad"] == "Dirección de Tecnología"
    assert d["descripcion"].startswith("Sistema web")
    assert len(d["componentes"]) == 4
    assert sum(c["puntos"] for c in d["componentes"]) == d["puntaje"]


def test_detalle_inexistente_es_404_con_el_formato_de_error(cliente: TestClient) -> None:
    r = cliente.get("/oportunidades-externas/mercadopublico:no-existe")
    assert r.status_code == 404
    assert r.json()["error"]["codigo"] == "oportunidad_externa_no_encontrada"


def test_fuentes_se_declara_antes_que_la_clave(cliente: TestClient) -> None:
    antes = cliente.get("/oportunidades-externas/fuentes").json()
    assert antes == [
        {
            "nombre": "mercadopublico",
            "configurada": True,
            "ultima_recoleccion": None,
            "ultima_recoleccion_en": None,
        },
        {
            "nombre": "getonboard_freelance",
            "configurada": False,
            "ultima_recoleccion": None,
            "ultima_recoleccion_en": None,
        },
    ]
    _recolectar(cliente)
    despues = {f["nombre"]: f for f in cliente.get("/oportunidades-externas/fuentes").json()}
    assert despues["mercadopublico"]["ultima_recoleccion"]["estado"] == "ok"
    assert despues["getonboard_freelance"]["ultima_recoleccion"]["estado"] == "no_configurada"
    assert despues["mercadopublico"]["ultima_recoleccion_en"] is not None


def test_llevar_al_embudo_201_y_luego_409_con_el_id_existente(cliente: TestClient) -> None:
    _recolectar(cliente)
    r = cliente.post(f"/oportunidades-externas/{CLAVE}/embudo")
    assert r.status_code == 201
    ids = r.json()
    assert set(ids) == {"prospecto_id", "oportunidad_id"}

    de_nuevo = cliente.post(f"/oportunidades-externas/{CLAVE}/embudo")
    assert de_nuevo.status_code == 409
    assert de_nuevo.json()["error"]["codigo"] == "oportunidad_externa_ya_en_embudo"
    assert ids["oportunidad_id"] in de_nuevo.json()["error"]["mensaje"]

    fila = cliente.get(f"/oportunidades-externas/{CLAVE}").json()
    assert fila["oportunidad_embudo_id"] == ids["oportunidad_id"]

    # Aparece en el embudo comercial, que sigue en su ruta de siempre.
    embudo = cliente.get(f"/oportunidades/{ids['oportunidad_id']}").json()
    assert embudo["etapa"] == "identificado"
    assert len(cliente.get("/oportunidades").json()) == 1
    assert cliente.get("/prospectos").json()[0]["canal"] == "mercado_publico"


def test_llevar_una_inexistente_es_404(cliente: TestClient) -> None:
    assert cliente.post("/oportunidades-externas/x:y/embudo").status_code == 404


def test_las_rutas_del_embudo_no_se_tocan(cliente: TestClient) -> None:
    assert cliente.get("/oportunidades").json() == []
    assert cliente.get("/oportunidades/inexistente").status_code == 404


def test_una_fuente_caida_degrada_sin_500() -> None:
    contenedor = contenedor_de_prueba(
        RepoEnMemoria(),
        fuentes_oportunidades=[
            FuenteOportunidadesCaida("mercadopublico"),
            FuenteOportunidadesFalsa(
                "getonboard_freelance", [una_externa(fuente="getonboard_freelance")]
            ),
        ],
    )
    with TestClient(crear_app(contenedor), raise_server_exceptions=False) as c:
        r = c.post("/recolecciones/oportunidades")
    assert r.status_code == 200
    assert [x["estado"] for x in r.json()["resultados"]] == ["error", "ok"]


def test_recolectar_en_curso_es_409_y_no_bloquea_la_de_ofertas() -> None:
    contenedor = contenedor_de_prueba(RepoEnMemoria())
    candado = contenedor.recolectar_oportunidades._candado
    with TestClient(crear_app(contenedor), raise_server_exceptions=False) as c:
        assert candado.acquire(blocking=False)
        try:
            r = c.post("/recolecciones/oportunidades")
            assert r.status_code == 409
            assert r.json()["error"]["codigo"] == "recoleccion_oportunidades_en_curso"
            assert c.post("/recolecciones").status_code == 200
        finally:
            candado.release()
