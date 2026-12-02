"""Contract tests de Greenhouse, Lever y Ashby contra respuestas reales recortadas (2026-12-02).

Cubre la normalización de cada ATS (modalidad, países, sueldo, fecha), el filtro por consulta en el
cliente, la descarga única por empresa con su TTL y la degradación cuando una empresa cae.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-02
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest

from applyops.adapters.outbound.ats import (
    TTL_SEGUNDOS,
    FuenteAshby,
    FuenteGreenhouse,
    FuenteLever,
)
from applyops.adapters.outbound.http_resiliente import ClienteHttpResiliente
from applyops.domain.empresas import EmpresaObjetivo, ProveedorAts
from applyops.domain.errores import FuenteNoDisponibleError
from applyops.domain.oferta import Modalidad, Oferta

FIXTURES = Path(__file__).parents[1] / "fixtures"
GITLAB = EmpresaObjetivo("GitLab", ProveedorAts.GREENHOUSE, "gitlab")
SPOTIFY = EmpresaObjetivo("Spotify", ProveedorAts.LEVER, "spotify")
RAMP = EmpresaObjetivo("Ramp", ProveedorAts.ASHBY, "ramp")


class RelojFalso:
    def __init__(self) -> None:
        self.segundos = 1000.0

    def __call__(self) -> float:
        return self.segundos


def _cargar(nombre: str) -> Any:
    return json.loads((FIXTURES / nombre).read_text(encoding="utf-8"))


def _http(
    respuestas: Callable[[httpx.Request], httpx.Response],
) -> tuple[ClienteHttpResiliente, list[httpx.Request]]:
    pedidos: list[httpx.Request] = []

    def manejar(request: httpx.Request) -> httpx.Response:
        pedidos.append(request)
        return respuestas(request)

    http = ClienteHttpResiliente(
        httpx.Client(transport=httpx.MockTransport(manejar)),
        "ats",
        intentos=1,
        dormir=lambda _: None,
    )
    return http, pedidos


def _por_id(ofertas: list[Oferta]) -> dict[str, Oferta]:
    return {o.id_externo: o for o in ofertas}


# ---------------------------------------------------------------------------------------------
# Greenhouse
# ---------------------------------------------------------------------------------------------


@pytest.fixture
def greenhouse() -> dict[str, Any]:
    datos: dict[str, Any] = _cargar("greenhouse_board.json")
    return datos


def _fuente_greenhouse(cuerpo: Any, **kwargs: Any) -> tuple[FuenteGreenhouse, list[httpx.Request]]:
    http, pedidos = _http(lambda _: httpx.Response(200, json=cuerpo))
    return FuenteGreenhouse(http, [GITLAB], **kwargs), pedidos


def test_greenhouse_el_fixture_tiene_la_forma_esperada(greenhouse: dict[str, Any]) -> None:
    for campo in ("id", "title", "absolute_url", "location", "content", "departments"):
        assert campo in greenhouse["jobs"][0], f"Greenhouse ya no envía {campo!r}"
    assert "name" in greenhouse["jobs"][0]["location"]


def test_greenhouse_mapea_ofertas_reales(greenhouse: dict[str, Any]) -> None:
    fuente, pedidos = _fuente_greenhouse(greenhouse)
    ofertas = _por_id(fuente.buscar("gitlab").ofertas)

    primera = ofertas["8771512002"]
    assert primera.fuente == "greenhouse"
    assert primera.clave == "greenhouse:8771512002"
    assert primera.titulo == "Backend Engineer, GitLab Orbit"
    assert primera.empresa == "GitLab", "la empresa es el nombre del YAML"
    assert primera.url == "https://job-boards.greenhouse.io/gitlab/jobs/8771512002"
    assert primera.publicada_en == datetime(2026, 10, 23, 22, 47, 7, tzinfo=UTC)
    # `content` viene con HTML escapado: ya no debe quedar ni escapado ni sin escapar.
    assert "&lt;" not in primera.descripcion
    assert "<" not in primera.descripcion
    assert primera.descripcion.startswith("GitLab is the intelligent orchestration platform")
    assert len(pedidos) == 1
    assert pedidos[0].url.path == "/v1/boards/gitlab/jobs"
    assert pedidos[0].url.params["content"] == "true"


@pytest.mark.parametrize(
    ("id_externo", "modalidad", "paises"),
    [
        ("8771512002", Modalidad.REMOTO_LOCAL, ("Canada", "United States")),
        ("8932282002", Modalidad.REMOTO_LOCAL, ("United States",)),
        ("8532272002", Modalidad.REMOTO_LOCAL, ("North America",)),  # región que no incluye Chile
        ("8950909002", Modalidad.REMOTO, ()),  # «Remote» a secas
        ("8943636002", Modalidad.DESCONOCIDA, ()),  # «Bangalore, India»: sin «remote»
        (
            "8916753002",
            Modalidad.REMOTO_LOCAL,
            ("Ireland", "France", "Germany", "Spain", "United Kingdom"),  # «Remote Ireland; …»
        ),
    ],
)
def test_greenhouse_modalidad_segun_la_ubicacion(
    greenhouse: dict[str, Any], id_externo: str, modalidad: Modalidad, paises: tuple[str, ...]
) -> None:
    fuente, _ = _fuente_greenhouse(greenhouse)
    oferta = _por_id(fuente.buscar("gitlab").ofertas)[id_externo]
    assert (oferta.modalidad, oferta.paises) == (modalidad, paises)


def test_greenhouse_anywhere_y_worldwide_son_remoto(greenhouse: dict[str, Any]) -> None:
    for ubicacion in ("Anywhere", "Worldwide", "Remote - Anywhere"):
        greenhouse["jobs"][0]["location"]["name"] = ubicacion
        fuente, _ = _fuente_greenhouse(greenhouse)
        oferta = _por_id(fuente.buscar("gitlab").ofertas)["8771512002"]
        assert (oferta.modalidad, oferta.paises) == (Modalidad.REMOTO, ()), ubicacion


def test_greenhouse_filtra_por_titulo_departamento_y_descripcion(
    greenhouse: dict[str, Any],
) -> None:
    fuente, _ = _fuente_greenhouse(greenhouse)

    def ids(consulta: str) -> set[str]:
        return {o.id_externo for o in fuente.buscar(consulta).ofertas}

    assert ids("backend") == {"8771512002"}  # título
    assert {"8532272002", "8950909002", "8932282002"} <= ids("sales development")  # departamento
    assert ids("xyzzy") == set()


def test_greenhouse_descarga_el_tablero_una_vez_por_ciclo_y_otra_al_vencer_el_ttl(
    greenhouse: dict[str, Any],
) -> None:
    reloj = RelojFalso()
    fuente, pedidos = _fuente_greenhouse(greenhouse, reloj=reloj)
    for consulta in ("python", "backend", "devops"):
        fuente.buscar(consulta)
    assert len(pedidos) == 1

    reloj.segundos += TTL_SEGUNDOS + 1
    fuente.buscar("python")
    assert len(pedidos) == 2


def test_greenhouse_oferta_rara_se_omite_y_deja_incompleto(greenhouse: dict[str, Any]) -> None:
    greenhouse["jobs"][0]["title"] = None
    fuente, _ = _fuente_greenhouse(greenhouse)
    resultado = fuente.buscar("gitlab")
    assert "8771512002" not in _por_id(resultado.ofertas)
    assert resultado.completa is False


def test_greenhouse_resultado_completo_si_todo_responde(greenhouse: dict[str, Any]) -> None:
    fuente, _ = _fuente_greenhouse(greenhouse)
    assert fuente.buscar("gitlab").completa is True


def test_greenhouse_cambio_de_contrato_cuenta_como_empresa_caida(
    greenhouse: dict[str, Any],
) -> None:
    fuente, _ = _fuente_greenhouse({"sin": "jobs"})
    with pytest.raises(FuenteNoDisponibleError, match="ninguna empresa"):
        fuente.buscar("python")


def test_cada_fuente_solo_sigue_las_empresas_de_su_proveedor() -> None:
    http, _ = _http(lambda _: httpx.Response(200, json={"jobs": []}))
    todas = [GITLAB, SPOTIFY, RAMP]
    assert FuenteGreenhouse(http, todas).empresas == (GITLAB,)
    assert FuenteLever(http, todas).empresas == (SPOTIFY,)
    assert FuenteAshby(http, todas).empresas == (RAMP,)
    assert FuenteGreenhouse(http, [SPOTIFY]).empresas == ()


def test_fuente_sin_empresas_devuelve_vacio_y_completo() -> None:
    http, pedidos = _http(lambda _: httpx.Response(200, json={}))
    resultado = FuenteGreenhouse(http, []).buscar("python")
    assert (resultado.ofertas, resultado.completa) == ([], True)
    assert pedidos == []


def test_una_empresa_caida_no_tumba_a_las_demas(greenhouse: dict[str, Any]) -> None:
    caida = EmpresaObjetivo("Caída", ProveedorAts.GREENHOUSE, "caida")

    def responder(request: httpx.Request) -> httpx.Response:
        if "/caida/" in request.url.path:
            return httpx.Response(503)
        return httpx.Response(200, json=greenhouse)

    http, pedidos = _http(responder)
    fuente = FuenteGreenhouse(http, [caida, GITLAB])
    resultado = fuente.buscar("gitlab")

    assert "8771512002" in _por_id(resultado.ofertas)
    assert resultado.completa is False, "con una empresa caída no se puede vencer nada"
    # La caída no se vuelve a pedir en las demás consultas del mismo ciclo.
    fuente.buscar("backend")
    assert [p.url.path for p in pedidos].count("/v1/boards/caida/jobs") == 1


def test_si_caen_todas_las_empresas_la_fuente_falla() -> None:
    http, _ = _http(lambda _: httpx.Response(503))
    with pytest.raises(FuenteNoDisponibleError, match="ninguna empresa objetivo respondió"):
        FuenteGreenhouse(http, [GITLAB]).buscar("python")


def test_el_slug_se_codifica_en_la_url() -> None:
    http, pedidos = _http(lambda _: httpx.Response(200, json={"jobs": []}))
    raro = EmpresaObjetivo("Rara", ProveedorAts.GREENHOUSE, "a b/c?d")
    FuenteGreenhouse(http, [raro]).buscar("python")
    assert pedidos[0].url.raw_path.startswith(b"/v1/boards/a%20b%2Fc%3Fd/jobs")


# ---------------------------------------------------------------------------------------------
# Lever
# ---------------------------------------------------------------------------------------------


@pytest.fixture
def lever() -> list[dict[str, Any]]:
    datos: list[dict[str, Any]] = _cargar("lever_postings.json")
    return datos


def _fuente_lever(cuerpo: Any, **kwargs: Any) -> tuple[FuenteLever, list[httpx.Request]]:
    http, pedidos = _http(lambda _: httpx.Response(200, json=cuerpo))
    return FuenteLever(http, [SPOTIFY], **kwargs), pedidos


def test_lever_el_fixture_tiene_la_forma_esperada(lever: list[dict[str, Any]]) -> None:
    for campo in ("id", "text", "hostedUrl", "workplaceType", "country", "categories", "createdAt"):
        assert campo in lever[0], f"Lever ya no envía {campo!r}"


def test_lever_mapea_una_oferta_real_con_sueldo(lever: list[dict[str, Any]]) -> None:
    fuente, pedidos = _fuente_lever(lever)
    oferta = _por_id(fuente.buscar("accounting").ofertas)[lever[0]["id"]]

    assert oferta.fuente == "lever"
    assert oferta.empresa == "Spotify"
    assert oferta.url == lever[0]["hostedUrl"]
    assert (oferta.sueldo_min_usd, oferta.sueldo_max_usd) == (6304, 7880)  # 75.645–94.556 al año
    assert oferta.publicada_en == datetime.fromtimestamp(lever[0]["createdAt"] / 1000, tz=UTC)
    assert "<" not in oferta.descripcion
    assert pedidos[0].url.path == "/v0/postings/spotify"
    assert pedidos[0].url.params["mode"] == "json"


def test_lever_la_descripcion_incluye_las_secciones(lever: list[dict[str, Any]]) -> None:
    fuente, _ = _fuente_lever(lever)
    oferta = _por_id(fuente.buscar("spotify").ofertas)[lever[1]["id"]]
    assert lever[1]["lists"][0]["text"] in oferta.descripcion


@pytest.mark.parametrize(
    ("indice", "modalidad", "paises"),
    [
        (1, Modalidad.HIBRIDO, ("United States",)),
        (2, Modalidad.HIBRIDO, ("United Kingdom",)),
        (4, Modalidad.REMOTO_LOCAL, ("United States",)),  # remoto sin «remote» en la ubicación
        (6, Modalidad.PRESENCIAL, ("Germany",)),
    ],
)
def test_lever_modalidad_segun_workplace_type(
    lever: list[dict[str, Any]], indice: int, modalidad: Modalidad, paises: tuple[str, ...]
) -> None:
    fuente, _ = _fuente_lever(lever)
    oferta = _por_id(fuente.buscar("spotify").ofertas)[lever[indice]["id"]]
    assert (oferta.modalidad, oferta.paises) == (modalidad, paises)


def test_lever_remoto_con_ubicacion_explicita_y_remoto_sin_pais(
    lever: list[dict[str, Any]],
) -> None:
    remoto = {
        **lever[4],
        "categories": {**lever[4]["categories"], "allLocations": ["Remote, Canada"]},
    }
    fuente, _ = _fuente_lever([remoto])
    oferta = fuente.buscar("spotify").ofertas[0]
    assert (oferta.modalidad, oferta.paises) == (Modalidad.REMOTO_LOCAL, ("Canada",))

    sin_pais = {**lever[4], "country": None, "categories": {"allLocations": []}}
    fuente, _ = _fuente_lever([sin_pais])
    oferta = fuente.buscar("spotify").ofertas[0]
    assert (oferta.modalidad, oferta.paises) == (Modalidad.REMOTO, ())


def test_lever_tipo_desconocido_es_desconocida(lever: list[dict[str, Any]]) -> None:
    fuente, _ = _fuente_lever([{**lever[1], "workplaceType": "unspecified"}])
    assert fuente.buscar("spotify").ofertas[0].modalidad is Modalidad.DESCONOCIDA


@pytest.mark.parametrize(
    "rango",
    [
        {"min": 90000, "max": 120000, "currency": "EUR", "interval": "per-year-salary"},
        {"min": 90000, "max": 120000, "currency": "USD", "interval": "per-week-salary"},
        "no es un objeto",
    ],
)
def test_lever_sueldo_en_otra_moneda_o_periodo_no_se_publica(
    lever: list[dict[str, Any]], rango: Any
) -> None:
    fuente, _ = _fuente_lever([{**lever[0], "salaryRange": rango}])
    oferta = fuente.buscar("accounting").ofertas[0]
    assert (oferta.sueldo_min_usd, oferta.sueldo_max_usd) == (None, None)


def test_lever_filtra_por_titulo_y_equipo(lever: list[dict[str, Any]]) -> None:
    fuente, _ = _fuente_lever(lever)
    assert {o.titulo for o in fuente.buscar("royalty").ofertas} == {"Analyst, Royalty Operations"}
    assert len(fuente.buscar("platform").ofertas) >= 3  # el equipo «Platform»
    assert fuente.buscar("xyzzy").ofertas == []


def test_lever_respuesta_que_no_es_lista_es_cambio_de_contrato() -> None:
    fuente, _ = _fuente_lever({"error": "x"})
    with pytest.raises(FuenteNoDisponibleError):
        fuente.buscar("python")


# ---------------------------------------------------------------------------------------------
# Ashby
# ---------------------------------------------------------------------------------------------


@pytest.fixture
def ashby() -> dict[str, Any]:
    datos: dict[str, Any] = _cargar("ashby_board.json")
    return datos


def _fuente_ashby(cuerpo: Any, **kwargs: Any) -> tuple[FuenteAshby, list[httpx.Request]]:
    http, pedidos = _http(lambda _: httpx.Response(200, json=cuerpo))
    return FuenteAshby(http, [RAMP], **kwargs), pedidos


def test_ashby_el_fixture_tiene_la_forma_esperada(ashby: dict[str, Any]) -> None:
    for campo in ("id", "title", "jobUrl", "workplaceType", "isRemote", "isListed", "location"):
        assert campo in ashby["jobs"][0], f"Ashby ya no envía {campo!r}"
    assert "summaryComponents" in ashby["jobs"][0]["compensation"]


def test_ashby_mapea_una_oferta_real_con_sueldo(ashby: dict[str, Any]) -> None:
    fuente, pedidos = _fuente_ashby(ashby)
    oferta = _por_id(fuente.buscar("security").ofertas)["34413f8d-26bf-4bbc-8ade-eb309a0e2245"]

    assert oferta.fuente == "ashby"
    assert oferta.empresa == "Ramp"
    assert oferta.titulo == "Software Engineer, Security, Cloud", "se recorta el espacio inicial"
    assert oferta.url == "https://jobs.ashbyhq.com/ramp/34413f8d-26bf-4bbc-8ade-eb309a0e2245"
    assert (oferta.sueldo_min_usd, oferta.sueldo_max_usd) == (17617, 24217)  # 211,4 k–290,6 k / 12
    assert oferta.publicada_en == datetime(2026, 4, 7, 17, 12, 35, 753000, tzinfo=UTC)
    assert pedidos[0].url.path == "/posting-api/job-board/ramp"
    assert pedidos[0].url.params["includeCompensation"] == "true"


@pytest.mark.parametrize(
    ("prefijo", "modalidad", "paises"),
    [
        ("34413f8d", Modalidad.HIBRIDO, ("United States",)),  # Hybrid, dirección «USA»
        ("d84bbf19", Modalidad.REMOTO_LOCAL, ("United States",)),  # Remote con «Remote (US)»
        ("c63ba7d7", Modalidad.REMOTO_LOCAL, ("United States", "Canada")),
        ("3f94674f", Modalidad.PRESENCIAL, ("Canada",)),
    ],
)
def test_ashby_modalidad_segun_workplace_type(
    ashby: dict[str, Any], prefijo: str, modalidad: Modalidad, paises: tuple[str, ...]
) -> None:
    fuente, _ = _fuente_ashby(ashby)
    ofertas = fuente.buscar("a").ofertas + fuente.buscar("account").ofertas
    oferta = next(o for o in ofertas if o.id_externo.startswith(prefijo))
    assert (oferta.modalidad, oferta.paises) == (modalidad, paises)


def test_ashby_sin_workplace_type_usa_is_remote(ashby: dict[str, Any]) -> None:
    base = {k: v for k, v in ashby["jobs"][0].items() if k != "workplaceType"}
    fuente, _ = _fuente_ashby({"jobs": [{**base, "isRemote": True}]})
    assert fuente.buscar("software").ofertas[0].modalidad is Modalidad.REMOTO_LOCAL
    fuente, _ = _fuente_ashby({"jobs": [{**base, "isRemote": False}]})
    assert fuente.buscar("software").ofertas[0].modalidad is Modalidad.PRESENCIAL
    sin_dato = {k: v for k, v in base.items() if k != "isRemote"}
    fuente, _ = _fuente_ashby({"jobs": [sin_dato]})
    assert fuente.buscar("software").ofertas[0].modalidad is Modalidad.DESCONOCIDA


def test_ashby_ignora_las_ofertas_no_listadas(ashby: dict[str, Any]) -> None:
    ashby["jobs"][0]["isListed"] = False
    fuente, _ = _fuente_ashby(ashby)
    resultado = fuente.buscar("security")
    assert all(not o.id_externo.startswith("34413f8d") for o in resultado.ofertas)
    assert resultado.completa is True, "ocultar una oferta no es un resultado parcial"


def test_ashby_sueldo_solo_en_usd_y_con_periodo_conocido(ashby: dict[str, Any]) -> None:
    def con_componente(**campos: Any) -> dict[str, Any]:
        componente = {
            "compensationType": "Salary", "interval": "1 YEAR", "currencyCode": "USD",
            "minValue": 120000, "maxValue": 180000,
        } | campos  # fmt: skip
        return {**ashby["jobs"][0], "compensation": {"summaryComponents": [componente]}}

    def sueldo(job: dict[str, Any]) -> tuple[int | None, int | None]:
        fuente, _ = _fuente_ashby({"jobs": [job]})
        oferta = fuente.buscar("security").ofertas[0]
        return oferta.sueldo_min_usd, oferta.sueldo_max_usd

    assert sueldo(con_componente()) == (10000, 15000)
    assert sueldo(con_componente(interval="1 MONTH", minValue=5000, maxValue=7000)) == (5000, 7000)
    assert sueldo(con_componente(interval="1 HOUR", minValue=50, maxValue=70)) == (8000, 11200)
    assert sueldo(con_componente(currencyCode="CAD")) == (None, None)
    assert sueldo(con_componente(interval="NONE")) == (None, None)
    assert sueldo(con_componente(compensationType="EquityPercentage")) == (None, None)
    assert sueldo({**ashby["jobs"][0], "compensation": None}) == (None, None)


def test_ashby_filtra_por_titulo_departamento_y_equipo(ashby: dict[str, Any]) -> None:
    fuente, _ = _fuente_ashby(ashby)
    assert {o.id_externo[:8] for o in fuente.buscar("compliance").ofertas} >= {"6b8f241c"}
    assert fuente.buscar("xyzzy").ofertas == []
