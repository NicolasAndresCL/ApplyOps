"""Dónde se puede trabajar una oferta remota: modalidad y países, comunes a todas las fuentes.

Las fuentes describen la ubicación de formas muy distintas («Worldwide», «Remote, Canada; Remote,
United States», «Americas, LATAM, Canada, USA timezones», `["Brazil"]`…). Acá se reducen a lo
que entiende el scoring (`Modalidad` y `paises`), con estas reglas:

- **Sin restricción** («Worldwide», «Anywhere», «Remote» a secas, lista vacía) → `REMOTO`, sin
  países.
- **Una región que incluye a Chile** («LATAM», «Americas», «AMER», «South America») → `REMOTO`,
  sin países: no es un país (el scoring compara nombres de país contra `paises_presenciales`) y,
  para quien vive en Chile, equivale a no tener restricción. Es una decisión de ESTE perfil,
  documentada acá. Un territorio compuesto con «and» o «&» («NAMER and LatAm», «North & South
  America») cuenta si alguna de sus partes es una de esas regiones; el nombre no se parte para
  nada más («Trinidad and Tobago» sigue siendo un país).
- **Países o regiones que NO incluyen a Chile** («Canada», «Europe», «EMEA», «North America») →
  `REMOTO_LOCAL` con esos nombres como `paises`. Una región se deja como etiqueta aunque no sea un
  país, a propósito: así el scoring la descarta con un motivo legible («remoto_local en Europe:
  fuera de tus países») en vez de puntuarla como si fuera abierta a todo el mundo.
- Los nombres de país usan el formato en inglés de Get on Board (`Chile`, `United States`); unos
  pocos alias comunes («USA», «US», «UK») se unifican.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-05
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from applyops.domain.oferta import Modalidad
from applyops.domain.scoring import normalizar

# Claves normalizadas (`_clave`) de «sin restricción de lugar».
SIN_RESTRICCION = frozenset(
    {"worldwide", "anywhere", "global", "world", "everywhere", "anywhere in the world", "remote"}
)
# Regiones que incluyen a Chile: para este perfil, equivalen a no tener restricción.
REGIONES_CON_CHILE = frozenset(
    {
        "latam", "latin america", "latinoamerica", "america latina", "americas", "the americas",
        "south america", "sudamerica", "america del sur", "amer",
    }
)  # fmt: skip
ALIAS_PAISES = {
    "us": "United States",
    "usa": "United States",
    "u s": "United States",
    "u s a": "United States",
    "united states of america": "United States",
    "eeuu": "United States",
    "uk": "United Kingdom",
    "u k": "United Kingdom",
    "great britain": "United Kingdom",
    "uae": "United Arab Emirates",
}
# ISO 3166-1 alfa-2 → nombre, solo los países que aparecen en tableros de empleo habituales.
CODIGOS_PAIS = {
    "US": "United States", "CA": "Canada", "GB": "United Kingdom", "IE": "Ireland",
    "DE": "Germany", "FR": "France", "ES": "Spain", "PT": "Portugal", "IT": "Italy",
    "NL": "Netherlands", "BE": "Belgium", "CH": "Switzerland", "AT": "Austria", "SE": "Sweden",
    "NO": "Norway", "DK": "Denmark", "FI": "Finland", "PL": "Poland", "CZ": "Czechia",
    "RO": "Romania", "GR": "Greece", "IL": "Israel", "AE": "United Arab Emirates",
    "IN": "India", "SG": "Singapore", "JP": "Japan", "KR": "South Korea", "CN": "China",
    "HK": "Hong Kong", "TW": "Taiwan", "AU": "Australia", "NZ": "New Zealand", "BR": "Brazil",
    "MX": "Mexico", "AR": "Argentina", "CL": "Chile", "CO": "Colombia", "PE": "Peru",
    "UY": "Uruguay", "ZA": "South Africa",
}  # fmt: skip

_NO_ALFANUMERICO = re.compile(r"[\W_]+")
_PALABRA_REMOTO = re.compile(
    r"\bremote(?:ly)?\b|\bwork from home\b|\bhome[- ]based\b|\bwfh\b", re.I
)
_SEPARADOR_PARTES = re.compile(r"[;|]")
_SEPARADOR_TERRITORIOS = re.compile(r"[,/()\[\]:]|\s[–—-]\s")
# «USA timezones», «European timezones»: se quita el sufijo y queda el territorio.
_ZONAS_HORARIAS = re.compile(r"\s+time\s*zones?\s*$", re.IGNORECASE)
# «NAMER and LatAm», «North & South America»: solo para buscar una región con Chile adentro.
_CONJUNCION = re.compile(r"\s+(?:and|&|y)\s+", re.IGNORECASE)


def _clave(texto: str) -> str:
    """Forma comparable: minúsculas, sin tildes ni puntuación («U.S.A.» → «u s a»)."""
    return _NO_ALFANUMERICO.sub(" ", normalizar(texto)).strip()


def nombre_pais(texto: str) -> str:
    """El nombre del territorio con los alias comunes unificados; si no hay alias, tal cual."""
    limpio = _ZONAS_HORARIAS.sub("", texto).strip()
    return ALIAS_PAISES.get(_clave(limpio), limpio)


def pais_de_codigo(codigo: str | None) -> str | None:
    """El nombre del país para un código ISO de dos letras, o `None` si no se conoce."""
    return CODIGOS_PAIS.get((codigo or "").strip().upper())


def pais_de_nombre(nombre: str | None) -> str | None:
    """El nombre del país unificado (`USA` → `United States`), o `None` si viene vacío."""
    limpio = (nombre or "").strip()
    return nombre_pais(limpio) if limpio else None


def modalidad_remota(territorios: Iterable[str]) -> tuple[Modalidad, tuple[str, ...]]:
    """Modalidad y países de una oferta remota a partir de los territorios donde se acepta gente.

    Ver el docstring del módulo para las reglas. Lista vacía = sin restricción.
    """
    limpios = [t.strip() for t in territorios if t and t.strip()]
    enteros = {_clave(_ZONAS_HORARIAS.sub("", t)) for t in limpios}
    # Los pedazos de «X and Y» solo sirven para hallar una región con Chile: «Remote and Europe»
    # no es «sin restricción» por contener «Remote» (sigue limitada a Europa).
    pedazos = {_clave(_ZONAS_HORARIAS.sub("", p)) for t in limpios for p in _CONJUNCION.split(t)}
    if not limpios or enteros & SIN_RESTRICCION or (enteros | pedazos) & REGIONES_CON_CHILE:
        return Modalidad.REMOTO, ()
    paises = tuple(dict.fromkeys(nombre_pais(t) for t in limpios))
    return Modalidad.REMOTO_LOCAL, paises


def territorios_remotos(ubicaciones: Iterable[str]) -> list[str]:
    """Territorios de las partes «remotas» de textos como `Remote, Canada; Remote (US)`.

    Cada texto se parte por `;` y `|`; solo cuentan las partes que dicen «remote» (o son
    «Anywhere»/«Worldwide»). De cada una se quita la palabra «remote» y lo que queda son los
    territorios; si no queda nada, la parte era un «Remote» a secas y suma «Worldwide» (sin
    restricción). Las partes que no son remotas (una ciudad de oficina) se ignoran.
    """
    territorios: list[str] = []
    for texto in ubicaciones:
        for parte in _SEPARADOR_PARTES.split(texto):
            es_remota = _PALABRA_REMOTO.search(parte) is not None
            if not es_remota and _clave(parte) not in SIN_RESTRICCION:
                continue
            restos = _PALABRA_REMOTO.sub(" ", parte)
            nombres = [t.strip() for t in _SEPARADOR_TERRITORIOS.split(restos) if t.strip()]
            territorios.extend(nombres or ["Worldwide"])
    return territorios
