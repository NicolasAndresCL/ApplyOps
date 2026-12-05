"""Inferir el idioma que pide una oferta desde su texto, cuando la fuente no lo publica.

Get on Board deja sin idioma ~6 de cada 10 ofertas, y Himalayas, los ATS y Remotive no lo publican
nunca: el filtro de idioma de la bandeja casi no filtraba (853 de 949 vigentes sin idioma, medido el
2026-12-05).

El idioma de una oferta es el que PIDE, no en el que está escrita: Get on Board marca `lang: en` en
ofertas escritas en español que exigen «inglés B2/C1 excluyente». Por eso se hace en dos pasos:

1. **En qué está escrita**: se cuentan palabras funcionales PROPIAS de cada idioma (las que no
   existen o casi no se usan en los otros dos) en el título y el comienzo de la descripción. Solo se
   responde con margen: un mínimo de evidencia (`MINIMO_PALABRAS`) y que el ganador duplique al
   segundo (`VENTAJA_MINIMA`); un texto bilingüe o muy corto queda en `None`.
2. **Si exige otro**: un texto en español o portugués que menciona el inglés con una palabra de
   requisito cerca (avanzado, B2, excluyente, bilingüe…) pide inglés; uno en inglés que exige
   español fluido o nativo pide español. Lo «deseable» no cuenta.

Equivocarse es peor que no saber (el idioma filtra y puntúa): ante la duda, `None` («no indica»).
La función es pura y determinista: la usan la recolección y la migración 0010 sobre lo guardado.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-05
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import replace

from applyops.domain.oferta import Oferta

# Palabras funcionales que distinguen a cada idioma de los otros dos. Las compartidas entre español
# y portugués («de», «que», «para», «a», «o», «e», «se», «por»…) no discriminan y no están.
_PROPIAS: dict[str, frozenset[str]] = {
    "es": frozenset(
        {
            "el",
            "la",
            "los",
            "las",
            "del",
            "y",
            "con",
            "una",
            "es",
            "su",
            "sus",
            "al",
            "lo",
            "como",
            "pero",
            "más",
            "nuestro",
            "nuestra",
            "nuestros",
            "buscamos",
            "trabajo",
            "equipo",
            "experiencia",
            "conocimientos",
            "años",
            "muy",
            "tu",
            "tus",
            "serás",
            "deberás",
            "deseable",
        }
    ),
    "en": frozenset(
        {
            "the",
            "and",
            "to",
            "of",
            "with",
            "you",
            "we",
            "for",
            "our",
            "your",
            "is",
            "are",
            "will",
            "be",
            "in",
            "on",
            "this",
            "that",
            "team",
            "experience",
            "work",
            "an",
            "as",
            "or",
            "have",
            "who",
            "what",
            "about",
            "skills",
            "years",
            "strong",
        }
    ),
    "pt": frozenset(
        {
            "não",
            "você",
            "uma",
            "com",
            "em",
            "os",
            "dos",
            "das",
            "no",
            "na",
            "nos",
            "nas",
            "ao",
            "mais",
            "nosso",
            "nossa",
            "nossos",
            "equipe",
            "experiência",
            "trabalho",
            "conhecimento",
            "conhecimentos",
            "anos",
            "seu",
            "sua",
            "vaga",
            "desejável",
            "é",
            "será",
        }
    ),
}

# Palabras propias mínimas para atreverse a responder (las descripciones de una línea no alcanzan).
MINIMO_PALABRAS = 8
# El ganador debe tener al menos el doble que el segundo; si no, se trata como bilingüe.
VENTAJA_MINIMA = 2.0
# Solo el comienzo del texto: basta para decidir y acota el costo en descripciones enormes. Los
# requisitos de idioma suelen ir al final: la búsqueda de exigencias recorre el texto entero.
LARGO_MAXIMO = 4000

_PALABRA = re.compile(r"[a-záéíóúâêôãõçñüà]+")
_ETIQUETA_HTML = re.compile(r"<[^>]+>")
_INGLES = r"(?:ingl[eéê]s|english)"
_REQUISITO_ES = (
    r"(?:avanzad[oa]s?|avançad[oa]s?|intermedi[oa]|intermediário|fluid[oa]|fluente|conversacional|"
    r"excluyente|requisito|indispensable|obligatori[oa]|nativ[oa]|b2|c1|c2|negociable|dominio|"
    # Escritos en inglés dentro de un texto en español («Fluent English», «English is required»).
    r"fluent|required|advanced|proficien\w*|upper[- ]intermediate)"
)
_EXIGE_INGLES = re.compile(
    rf"{_INGLES}[^.\n]{{0,60}}?\b{_REQUISITO_ES}\b"
    rf"|\b{_REQUISITO_ES}\b[^.\n]{{0,40}}?{_INGLES}"
    r"|\bbiling[uü]e\b"
)
_EXIGE_ESPANOL = re.compile(
    r"spanish[^.\n]{0,60}?\b(?:fluen\w*|native|proficien\w*|required|must|advanced|professional)"
    r"|\b(?:fluen\w*|native|proficien\w*|bilingual)\b[^.\n]{0,30}?spanish"
    r"|\bin spanish\b"
)
# Lo deseable no es requisito, y leer documentación en inglés (o un B1) no es «pedir inglés». Las
# negaciones tampoco («no excluyente», «no se requiere», «not required»; revisión Sourcery, PR #28).
_NO_ES_REQUISITO = re.compile(
    r"deseable|desejável|valorable|\bplus\b|nice to have|bonus|preferred"
    r"|lectura|\bleer\b|reading|b[aá]sico|\bb1\b|\ba2\b"
    r"|\bno (?:es )?excluyente|\bno se (?:requiere|exige|pide)|\bno (?:es )?(?:un )?requisito"
    r"|\bno (?:es )?(?:necesari|obligatori)|não (?:é )?(?:necessári|obrigatóri|exigid)"
    r"|\bnot (?:required|mandatory|necessary)|\bopcional|\boptional"
)


def completar_idioma(oferta: Oferta) -> Oferta:
    """La oferta con el idioma inferido si la fuente no lo publicaba; si no, la misma."""
    if oferta.idioma is not None:
        return oferta
    inferido = inferir_idioma(oferta.titulo, oferta.descripcion)
    if inferido is None:
        return oferta
    return replace(oferta, idioma=inferido, idioma_inferido=True)


def inferir_idioma(titulo: str, descripcion: str) -> str | None:
    """El idioma que pide la oferta (`es`, `en` o `pt`), o `None` si el texto no lo deja claro."""
    texto = _ETIQUETA_HTML.sub(" ", f"{titulo}\n{descripcion}").lower()
    escrito_en = _idioma_del_texto(texto[:LARGO_MAXIMO])
    if escrito_en in ("es", "pt") and _exige(_EXIGE_INGLES, texto):
        return "en"
    if escrito_en == "en" and _exige(_EXIGE_ESPANOL, texto):
        return "es"
    return escrito_en


def _exige(patron: re.Pattern[str], texto: str) -> bool:
    """¿Alguna mención del idioma va con una palabra de requisito y no con una de «deseable»?"""
    for mencion in patron.finditer(texto):
        alrededor = texto[max(0, mencion.start() - 30) : mencion.end() + 30]
        if not _NO_ES_REQUISITO.search(alrededor):
            return True
    return False


def _idioma_del_texto(texto: str) -> str | None:
    """`es`, `en` o `pt` si el texto lo deja claro; `None` si es ambiguo, bilingüe o muy corto."""
    cuenta: Counter[str] = Counter()
    for palabra in _PALABRA.findall(texto):
        for idioma, propias in _PROPIAS.items():
            if palabra in propias:
                cuenta[idioma] += 1
    ranking = cuenta.most_common(2)
    if not ranking or ranking[0][1] < MINIMO_PALABRAS:
        return None
    ganador, votos = ranking[0]
    segundo = ranking[1][1] if len(ranking) > 1 else 0
    if votos < VENTAJA_MINIMA * segundo:
        return None
    return ganador
