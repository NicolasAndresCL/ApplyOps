"""Utilidades de texto de los adaptadores de fuentes: HTML a texto plano y filtro por consulta.

Varias fuentes (Remotive, Himalayas, Greenhouse, Lever, Ashby) no buscan por nosotros: entregan
el tablero entero y la consulta se aplica acá, en el cliente (`calza_consulta`), sobre un texto
ya normalizado (sin tildes ni mayúsculas) y por palabra completa, igual que el scoring: «python»
calza con «Python 3» pero no con «pythonista».

Refactor: Nicolás Cano Leal / Fecha: 2026-12-02
"""

from __future__ import annotations

import html
import re

from applyops.domain.scoring import menciona, normalizar

_ETIQUETAS = re.compile(r"<[^>]+>")
_ESPACIOS = re.compile(r"\s+")


def texto_plano(contenido_html: str) -> str:
    """Quita etiquetas y entidades HTML y colapsa espacios."""
    sin_etiquetas = _ETIQUETAS.sub(" ", contenido_html)
    return _ESPACIOS.sub(" ", html.unescape(sin_etiquetas)).strip()


def texto_plano_escapado(contenido: str) -> str:
    """Como `texto_plano`, para HTML que viene ESCAPADO (`&lt;div&gt;`, caso de Greenhouse).

    Se des-escapa primero para que las etiquetas vuelvan a serlo y luego se quitan.
    """
    return texto_plano(html.unescape(contenido))


def texto_de_busqueda(*partes: str) -> str:
    """Une y normaliza los textos sobre los que se busca (título, equipo, descripción…)."""
    return normalizar(" ".join(p for p in partes if p))


def calza_consulta(texto_normalizado: str, consulta: str) -> bool:
    """¿El texto (normalizado con `texto_de_busqueda`) menciona la consulta como frase completa?"""
    return menciona(texto_normalizado, consulta.strip())
