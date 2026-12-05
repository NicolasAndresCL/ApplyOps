"""Utilidades compartidas por las fuentes nuevas: sueldos, ubicación, texto, caché y mapeo.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-02
"""

from __future__ import annotations

from typing import Any

import pytest

from applyops.adapters.outbound.cache_ttl import CacheTtl
from applyops.adapters.outbound.mapeo import mapear_seguro
from applyops.adapters.outbound.sueldos import (
    HORAS_POR_MES,
    Periodo,
    a_mensual_usd,
    parsear_sueldo_texto,
    rango_mensual_usd,
)
from applyops.adapters.outbound.texto import (
    calza_consulta,
    texto_de_busqueda,
    texto_plano,
    texto_plano_escapado,
)
from applyops.adapters.outbound.ubicacion import (
    modalidad_remota,
    nombre_pais,
    pais_de_codigo,
    pais_de_nombre,
    territorios_remotos,
)
from applyops.domain.errores import FuenteNoDisponibleError, OfertaInvalidaError
from applyops.domain.oferta import Modalidad

# ---------------------------------------------------------------------------------------------
# Sueldos
# ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("$3.5k–$5k/month", (3500, 5000)),
        ("$57K - $67K", (4750, 5583)),  # sin periodo y ≥ 10.000: anual
        ("$14/hour", (2240, 2240)),
        ("$14 - $20/hour", (2240, 3200)),
        ("$50-$75 /hour", (8000, 12000)),
        ("$170k - $200k", (14167, 16667)),
        ("$85k - $155k", (7083, 12917)),
        ("$35,3k- $52k", (2942, 4333)),  # coma decimal con k
        ("$20k -$35k", (1667, 2917)),
        ("$80,000 - $100,000/year", (6667, 8333)),  # coma de miles
        ("$1.500 /month", (1500, 1500)),  # punto de miles
        ("USD 4000", (4000, 4000)),  # sin periodo y < 10.000: mensual
        ("$120k per year", (10000, 10000)),
        ("$5,000 monthly", (5000, 5000)),
        ("$60 hourly", (9600, 9600)),
        ("$90k annually", (7500, 7500)),
        ("Up to $60k + 10% bonus", (5000, 5000)),  # el 10 % no es una cifra de sueldo
    ],
)
def test_parsea_sueldo_de_texto_libre(texto: str, esperado: tuple[int | None, int | None]) -> None:
    assert parsear_sueldo_texto(texto) == esperado


@pytest.mark.parametrize(
    "texto",
    [
        "",
        "Competitive",
        "OTE $25k - $35k",  # variable: no es sueldo base
        "€50k - €60k",
        "£40k",
        "CAD 90000",
        "C$90k",
        "$500/day",
        "$2k per week",
        "5 kids",  # una cifra suelta que no es sueldo
        "$1M/year",  # fuera de lo razonable como mensual
    ],
)
def test_texto_de_sueldo_que_no_se_entiende_o_no_es_usd_queda_sin_publicar(texto: str) -> None:
    assert parsear_sueldo_texto(texto) == (None, None)


def test_conversion_a_mensual() -> None:
    assert a_mensual_usd(120_000, Periodo.ANO) == 10_000
    assert a_mensual_usd(5_000, Periodo.MES) == 5_000
    assert a_mensual_usd(50, Periodo.HORA) == 50 * HORAS_POR_MES
    assert a_mensual_usd(0, Periodo.MES) is None
    assert a_mensual_usd(50, Periodo.MES) is None  # bajo el mínimo plausible
    assert a_mensual_usd(1_000_000, Periodo.MES) is None


def test_rango_mensual_ordena_y_tolera_un_extremo() -> None:
    assert rango_mensual_usd(240_000, 120_000, Periodo.ANO) == (10_000, 20_000)
    assert rango_mensual_usd(None, 120_000, Periodo.ANO) == (None, 10_000)
    assert rango_mensual_usd(120_000, None, Periodo.ANO) == (10_000, None)
    assert rango_mensual_usd(None, None, Periodo.ANO) == (None, None)


