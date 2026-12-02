"""Contract test de Get on Board freelance contra una respuesta REAL capturada el 2026-12-02.

El fixture `tests/fixtures/getonboard_freelance.json` es un recorte de
`GET /api/v0/categories/{id}/jobs?expand=["company"]` (API pública, sin secretos): 4 encargos de
modalidad freelance (id 3) y 1 de tiempo completo (id 1) para probar el filtro. Si Get on Board
renumera las modalidades o cambia la forma, este test falla al actualizar el fixture.

Congela: el filtro por `modality.data.id == 3` en el cliente (el servidor no filtra), el mapeo a
`OportunidadExterna`, la degradación por categoría y que el resultado queda incompleto si una
categoría se corta por el tope de páginas.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-02
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from applyops.adapters.outbound.getonboard_freelance import (
    CATEGORIAS,
    MODALIDAD_FREELANCE_ID,
    FuenteGetOnBoardFreelance,
    mapear_oportunidad,
)
from applyops.adapters.outbound.http_resiliente import ClienteHttpResiliente
from applyops.domain.errores import FuenteNoDisponibleError

FIXTURE = Path(__file__).parents[1] / "fixtures" / "getonboard_freelance.json"


@pytest.fixture
def respuesta_real() -> dict[str, Any]:
    datos: dict[str, Any] = json.loads(FIXTURE.read_text(encoding="utf-8"))
    return datos


def _fuente(
    manejar: Any, categorias: tuple[str, ...] = ("programming",), max_paginas: int = 8
) -> tuple[FuenteGetOnBoardFreelance, list[httpx.Request]]:
    pedidos: list[httpx.Request] = []

    def envoltorio(request: httpx.Request) -> httpx.Response:
        pedidos.append(request)
        return manejar(request)

    http = ClienteHttpResiliente(
        httpx.Client(transport=httpx.MockTransport(envoltorio)),
        "getonboard_freelance",
        dormir=lambda _: None,
    )
    return FuenteGetOnBoardFreelance(http, categorias=categorias, max_paginas=max_paginas), pedidos


def test_el_fixture_tiene_la_forma_esperada(respuesta_real: dict[str, Any]) -> None:
    assert set(respuesta_real) == {"data", "meta"}
    for item in respuesta_real["data"]:
        atributos = item["attributes"]
        for campo in ("title", "modality", "max_salary", "published_at", "company", "description"):
            assert campo in atributos, f"Get on Board ya no envía {campo!r}"
        assert atributos["modality"]["data"]["id"] in (1, 3)
    modalidades = [i["attributes"]["modality"]["data"]["id"] for i in respuesta_real["data"]]
    assert modalidades.count(MODALIDAD_FREELANCE_ID) == 4


def test_mapea_un_encargo_real(respuesta_real: dict[str, Any]) -> None:
    oportunidad = mapear_oportunidad(respuesta_real["data"][1])
    assert oportunidad.fuente == "getonboard_freelance"
    assert oportunidad.id_externo == respuesta_real["data"][1]["id"]
    assert oportunidad.clave == f"getonboard_freelance:{oportunidad.id_externo}"
    assert oportunidad.titulo == "DevOps (a Demanda, Híbrido)"
    assert oportunidad.comprador == "Lisit"
    assert oportunidad.tipo == "freelance"
    assert oportunidad.cierra_en is None, "la API no trae fecha de cierre"
    assert oportunidad.region is None
    assert oportunidad.publicada_en is not None
    assert oportunidad.url.startswith("https://www.getonbrd.com/jobs/")
    assert "<" not in oportunidad.descripcion, "se quitan las etiquetas HTML"


def test_sin_sueldo_publicado_monto_y_moneda_quedan_vacios(
    respuesta_real: dict[str, Any],
) -> None:
    oportunidad = mapear_oportunidad(respuesta_real["data"][0])
    assert (oportunidad.monto, oportunidad.moneda) == (None, None)


def test_con_sueldo_maximo_monto_es_usd_sin_convertir(respuesta_real: dict[str, Any]) -> None:
    item = copy.deepcopy(respuesta_real["data"][0])
    item["attributes"]["max_salary"] = 2500
    item["attributes"]["min_salary"] = 1500
    oportunidad = mapear_oportunidad(item)
    assert (oportunidad.monto, oportunidad.moneda) == (2500.0, "USD")


def test_deja_solo_los_freelance_y_los_deduplica(respuesta_real: dict[str, Any]) -> None:
    fuente, pedidos = _fuente(
        lambda _: httpx.Response(200, json=respuesta_real), categorias=("programming", "mobile")
    )

    resultado = fuente.buscar()

    assert resultado.completa is True
    assert len(resultado.oportunidades) == 4, (
        "el de tiempo completo no entra; los repetidos se unen"
    )
    assert {o.tipo for o in resultado.oportunidades} == {"freelance"}
    assert [p.url.path for p in pedidos] == [
        "/api/v0/categories/programming/jobs",
        "/api/v0/categories/mobile/jobs",
    ]
    assert pedidos[0].url.params["per_page"] == "50"
    assert pedidos[0].url.params["expand"] == '["company"]'
    assert pedidos[0].headers["user-agent"] != "", "lleva un User-Agent (genérico, sin datos)"


def test_las_categorias_por_defecto_son_las_de_tecnologia() -> None:
    assert "programming" in CATEGORIAS
    assert "sysadmin-devops-qa" in CATEGORIAS
    assert "mobile-developer" in CATEGORIAS
    assert "data-science-analytics" in CATEGORIAS
    assert MODALIDAD_FREELANCE_ID == 3


def test_el_cliente_no_necesita_credenciales() -> None:
    fuente, _ = _fuente(
        lambda _: httpx.Response(200, json={"data": [], "meta": {"total_pages": 1}})
    )
    assert fuente.configurada is True
    assert fuente.nombre == "getonboard_freelance"


def test_pagina_hasta_la_ultima(respuesta_real: dict[str, Any]) -> None:
    def manejar(request: httpx.Request) -> httpx.Response:
        pagina = int(request.url.params["page"])
        cuerpo = copy.deepcopy(respuesta_real)
        cuerpo["meta"]["total_pages"] = 2
        for item in cuerpo["data"]:
            item["id"] = f"{item['id']}-p{pagina}"
        return httpx.Response(200, json=cuerpo)

    fuente, pedidos = _fuente(manejar)
    resultado = fuente.buscar()
    assert len(pedidos) == 2
    assert len(resultado.oportunidades) == 8
    assert resultado.completa is True


def test_el_tope_de_paginas_deja_el_resultado_incompleto(respuesta_real: dict[str, Any]) -> None:
    def manejar(request: httpx.Request) -> httpx.Response:
        cuerpo = copy.deepcopy(respuesta_real)
        cuerpo["meta"]["total_pages"] = 6
        pagina = request.url.params["page"]
        for item in cuerpo["data"]:
            item["id"] = f"{item['id']}-p{pagina}"
        return httpx.Response(200, json=cuerpo)

    fuente, pedidos = _fuente(manejar, max_paginas=3)
    resultado = fuente.buscar()
    assert len(pedidos) == 3
    assert resultado.completa is False
    assert "tope" in resultado.motivo


def test_paginacion_ilegible_es_incompleta(respuesta_real: dict[str, Any]) -> None:
    respuesta_real["meta"] = {}
    fuente, _ = _fuente(lambda _: httpx.Response(200, json=respuesta_real))
    resultado = fuente.buscar()
    assert resultado.completa is False
    assert "paginación ilegible" in resultado.motivo
    assert len(resultado.oportunidades) == 4


def test_una_categoria_caida_degrada_sin_tumbar_a_las_otras(
    respuesta_real: dict[str, Any],
) -> None:
    def manejar(request: httpx.Request) -> httpx.Response:
        if "devops" in request.url.path:
            return httpx.Response(404)
        return httpx.Response(200, json=respuesta_real)

    fuente, _ = _fuente(manejar, categorias=("programming", "sysadmin-devops-qa"))
    resultado = fuente.buscar()
    assert len(resultado.oportunidades) == 4
    assert resultado.completa is False
    assert "sysadmin-devops-qa" in resultado.motivo


def test_si_ninguna_categoria_responde_es_un_error_de_la_fuente() -> None:
    fuente, _ = _fuente(lambda _: httpx.Response(404), categorias=("programming", "mobile"))
    with pytest.raises(FuenteNoDisponibleError, match="ninguna categoría respondió"):
        fuente.buscar()


def test_un_encargo_con_forma_rara_se_omite_y_el_resto_se_guarda(
    respuesta_real: dict[str, Any],
) -> None:
    respuesta_real["data"][0]["attributes"]["title"] = None
    fuente, _ = _fuente(lambda _: httpx.Response(200, json=respuesta_real))
    resultado = fuente.buscar()
    assert len(resultado.oportunidades) == 3
    assert resultado.completa is False


def test_lo_que_no_se_puede_leer_no_es_freelance(respuesta_real: dict[str, Any]) -> None:
    respuesta_real["data"] = [
        "basura",
        {"id": "x", "attributes": "no es objeto"},
        {"id": "y", "attributes": {"modality": None}},
        {"id": "z", "attributes": {"modality": {"data": {}}}},
        respuesta_real["data"][1],
    ]
    fuente, _ = _fuente(lambda _: httpx.Response(200, json=respuesta_real))
    resultado = fuente.buscar()
    assert len(resultado.oportunidades) == 1
    assert resultado.completa is True


def test_respuesta_sin_data_es_error_de_la_fuente() -> None:
    fuente, _ = _fuente(lambda _: httpx.Response(200, json={"error": "x"}))
    with pytest.raises(FuenteNoDisponibleError):
        fuente.buscar()
