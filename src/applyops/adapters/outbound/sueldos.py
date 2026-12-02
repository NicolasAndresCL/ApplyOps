"""Conversión de sueldos de las fuentes a USD brutos mensuales (la unidad de `Oferta`).

Las fuentes publican el sueldo en monedas y periodos distintos: por año, por mes o por hora. El
scoring compara contra un mínimo mensual en USD, así que todo se lleva a esa unidad con dos reglas
explícitas, para que el número sea explicable:

- **Anual → mensual:** se divide por 12.
- **Por hora → mensual:** se multiplica por `HORAS_POR_MES` (160 = 40 h semanales × 4 semanas).
  Es una aproximación de jornada completa: un encargo por horas no equivale a un sueldo fijo.
- **Solo USD:** otra moneda NO se convierte (no hay tipo de cambio confiable ni vigente en una
  librería sin red): el sueldo queda `None` (no publicado) antes que inventar un número.

`parsear_sueldo_texto` entiende el texto libre de Remotive («$3.5k–$5k/month»,
«$80,000 - $100,000/year», «$14 - $20/hour», «USD 4000»…) de forma best-effort: si no lo entiende,
devuelve `(None, None)`.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-02
"""

from __future__ import annotations

import re
from enum import StrEnum

# 40 horas semanales × 4 semanas: aproximación de jornada completa para sueldos por hora.
HORAS_POR_MES = 160
MESES_POR_ANO = 12
# Fuera de [mínimo, máximo] mensual es casi seguro un error de lectura (un anual tomado como
# mensual, o una cifra que no era sueldo): se descarta antes que puntuar con un número absurdo.
SUELDO_MENSUAL_MINIMO_USD = 100
SUELDO_MENSUAL_MAXIMO_USD = 100_000
# Sin periodo explícito, una cifra de al menos este valor se asume ANUAL («$57K - $67K»); una menor,
# mensual («USD 4000»). Ningún sueldo mensual de un puesto de software llega a 10.000 sin decirlo.
UMBRAL_ANUAL_SIN_PERIODO = 10_000


class Periodo(StrEnum):
    """Periodo al que se refiere una cifra de sueldo."""

    ANO = "ano"
    MES = "mes"
    HORA = "hora"


def a_mensual_usd(valor: float, periodo: Periodo) -> int | None:
    """La cifra (ya en USD) llevada a mensual; `None` si queda fuera de lo razonable."""
    if periodo is Periodo.ANO:
        mensual = valor / MESES_POR_ANO
    elif periodo is Periodo.HORA:
        mensual = valor * HORAS_POR_MES
    else:
        mensual = valor
    redondeado = round(mensual)
    if not SUELDO_MENSUAL_MINIMO_USD <= redondeado <= SUELDO_MENSUAL_MAXIMO_USD:
        return None
    return redondeado


def rango_mensual_usd(
    minimo: float | None, maximo: float | None, periodo: Periodo
) -> tuple[int | None, int | None]:
    """Extremos de un rango (en USD) llevados a mensual y ordenados; `None` donde no hay dato."""
    desde = a_mensual_usd(minimo, periodo) if minimo is not None else None
    hasta = a_mensual_usd(maximo, periodo) if maximo is not None else None
    if desde is not None and hasta is not None and desde > hasta:
        desde, hasta = hasta, desde
    return desde, hasta


# ---------------------------------------------------------------------------------------------
# Texto libre (Remotive)
# ---------------------------------------------------------------------------------------------

# Monedas que NO son USD: si el texto menciona una, no se convierte nada. El «$» solo es ambiguo
# (también es CAD, AUD…): se asume USD, que es lo que publica la inmensa mayoría de Remotive.
_OTRA_MONEDA = re.compile(
    r"€|£|¥|\b(?:eur|gbp|cad|aud|nzd|chf|mxn|brl|clp|cop|ars|pen|inr|pln|sek|nok|dkk|jpy|cny)\b"
    r"|\b(?:c|a|nz|r)\$",
    re.IGNORECASE,
)
# OTE = ganancia «objetivo» con comisiones: no es sueldo base, y tomarlo como tal infla el puntaje.
_VARIABLE = re.compile(r"\b(?:ote|commission|comisi[oó]n)\b", re.IGNORECASE)
_PERIODO_HORA = re.compile(r"/\s*(?:hr|hour)\b|\bper\s+hour\b|\bhourly\b|\ban?\s+hour\b", re.I)
_PERIODO_MES = re.compile(r"/\s*(?:mo|mth|month)\b|\bper\s+month\b|\bmonthly\b|\ba\s+month\b", re.I)
_PERIODO_ANO = re.compile(
    r"/\s*(?:yr|year|annum)\b|\bper\s+(?:year|annum)\b|\bannual(?:ly)?\b|\ba\s+year\b|\byearly\b",
    re.I,
)
_PERIODO_NO_SOPORTADO = re.compile(r"/\s*(?:day|week|wk)\b|\bper\s+(?:day|week)\b|\bdaily\b", re.I)
_CIFRA = re.compile(r"(\d+(?:[.,]\d+)*)(?:\s*([kK])(?![a-zA-Z]))?(?!\d)(?!\s*%)")
_MILES = re.compile(r"^\d{1,3}(?:[.,]\d{3})+$")
_DECIMAL = re.compile(r"^\d+[.,]\d{1,2}$")


def _a_numero(texto: str, con_k: bool) -> float | None:
    """«3.5» → 3.5, «35,3» → 35.3, «80,000» → 80000.0. Con `k`, el separador es decimal."""
    if con_k:
        try:
            return float(texto.replace(",", ".")) * 1000
        except ValueError:
            return None
    if _MILES.match(texto):
        return float(re.sub(r"[.,]", "", texto))
    if _DECIMAL.match(texto):
        return float(texto.replace(",", "."))
    try:
        return float(texto.replace(",", "").replace(".", ""))
    except ValueError:
        return None


def parsear_sueldo_texto(texto: str) -> tuple[int | None, int | None]:
    """Sueldo mensual en USD `(mínimo, máximo)` de un texto libre, o `(None, None)`.

    Casos: rango o cifra única; `k` de miles con decimal en punto o coma; separador de miles;
    periodo `/month`, `/year`, `/hour` (sin periodo, ver `UMBRAL_ANUAL_SIN_PERIODO`). Devuelve
    `(None, None)` si no hay cifra, si la moneda no es USD, si es variable (OTE) o si el periodo es
    por día o semana. Con una sola cifra, mínimo y máximo son iguales.
    """
    if not texto or _OTRA_MONEDA.search(texto) or _VARIABLE.search(texto):
        return None, None
    if _PERIODO_NO_SOPORTADO.search(texto):
        return None, None
    cifras: list[float] = []
    for coincidencia in _CIFRA.finditer(texto):
        valor = _a_numero(coincidencia.group(1), con_k=coincidencia.group(2) is not None)
        if valor is not None:
            cifras.append(valor)
    if not cifras:
        return None, None
    extremos = cifras[:2]
    periodo = _detectar_periodo(texto, max(extremos))
    minimo, maximo = min(extremos), max(extremos)
    return rango_mensual_usd(minimo, maximo, periodo)


def _detectar_periodo(texto: str, mayor: float) -> Periodo:
    if _PERIODO_HORA.search(texto):
        return Periodo.HORA
    if _PERIODO_MES.search(texto):
        return Periodo.MES
    if _PERIODO_ANO.search(texto):
        return Periodo.ANO
    return Periodo.ANO if mayor >= UMBRAL_ANUAL_SIN_PERIODO else Periodo.MES
