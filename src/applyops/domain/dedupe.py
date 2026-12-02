"""Deduplicación de ofertas entre fuentes: «agrupar y mostrar una».

La misma vacante suele aparecer en varias fuentes (Remotive, Himalayas, el ATS de la
empresa, una carga manual). En vez de borrar duplicados, la bandeja las agrupa y muestra UNA
(el representante), y las demás quedan en `tambien_en`: así no se pierde ningún enlace y las
postulaciones siguen apuntando a una clave concreta.

Dos ofertas son «la misma» cuando coinciden la empresa y el título normalizados
(`grupo_de`): minúsculas, sin tildes, sin puntuación, espacios colapsados y, en la empresa,
sin la forma societaria final («Inc», «Ltd», «S.A.», «SpA»…). El nivel NO se quita del título:
«Senior Python Developer» y «Python Developer» son vacantes distintas.

Limitación conocida: es una igualdad exacta tras normalizar, no una comparación difusa. Dos
títulos redactados distinto («Backend Engineer» vs «Back-end Engineer (Remote)») no se
agrupan: preferimos un duplicado visible a fusionar dos vacantes que no lo son.

Es dominio puro: sin I/O ni frameworks. El repositorio guarda `grupo_de(...)` en la columna
`grupo` (indexada) para listar las hermanas de una oferta sin recorrer la tabla.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-02
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from applyops.domain.scoring import OfertaPuntuada, normalizar

# Tope de la columna `grupo` (empresa ≤ 200 + título ≤ 300 + separador, con holgura).
LARGO_MAXIMO_GRUPO = 600
SEPARADOR_GRUPO = "|"
# Formas societarias que se quitan del FINAL del nombre de la empresa (ya normalizado). Quitar
# «co» o «sa» de un nombre de una sola palabra lo dejaría vacío: ahí se conservan.
SUFIJOS_EMPRESA = frozenset(
    {
        "inc", "incorporated", "ltd", "limited", "llc", "llp", "lp", "plc", "corp",
        "corporation", "co", "company", "gmbh", "ag", "bv", "nv", "sa", "sas", "sl",
        "srl", "spa", "ltda", "limitada", "pty", "pte", "oy", "ab",
    }
)  # fmt: skip
_ABREVIATURA_CON_PUNTOS = re.compile(r"\b([a-z])\.")
_NO_ALFANUMERICO = re.compile(r"[\W_]+")  # conserva letras de otros alfabetos
# Para ordenar publicadas sin fecha al final sin comparar `None` con datetime.
_SIN_FECHA = datetime(1970, 1, 1, tzinfo=UTC)


@dataclass(frozen=True, slots=True)
class OtraPublicacion:
    """La misma vacante publicada en otra fuente: lo mínimo para enlazarla."""

    fuente: str
    clave: str
    url: str


@dataclass(frozen=True, slots=True)
class OfertaAgrupada:
    """El representante del grupo y dónde más aparece la misma vacante."""

    representante: OfertaPuntuada
    tambien_en: tuple[OtraPublicacion, ...] = ()


def _limpiar(texto: str) -> str:
    """Minúsculas, sin tildes ni puntuación y con espacios colapsados."""
    t = normalizar(texto).replace("&", " and ")
    t = _ABREVIATURA_CON_PUNTOS.sub(r"\1", t)  # «S.A.» → «sa», «J.P.» → «jp»
    t = t.replace("'", "").replace("’", "")  # «Moody's» → «moodys»
    return _NO_ALFANUMERICO.sub(" ", t).strip()


def _sin_forma_societaria(empresa: str) -> str:
    palabras = empresa.split()
    while len(palabras) > 1 and palabras[-1] in SUFIJOS_EMPRESA:
        palabras.pop()
    return " ".join(palabras)


def grupo_de(empresa: str, titulo: str) -> str:
    """Clave de agrupación: empresa y título normalizados (ver el docstring del módulo)."""
    clave = f"{_sin_forma_societaria(_limpiar(empresa))}{SEPARADOR_GRUPO}{_limpiar(titulo)}"
    return clave[:LARGO_MAXIMO_GRUPO]


def grupo_de_oferta(p: OfertaPuntuada) -> str:
    """`grupo_de` aplicado a una oferta puntuada."""
    return grupo_de(p.oferta.empresa, p.oferta.titulo)


def _orden_representante(p: OfertaPuntuada) -> tuple[int, int, float, str]:
    """Menor = mejor: más puntaje, luego la que publica sueldo, la más reciente y la clave."""
    o = p.oferta
    publica_sueldo = o.sueldo_min_usd is not None or o.sueldo_max_usd is not None
    publicada = o.publicada_en or _SIN_FECHA
    return (-p.puntaje.total, 0 if publica_sueldo else 1, -publicada.timestamp(), o.clave)


def agrupar(puntuadas: Sequence[OfertaPuntuada]) -> list[OfertaAgrupada]:
    """Una `OfertaAgrupada` por grupo, en el orden en que aparece cada grupo en la entrada.

    Como el repositorio entrega las ofertas de mayor a menor puntaje, y el representante es
    el de mayor puntaje del grupo, el orden de la bandeja se conserva. `tambien_en` va
    ordenado por (fuente, clave) para que la salida sea determinista.
    """
    grupos: dict[str, list[OfertaPuntuada]] = {}
    for p in puntuadas:
        grupos.setdefault(grupo_de_oferta(p), []).append(p)
    agrupadas: list[OfertaAgrupada] = []
    for miembros in grupos.values():
        representante = min(miembros, key=_orden_representante)
        otras = sorted(
            (m.oferta for m in miembros if m is not representante),
            key=lambda o: (o.fuente, o.clave),
        )
        agrupadas.append(
            OfertaAgrupada(
                representante, tuple(OtraPublicacion(o.fuente, o.clave, o.url) for o in otras)
            )
        )
    return agrupadas
