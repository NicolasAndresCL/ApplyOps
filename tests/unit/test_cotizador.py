"""Cotizador: `cotizar()` puro, catálogo YAML, propuesta y API.

Refactor: Nicolás Cano Leal / Fecha: 2026-11-29
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from applyops.adapters.outbound.catalogo_yaml import cargar_catalogo
from applyops.domain.errores import CotizacionInvalidaError
from applyops.domain.servicios.cotizacion import (
    Catalogo,
    Hito,
    Paquete,
    SeleccionCotizacion,
    cotizar,
)
from applyops.main import crear_app
from tests.fakes import CATALOGO_EJEMPLO, RepoEnMemoria, contenedor_de_prueba, un_catalogo


@pytest.fixture
def catalogo() -> Catalogo:
    return un_catalogo()


# --- cotizar() ---------------------------------------------------------------------------


def test_esencial_con_extra_y_plan_pro(catalogo: Catalogo) -> None:
    c = cotizar(catalogo, SeleccionCotizacion("esencial", ("integracion",), "pro"))
    assert [linea.monto_usd for linea in c.lineas] == [3000, 600]
    assert c.total_desarrollo_usd == 3600
    assert [h.monto_usd for h in c.hitos] == [1440, 1440, 720]
    assert (c.horas_min, c.horas_max) == (73, 83)
    assert c.tarifa_efectiva_usd == pytest.approx(43.4)
    assert c.mensual_usd == 500
    assert c.primer_anio_usd == 3600 + 12 * 500
    assert c.advertencias == ()


def test_descuento_que_baja_de_la_tarifa_minima_avisa(catalogo: Catalogo) -> None:
    c = cotizar(catalogo, SeleccionCotizacion("esencial", plan="basico", descuento_pct=20))
    assert (c.subtotal_usd, c.descuento_usd, c.total_desarrollo_usd) == (3000, 600, 2400)
    assert c.tarifa_efectiva_usd == pytest.approx(34.3)
    assert any("bajo el mínimo" in a for a in c.advertencias)


def test_sin_plan_avisa(catalogo: Catalogo) -> None:
    c = cotizar(catalogo, SeleccionCotizacion("profesional"))
    assert c.plan is None
    assert c.mensual_usd == 0
    assert any("Sin plan" in a for a in c.advertencias)


def test_los_hitos_suman_exactamente_el_total(catalogo: Catalogo) -> None:
    c = cotizar(catalogo, SeleccionCotizacion("mvp", descuento_pct=7))  # 1395: no divide parejo
    assert sum(h.monto_usd for h in c.hitos) == c.total_desarrollo_usd == 1395


def test_es_determinista(catalogo: Catalogo) -> None:
    s = SeleccionCotizacion("a_medida", ("migracion", "integracion", "integracion"), "estandar")
    assert cotizar(catalogo, s) == cotizar(catalogo, s)


@pytest.mark.parametrize(
    "seleccion",
    [
        SeleccionCotizacion("no-existe"),
        SeleccionCotizacion("mvp", extras=("nada",)),
        SeleccionCotizacion("mvp", plan="oro"),
    ],
)
def test_clave_inexistente(catalogo: Catalogo, seleccion: SeleccionCotizacion) -> None:
    with pytest.raises(CotizacionInvalidaError, match="No existe"):
        cotizar(catalogo, seleccion)


def test_invariantes_del_catalogo_y_la_seleccion() -> None:
    paquete = Paquete("p", "P", 1000, 10, 20, "2")
    with pytest.raises(CotizacionInvalidaError, match="sumar 100"):
        Catalogo((paquete,), (), (), (Hito("a", 50),), 45, 40)
    with pytest.raises(CotizacionInvalidaError, match="repetidas"):
        Catalogo((paquete, paquete), (), (), (Hito("a", 100),), 45, 40)
    with pytest.raises(CotizacionInvalidaError):
        Paquete("p", "P", 1000, 30, 20, "2")
    with pytest.raises(CotizacionInvalidaError, match="descuento"):
        SeleccionCotizacion("p", descuento_pct=50)


# --- Catálogo YAML -----------------------------------------------------------------------


def test_sin_catalogo_real_usa_el_ejemplo(tmp_path: Path) -> None:
    (tmp_path / "catalogo_servicios.example.yaml").write_text(
        CATALOGO_EJEMPLO.read_text(encoding="utf-8"), encoding="utf-8"
    )
    catalogo = cargar_catalogo(tmp_path / "catalogo_servicios.yaml")
    assert [p.clave for p in catalogo.paquetes] == ["mvp", "esencial", "profesional", "a_medida"]


def test_catalogo_inexistente_o_invalido(tmp_path: Path) -> None:
    with pytest.raises(CotizacionInvalidaError, match="No existe"):
        cargar_catalogo(tmp_path / "x.yaml")
    malo = tmp_path / "malo.yaml"
    malo.write_text("tarifa_hora_usd: 45\nclave_rara: 1\n", encoding="utf-8")
    with pytest.raises(CotizacionInvalidaError, match=r"malo\.yaml"):
        cargar_catalogo(malo)
    roto = tmp_path / "roto.yaml"
    roto.write_text("paquetes: [", encoding="utf-8")
    with pytest.raises(CotizacionInvalidaError, match="YAML mal formado"):
        cargar_catalogo(roto)


# --- API ---------------------------------------------------------------------------------


@pytest.fixture
def cliente() -> Iterator[TestClient]:
    with TestClient(
        crear_app(contenedor_de_prueba(RepoEnMemoria())), raise_server_exceptions=False
    ) as c:
        yield c


def _oportunidad(cliente: TestClient) -> str:
    p = cliente.post("/prospectos", json={"empresa": "Distribuidora Sur"}).json()
    o = cliente.post("/oportunidades", json={"prospecto_id": p["id"], "titulo": "Despachos"})
    return str(o.json()["id"])


def test_api_catalogo_y_simular(cliente: TestClient) -> None:
    catalogo = cliente.get("/catalogo").json()
    assert catalogo["tarifa_minima_usd"] == 40
    assert [h["porcentaje"] for h in catalogo["hitos"]] == [40, 40, 20]
    r = cliente.post("/cotizaciones/simular", json={"paquete": "esencial", "plan": "pro"})
    assert r.status_code == 200
    assert r.json()["total_desarrollo_usd"] == 3000
    assert r.json()["primer_anio_usd"] == 9000
    malo = cliente.post("/cotizaciones/simular", json={"paquete": "nada"})
    assert (malo.status_code, malo.json()["error"]["codigo"]) == (422, "cotizacion_invalida")
    fuera = cliente.post("/cotizaciones/simular", json={"paquete": "mvp", "descuento_pct": 90})
    assert fuera.status_code == 422


def test_api_guardar_ver_y_propuesta(cliente: TestClient) -> None:
    id = _oportunidad(cliente)
    sin = cliente.get(f"/oportunidades/{id}/cotizacion")
    assert (sin.status_code, sin.json()["error"]["codigo"]) == (404, "cotizacion_no_guardada")

    seleccion = {"paquete": "profesional", "extras": ["migracion"], "plan": "estandar"}
    guardada = cliente.put(f"/oportunidades/{id}/cotizacion", json=seleccion)
    assert guardada.status_code == 200
    assert guardada.json()["monto_estimado_usd"] == 5400
    assert guardada.json()["seleccion"]["paquete"] == "profesional"
    assert cliente.get(f"/oportunidades/{id}/cotizacion").json()["total_desarrollo_usd"] == 5400

    propuesta = cliente.get(f"/oportunidades/{id}/propuesta")
    assert propuesta.headers["content-type"].startswith("text/markdown")
    texto = propuesta.text
    assert "# Propuesta: Despachos" in texto
    assert "**Cliente:** Distribuidora Sur" in texto
    assert "| **Total desarrollo** | **5.400** |" in texto
    assert "- Al firmar: 40 % (USD 2.160)" in texto
    assert "plan Estándar" in texto
    assert "USD 45 por hora" in texto

    assert cliente.put("/oportunidades/nada/cotizacion", json=seleccion).status_code == 404