# ---------------------------------------------------------------------------------------------
# Ubicación
# ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("territorios", "modalidad", "paises"),
    [
        ([], Modalidad.REMOTO, ()),
        (["Worldwide"], Modalidad.REMOTO, ()),
        (["anywhere"], Modalidad.REMOTO, ()),
        (["Remote"], Modalidad.REMOTO, ()),
        (["LATAM"], Modalidad.REMOTO, ()),
        (["Americas", "Canada"], Modalidad.REMOTO, ()),
        (["South America"], Modalidad.REMOTO, ()),
        # Supabase, Metabase y ClickHouse en sus tableros (2026-12-05).
        (["AMER"], Modalidad.REMOTO, ()),
        (["North & South America"], Modalidad.REMOTO, ()),
        (["NAMER and LatAm"], Modalidad.REMOTO, ()),
        (["Trinidad and Tobago"], Modalidad.REMOTO_LOCAL, ("Trinidad and Tobago",)),
        (["North America and Europe"], Modalidad.REMOTO_LOCAL, ("North America and Europe",)),
        # Hallazgo de Sourcery (PR #19): «Remote» dentro de un compuesto no abre la oferta al mundo.
        (["Remote and Europe"], Modalidad.REMOTO_LOCAL, ("Remote and Europe",)),
        (["Anywhere & EMEA"], Modalidad.REMOTO_LOCAL, ("Anywhere & EMEA",)),
        (["Canada"], Modalidad.REMOTO_LOCAL, ("Canada",)),
        (["USA", "US", "United States"], Modalidad.REMOTO_LOCAL, ("United States",)),
        (["Europe", "EMEA"], Modalidad.REMOTO_LOCAL, ("Europe", "EMEA")),
        (["Chile"], Modalidad.REMOTO_LOCAL, ("Chile",)),
        (["USA timezones"], Modalidad.REMOTO_LOCAL, ("United States",)),
        (["", "  "], Modalidad.REMOTO, ()),
    ],
)
def test_modalidad_remota_segun_territorios(
    territorios: list[str], modalidad: Modalidad, paises: tuple[str, ...]
) -> None:
    assert modalidad_remota(territorios) == (modalidad, paises)


@pytest.mark.parametrize(
    ("ubicacion", "esperado"),
    [
        ("Remote", ["Worldwide"]),
        ("Remote, United States", ["United States"]),
        ("Remote, Canada; Remote, United States", ["Canada", "United States"]),
        ("Remote Ireland; Remote, France", ["Ireland", "France"]),
        ("Remote (US)", ["US"]),
        ("Remote - Germany", ["Germany"]),
        ("Remote, North America", ["North America"]),
        ("Anywhere", ["Anywhere"]),
        ("Worldwide", ["Worldwide"]),
        ("Remote / Hybrid, Spain", ["Hybrid", "Spain"]),
        ("New York, NY (HQ)", []),
        ("Bangalore, India", []),
        ("Stratford-upon-Avon; Remote, Wales", ["Wales"]),
    ],
)
def test_territorios_remotos_solo_toma_las_partes_remotas(
    ubicacion: str, esperado: list[str]
) -> None:
    assert territorios_remotos([ubicacion]) == esperado


def test_territorios_remotos_une_varias_ubicaciones() -> None:
    assert territorios_remotos(["New York, NY", "Remote (Canada)", "Remote (US)"]) == [
        "Canada",
        "US",
    ]


def test_nombres_de_pais() -> None:
    assert nombre_pais("USA") == "United States"
    assert nombre_pais("U.S.A.") == "United States"
    assert nombre_pais("UK") == "United Kingdom"
    assert nombre_pais("European timezones") == "European"
    assert nombre_pais("Chile") == "Chile"
    assert pais_de_codigo("us") == "United States"
    assert pais_de_codigo("CL") == "Chile"
    assert pais_de_codigo("ZZ") is None
    assert pais_de_codigo(None) is None
    assert pais_de_nombre("USA") == "United States"
    assert pais_de_nombre("  ") is None
    assert pais_de_nombre(None) is None


