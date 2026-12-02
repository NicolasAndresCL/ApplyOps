"""Contract test de Himalayas contra respuestas reales recortadas (capturadas el 2026-12-02).

Refactor: Nicolás Cano Leal / Fecha: 2026-12-02
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest

from applyops.adapters.outbound.himalayas import FuenteHimalayas, mapear_oferta
from applyops.adapters.outbound.http_resiliente import ClienteHttpResiliente
from applyops.domain.errores import FuenteNoDisponibleError
from applyops.domain.oferta import Modalidad, Seniority

FIXTURE = Path(__file__).parents[1] / "fixtures" / "himalayas_search.json"


@pytest.fixture
def respuesta_real() -> dict[str, Any]:
    datos: dict[str, Any] = json.loads(FIXTURE.read_text(encoding="utf-8"))
    return datos


def _fuente(
    paginas: list[Any], max_paginas: int = 2
) -> tuple[FuenteHimalayas, list[httpx.Request]]:
    pedidos: list[httpx.Request] = []

    def manejar(request: httpx.Request) -> httpx.Response:
        pedidos.append(request)
        return httpx.Response(200, json=paginas[min(len(pedidos), len(paginas)) - 1])

    http = ClienteHttpResiliente(
        httpx.Client(transport=httpx.MockTransport(manejar)),
        "himalayas",
        intentos=1,
        dormir=lambda _: None,
    )
    return FuenteHimalayas(http, max_paginas=max_paginas), pedidos


def _job(respuesta: dict[str, Any], guid_final: str) -> dict[str, Any]:
    job: dict[str, Any] = next(j for j in respuesta["jobs"] if j["guid"].endswith(guid_final))
    return job


def test_el_fixture_tiene_la_forma_esperada(respuesta_real: dict[str, Any]) -> None:
    assert {"jobs", "totalCount", "limit"} <= set(respuesta_real)
    for campo in (
        "title", "companyName", "companySlug", "guid", "applicationLink", "minSalary",
        "maxSalary", "salaryPeriod", "currency", "seniority", "locationRestrictions",
        "description", "pubDate",
    ):  # fmt: skip
        assert campo in respuesta_real["jobs"][0], f"Himalayas ya no envía {campo!r}"


def test_mapea_una_oferta_real_con_sueldo_anual_en_usd(respuesta_real: dict[str, Any]) -> None:
    oferta = mapear_oferta(_job(respuesta_real, "domain-researcher-finance"))

    assert oferta.fuente == "himalayas"
    assert oferta.id_externo == "micro1:domain-researcher-finance"
    assert oferta.clave == "himalayas:micro1:domain-researcher-finance"
    assert "/" not in oferta.clave, "la clave viaja en rutas: no puede traer barras"
    assert oferta.titulo == "Domain Researcher, Finance"
    assert oferta.empresa == "micro1"
    # Condición de la API: el «Apply» usa applicationLink.
    assert oferta.url.startswith("https://himalayas.app/companies/micro1/jobs/")
    assert oferta.url.endswith("utm_source=api")
    assert oferta.modalidad is Modalidad.REMOTO
    assert (oferta.sueldo_min_usd, oferta.sueldo_max_usd) == (33333, 66667)  # 400 k y 800 k / 12
    assert oferta.seniority is Seniority.SEMI_SENIOR
    assert oferta.publicada_en == datetime.fromtimestamp(
        _job(respuesta_real, "domain-researcher-finance")["pubDate"], tz=UTC
    )
    assert "<" not in oferta.descripcion


def test_sueldo_por_hora_se_lleva_a_mensual(respuesta_real: dict[str, Any]) -> None:
    oferta = mapear_oferta(_job(respuesta_real, "ai-training-specialist-python-developer"))
    assert (oferta.sueldo_min_usd, oferta.sueldo_max_usd) == (15 * 160, 45 * 160)


def test_sueldo_en_otra_moneda_o_sin_moneda_no_se_publica(respuesta_real: dict[str, Any]) -> None:
    en_npr = _job(respuesta_real, "associate-data-scientist")
    assert (en_npr["minSalary"], en_npr["currency"]) == (120000, "NPR")
    oferta = mapear_oferta(en_npr)
    assert (oferta.sueldo_min_usd, oferta.sueldo_max_usd) == (None, None)
    sin_moneda = {**en_npr, "currency": None}
    assert mapear_oferta(sin_moneda).sueldo_min_usd is None


def test_periodo_desconocido_no_se_publica(respuesta_real: dict[str, Any]) -> None:
    job = {**_job(respuesta_real, "domain-researcher-finance"), "salaryPeriod": "weekly"}
    assert mapear_oferta(job).sueldo_min_usd is None


def test_restriccion_de_pais_es_remoto_local(respuesta_real: dict[str, Any]) -> None:
    oferta = mapear_oferta(_job(respuesta_real, "credito-2-csc-remoto"))
    assert (oferta.modalidad, oferta.paises) == (Modalidad.REMOTO_LOCAL, ("Brazil",))
    assert oferta.seniority is Seniority.SENIOR


def test_restriccion_que_incluye_chile_es_remoto_local_aceptable(
    respuesta_real: dict[str, Any],
) -> None:
    job = {
        **_job(respuesta_real, "abstria/jobs/software-developer"),
        "locationRestrictions": ["Chile", "Peru"],
    }
    oferta = mapear_oferta(job)
    assert (oferta.modalidad, oferta.paises) == (Modalidad.REMOTO_LOCAL, ("Chile", "Peru"))


def test_seniority_toma_el_menor_nivel(respuesta_real: dict[str, Any]) -> None:
    gerente = _job(respuesta_real, "installation-supplier-development-productivity")
    assert gerente["seniority"] == ["Manager", "Senior"]
    assert mapear_oferta(gerente).seniority is Seniority.SENIOR
    mixto = {**gerente, "seniority": ["Senior", "Mid-level"]}
    assert mapear_oferta(mixto).seniority is Seniority.SEMI_SENIOR
    assert mapear_oferta({**gerente, "seniority": ["Executive"]}).seniority is Seniority.EXPERTO
    assert mapear_oferta({**gerente, "seniority": ["???"]}).seniority is None
    assert mapear_oferta({**gerente, "seniority": None}).seniority is None


def test_id_externo_no_lleva_barras_ni_pasa_del_limite(respuesta_real: dict[str, Any]) -> None:
    job = _job(respuesta_real, "abstria/jobs/software-developer")
    assert mapear_oferta(job).id_externo == "abstria:software-developer"
    sin_empresa = {**job, "companySlug": None}
    assert mapear_oferta(sin_empresa).id_externo == "software-developer"
    largo = {**job, "guid": "https://himalayas.app/companies/x/jobs/" + "a" * 300}
    id_largo = mapear_oferta(largo).id_externo
    assert len(id_largo) == 32 and "/" not in id_largo
    barra_final = {**job, "guid": "https://himalayas.app/"}
    assert len(mapear_oferta(barra_final).id_externo) <= 200


def test_busca_con_la_busqueda_nativa_de_himalayas(respuesta_real: dict[str, Any]) -> None:
    respuesta_real["totalCount"] = len(respuesta_real["jobs"])
    fuente, pedidos = _fuente([respuesta_real])
    resultado = fuente.buscar("python")

    assert len(resultado.ofertas) == len(respuesta_real["jobs"])
    assert resultado.completa is True
    assert len(pedidos) == 1
    parametros = pedidos[0].url.params
    assert pedidos[0].url.path == "/jobs/api/search"
    assert dict(parametros) == {"q": "python", "worldwide": "true", "sort": "recent", "page": "1"}


def test_pagina_hasta_el_tope_y_declara_incompleto(respuesta_real: dict[str, Any]) -> None:
    assert respuesta_real["totalCount"] == 203
    fuente, pedidos = _fuente([respuesta_real], max_paginas=2)
    resultado = fuente.buscar("python")

    assert [p.url.params["page"] for p in pedidos] == ["1", "2"]
    assert resultado.completa is False


def test_pagina_hasta_agotar_las_paginas_y_es_completo(respuesta_real: dict[str, Any]) -> None:
    respuesta_real["totalCount"] = 30  # con 20 por página: 2 páginas
    fuente, pedidos = _fuente([respuesta_real], max_paginas=5)
    resultado = fuente.buscar("python")

    assert len(pedidos) == 2
    assert resultado.completa is True


def test_pagina_vacia_corta_la_paginacion(respuesta_real: dict[str, Any]) -> None:
    vacia = {**respuesta_real, "jobs": []}
    fuente, pedidos = _fuente([respuesta_real, vacia], max_paginas=5)
    resultado = fuente.buscar("python")
    assert len(pedidos) == 2
    assert len(resultado.ofertas) == len(respuesta_real["jobs"])


def test_sin_total_no_se_sabe_si_esta_completo(respuesta_real: dict[str, Any]) -> None:
    del respuesta_real["totalCount"]
    fuente, pedidos = _fuente([respuesta_real])
    assert fuente.buscar("python").completa is False
    assert len(pedidos) == 1


def test_oferta_con_forma_rara_se_omite_y_deja_incompleto(respuesta_real: dict[str, Any]) -> None:
    respuesta_real["totalCount"] = len(respuesta_real["jobs"])
    respuesta_real["jobs"][0]["title"] = None
    fuente, _ = _fuente([respuesta_real])
    resultado = fuente.buscar("python")
    assert len(resultado.ofertas) == len(respuesta_real["jobs"]) - 1
    assert resultado.completa is False


def test_respuesta_sin_jobs_es_un_cambio_de_contrato() -> None:
    fuente, _ = _fuente([{"otra": "cosa"}])
    with pytest.raises(FuenteNoDisponibleError, match="jobs"):
        fuente.buscar("python")
    fuente, _ = _fuente([["no", "es", "un", "objeto"]])
    with pytest.raises(FuenteNoDisponibleError):
        fuente.buscar("python")


def test_expirydate_pasa_a_vence_en_en_utc(respuesta_real: dict[str, Any]) -> None:
    job = _job(respuesta_real, "domain-researcher-finance")
    oferta = mapear_oferta(job)
    assert oferta.vence_en == datetime.fromtimestamp(job["expiryDate"], tz=UTC)
    assert mapear_oferta({**job, "expiryDate": None}).vence_en is None
    sin_campo = {k: v for k, v in job.items() if k != "expiryDate"}
    assert mapear_oferta(sin_campo).vence_en is None
