"""Contract test de Remotive contra una respuesta real recortada (capturada el 2026-12-02).

Verifica la normalización (modalidad, países, sueldo), el filtro por consulta en el cliente, la
única descarga cacheada (su API pide máx. 4 consultas al día) y los casos de degradación.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-02
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest

from applyops.adapters.outbound.http_resiliente import ClienteHttpResiliente
from applyops.adapters.outbound.remotive import (
    INTERVALO_MINIMO_HORAS,
    SEGUNDOS_POR_HORA,
    FuenteRemotive,
    mapear_oferta,
)
from applyops.domain.errores import FuenteNoDisponibleError
from applyops.domain.oferta import Modalidad

FIXTURE = Path(__file__).parents[1] / "fixtures" / "remotive.json"


class RelojFalso:
    """Reloj monótono en segundos que avanza solo cuando el test lo pide."""

    def __init__(self) -> None:
        self.segundos = 1000.0

    def __call__(self) -> float:
        return self.segundos


@pytest.fixture
def respuesta_real() -> dict[str, Any]:
    datos: dict[str, Any] = json.loads(FIXTURE.read_text(encoding="utf-8"))
    # El recorte del fixture conserva el `total-job-count` original (16): se alinea con lo que trae.
    datos["total-job-count"] = len(datos["jobs"])
    return datos


def _fuente(
    cuerpo: Any, reloj: RelojFalso | None = None, estado: int = 200
) -> tuple[FuenteRemotive, list[httpx.Request]]:
    pedidos: list[httpx.Request] = []

    def manejar(request: httpx.Request) -> httpx.Response:
        pedidos.append(request)
        return httpx.Response(estado, json=cuerpo)

    http = ClienteHttpResiliente(
        httpx.Client(transport=httpx.MockTransport(manejar)),
        "remotive",
        intentos=1,
        dormir=lambda _: None,
    )
    return FuenteRemotive(http, reloj=reloj or RelojFalso()), pedidos


def test_el_fixture_tiene_la_forma_esperada(respuesta_real: dict[str, Any]) -> None:
    assert {"jobs", "job-count", "total-job-count", "0-legal-notice"} <= set(respuesta_real)
    for campo in (
        "id", "url", "title", "company_name", "tags", "publication_date",
        "candidate_required_location", "salary", "description",
    ):  # fmt: skip
        assert campo in respuesta_real["jobs"][0], f"Remotive ya no envía {campo!r}"


def test_mapea_una_oferta_real(respuesta_real: dict[str, Any]) -> None:
    oferta = mapear_oferta(respuesta_real["jobs"][0])

    assert oferta.fuente == "remotive"
    assert oferta.clave == "remotive:2091165"
    assert oferta.titulo == "Full-Stack Developer"
    assert oferta.empresa == "Fluence International, Inc."
    # Condición de la API: se enlaza a Remotive, nunca a la página de la empresa.
    assert oferta.url.startswith("https://remotive.com/remote-jobs/")
    assert "<" not in oferta.descripcion
    assert oferta.modalidad is Modalidad.REMOTO
    assert oferta.paises == ()
    assert (oferta.sueldo_min_usd, oferta.sueldo_max_usd) == (3500, 5000)
    assert oferta.publicada_en == datetime(2026, 11, 29, 18, 56, 57, tzinfo=UTC)
    assert oferta.seniority is None
    assert oferta.idioma is None


@pytest.mark.parametrize(
    ("indice", "modalidad", "paises"),
    [
        (0, Modalidad.REMOTO, ()),  # Worldwide
        (1, Modalidad.REMOTO_LOCAL, ("Europe", "EMEA", "Germany", "European")),
        (2, Modalidad.REMOTO, ()),  # «Americas, LATAM, Canada…»: LATAM incluye a Chile
        (3, Modalidad.REMOTO_LOCAL, ("United States",)),  # «USA» se unifica
        (5, Modalidad.REMOTO_LOCAL, ("United States", "Canada")),
        (7, Modalidad.REMOTO, ()),  # «LATAM, Europe, USA, Canada, APAC»
    ],
)
def test_modalidad_y_paises_segun_la_ubicacion_requerida(
    respuesta_real: dict[str, Any], indice: int, modalidad: Modalidad, paises: tuple[str, ...]
) -> None:
    oferta = mapear_oferta(respuesta_real["jobs"][indice])
    assert (oferta.modalidad, oferta.paises) == (modalidad, paises)


def test_ubicacion_vacia_o_ausente_es_remoto() -> None:
    base = {"id": 1, "title": "Dev", "url": "https://remotive.com/x", "salary": ""}
    assert mapear_oferta({**base, "candidate_required_location": ""}).modalidad is Modalidad.REMOTO
    assert mapear_oferta(base).modalidad is Modalidad.REMOTO


@pytest.mark.parametrize(
    ("indice", "esperado"),
    [
        (0, (3500, 5000)),  # «$3.5k–$5k/month»
        (1, (None, None)),  # sin sueldo
        (2, (4750, 5583)),  # «$57K - $67K»: sin periodo, anual
        (3, (2240, 2240)),  # «$14/hour»
        (6, (2942, 4333)),  # «$35,3k- $52k»: coma decimal
    ],
)
def test_sueldo_del_texto_libre(
    respuesta_real: dict[str, Any], indice: int, esperado: tuple[int | None, int | None]
) -> None:
    oferta = mapear_oferta(respuesta_real["jobs"][indice])
    assert (oferta.sueldo_min_usd, oferta.sueldo_max_usd) == esperado


def test_filtra_por_consulta_en_titulo_etiquetas_y_descripcion(
    respuesta_real: dict[str, Any],
) -> None:
    fuente, _ = _fuente(respuesta_real)

    def ids(consulta: str) -> set[str]:
        return {o.id_externo for o in fuente.buscar(consulta).ofertas}

    assert ids("docker") == {"2091165", "2069746"}
    assert ids("Rails") == {"2069746", "2091137"}  # sin distinguir mayúsculas
    assert ids("wordpress") == {"2091179", "1680495", "2091137"}  # título y etiquetas
    assert ids("xyzzy") == set()
    # Palabra completa: «pyth» no calza con «python».
    assert ids("pyth") == set()


def test_una_sola_descarga_atiende_todas_las_consultas(respuesta_real: dict[str, Any]) -> None:
    fuente, pedidos = _fuente(respuesta_real)
    for consulta in ("python", "docker", "rails", "data"):
        fuente.buscar(consulta)

    assert len(pedidos) == 1
    assert pedidos[0].url.params["category"] == "software-dev"
    assert pedidos[0].url.host == "remotive.com"


def test_la_descarga_se_repite_al_vencer_el_intervalo(respuesta_real: dict[str, Any]) -> None:
    reloj = RelojFalso()
    fuente, pedidos = _fuente(respuesta_real, reloj)
    fuente.buscar("python")
    reloj.segundos += INTERVALO_MINIMO_HORAS * SEGUNDOS_POR_HORA - 1
    fuente.buscar("docker")
    assert len(pedidos) == 1, "dentro del intervalo se reutiliza la descarga"

    reloj.segundos += 2
    fuente.buscar("docker")
    assert len(pedidos) == 2


def test_el_intervalo_minimo_respeta_el_limite_de_4_consultas_al_dia() -> None:
    http = ClienteHttpResiliente(httpx.Client(), "remotive")
    with pytest.raises(ValueError, match="4 consultas al día"):
        FuenteRemotive(http, intervalo_horas=5.9)


def test_resultado_completo_si_trajo_todo(respuesta_real: dict[str, Any]) -> None:
    fuente, _ = _fuente(respuesta_real)
    assert fuente.buscar("python").completa is True


def test_incompleto_si_remotive_tiene_mas_de_lo_que_trajo(respuesta_real: dict[str, Any]) -> None:
    respuesta_real["total-job-count"] = len(respuesta_real["jobs"]) + 40
    fuente, _ = _fuente(respuesta_real)
    assert fuente.buscar("python").completa is False


def test_oferta_con_forma_rara_se_omite_y_deja_el_resultado_incompleto(
    respuesta_real: dict[str, Any],
) -> None:
    respuesta_real["jobs"][1]["title"] = None
    respuesta_real["total-job-count"] = len(respuesta_real["jobs"])
    fuente, _ = _fuente(respuesta_real)
    resultado = fuente.buscar("docker")
    assert {o.id_externo for o in resultado.ofertas} == {"2091165", "2069746"}
    assert resultado.completa is False


def test_respuesta_sin_jobs_es_un_cambio_de_contrato() -> None:
    fuente, _ = _fuente({"otra": "cosa"})
    with pytest.raises(FuenteNoDisponibleError, match="jobs"):
        fuente.buscar("python")


def test_un_fallo_no_se_repite_en_el_mismo_ciclo_y_se_reintenta_despues() -> None:
    reloj = RelojFalso()
    fuente, pedidos = _fuente({}, reloj, estado=503)
    for _ in range(3):  # las consultas de un ciclo
        with pytest.raises(FuenteNoDisponibleError):
            fuente.buscar("python")
    assert len(pedidos) == 1

    reloj.segundos += 61
    with pytest.raises(FuenteNoDisponibleError):
        fuente.buscar("python")
    assert len(pedidos) == 2