# ---------------------------------------------------------------------------------------------
# Texto
# ---------------------------------------------------------------------------------------------


def test_texto_plano_y_escapado() -> None:
    assert texto_plano("<p>Hola&nbsp;<b>mundo</b></p>\n<ul><li>uno</li></ul>") == "Hola mundo uno"
    escapado = "&lt;div class=&quot;x&quot;&gt;&lt;p&gt;Hola &amp;amp; chao&lt;/p&gt;&lt;/div&gt;"
    assert texto_plano_escapado(escapado) == "Hola & chao"


def test_calza_consulta_por_palabra_completa_sin_tildes_ni_mayusculas() -> None:
    texto = texto_de_busqueda("Ingeniero de Automatización", "", "Usamos Python 3 y Docker")
    assert calza_consulta(texto, "automatizacion")
    assert calza_consulta(texto, " PYTHON ")
    assert calza_consulta(texto, "ingeniero de automatización")
    assert not calza_consulta(texto, "pyth")
    assert not calza_consulta(texto, "dock")


# ---------------------------------------------------------------------------------------------
# Caché con TTL
# ---------------------------------------------------------------------------------------------


class _Reloj:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t


def test_cache_reutiliza_hasta_vencer_el_ttl() -> None:
    reloj = _Reloj()
    cache: CacheTtl[int] = CacheTtl(60, reloj)
    cargas: list[int] = []

    def cargar() -> int:
        cargas.append(1)
        return len(cargas)

    assert cache.obtener("a", cargar) == 1
    reloj.t = 59
    assert cache.obtener("a", cargar) == 1
    assert cache.obtener("b", cargar) == 2, "cada clave tiene su propia entrada"
    reloj.t = 61
    assert cache.obtener("a", cargar) == 3


def test_cache_recuerda_el_error_solo_durante_su_ttl() -> None:
    reloj = _Reloj()
    cache: CacheTtl[int] = CacheTtl(60, reloj, ttl_error_segundos=10)
    intentos: list[int] = []

    def falla() -> int:
        intentos.append(1)
        raise FuenteNoDisponibleError("x", "HTTP 503")

    for _ in range(3):
        with pytest.raises(FuenteNoDisponibleError, match="HTTP 503"):
            cache.obtener("a", falla)
    assert len(intentos) == 1
    reloj.t = 11
    with pytest.raises(FuenteNoDisponibleError):
        cache.obtener("a", falla)
    assert len(intentos) == 2
    reloj.t = 22
    assert cache.obtener("a", lambda: 7) == 7, "al recuperarse, el valor reemplaza al error"


def test_cache_sin_ttl_de_error_no_recuerda_fallos_y_no_traga_bugs() -> None:
    cache: CacheTtl[int] = CacheTtl(60)
    intentos: list[int] = []

    def falla() -> int:
        intentos.append(1)
        raise FuenteNoDisponibleError("x", "timeout")

    for _ in range(2):
        with pytest.raises(FuenteNoDisponibleError):
            cache.obtener("a", falla)
    assert len(intentos) == 2

    def bug() -> int:
        raise ZeroDivisionError

    with pytest.raises(ZeroDivisionError):
        cache.obtener("b", bug)


def test_cache_exige_un_ttl_positivo() -> None:
    with pytest.raises(ValueError, match="ttl_segundos"):
        CacheTtl[int](0)


# ---------------------------------------------------------------------------------------------
# Mapeo tolerante
# ---------------------------------------------------------------------------------------------


def test_mapear_seguro_omite_lo_roto_y_lo_cuenta() -> None:
    def mapear(item: Any) -> str:
        if item == "invalida":
            raise OfertaInvalidaError("sin título")
        return str(item["id"]).upper()

    items: list[Any] = [{"id": "a"}, {"sin": "id"}, None, "invalida", {"id": "b"}]
    mapeados, omitidos = mapear_seguro(items, mapear, "prueba")
    assert mapeados == ["A", "B"]
    assert omitidos == 3
