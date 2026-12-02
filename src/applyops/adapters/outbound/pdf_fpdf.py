"""Generador de los PDF del CV y la carta con fpdf2 (Python puro, sin fuentes ni assets).

Implementa `GeneradorPdf`. Diseño sobrio tomado del CV v2 de la persona: A4, márgenes de
13/15 mm, acento #0b6e79, títulos de sección en mayúsculas con línea inferior, cargo en
negrita con la fecha a la derecha, viñetas con el acento y texto gris #52606d para lo
secundario. El CV cabe en 1–2 páginas y la carta en una.

Se usa la fuente core Helvetica, que solo conoce latin-1: por eso TODO texto pasa por
`texto_pdf()`, una función pura con una tabla explícita de reemplazos (— → -, → → ->,
comillas tipográficas → rectas…) y, para cualquier otro carácter fuera de latin-1, un
reemplazo por `?` en vez de una excepción: un emoji en una oferta o en una viñeta no puede
tumbar la generación. Las tildes y la ñ ya son latin-1 y salen intactas. Embeber una fuente
TTF habría resuelto el problema de raíz, pero obligaba a versionar un binario.

Metadatos PDF: título y autor (el nombre del perfil). Los enlaces del perfil quedan como
anotaciones clicables. Nada de esto envía ni postula nada (ADR 0001).

Refactor: Nicolás Cano Leal / Fecha: 2026-12-01
"""

from __future__ import annotations

import re
import unicodedata
from typing import cast

from fpdf import FPDF

from applyops.domain.cv import (
    ContenidoDocumentos,
    ExperienciaCv,
    GrupoHabilidadesCv,
    Idioma,
    LogroCv,
    ProyectoCv,
)

ACENTO = (11, 110, 121)  # #0b6e79
TINTA = (31, 41, 51)  # #1f2933
TINTA_FUERTE = (17, 17, 17)  # #111
GRIS = (82, 96, 109)  # #52606d
LINEA = (213, 221, 227)  # #d5dde3
FONDO_DESTACADO = (238, 246, 247)  # #eef6f7
FUENTE = "Helvetica"

MARGEN_IZQ_DER = 15.0
MARGEN_SUP = 13.0
MARGEN_INF = 12.0
MARGEN_CARTA = 22.0
SANGRIA_VINETA = 4.0
ANCHO_CATEGORIA = 38.0
# Espacio libre mínimo bajo un título de sección: si no cabe, el título pasa a la página nueva.
ALTO_MIN_SECCION = 22.0
LATIN1_MAX = 0xFF
PREFIJO_LINK = "https://"

REEMPLAZOS: dict[str, str] = {
    "\u2014": "-", "\u2013": "-", "\u2010": "-", "\u2011": "-", "\u2212": "-",  # rayas y guiones
    "\u2192": "->", "\u2190": "<-", "\u2194": "<->", "\u21d2": "=>",  # flechas
    "\u2026": "...",
    "\u201c": '"', "\u201d": '"', "\u201e": '"', "\u00ab": '"', "\u00bb": '"',  # comillas dobles
    "\u2018": "'", "\u2019": "'", "\u201a": "'", "\u2032": "'",  # comillas simples
    "\u2022": "-", "\u25e6": "-", "\u25aa": "-", "\u25cf": "-", "\u2023": "-",  # viñetas
    "\u2265": ">=", "\u2264": "<=", "\u2248": "~", "\u2260": "!=",
    "\u2713": "v", "\u2714": "v", "\u2717": "x", "\u2718": "x",
    "\u20ac": "EUR", "\u2122": "(TM)",
    "\u00a0": " ", "\u2009": " ", "\u202f": " ",  # espacios especiales
    "\u200b": "", "\ufeff": "",  # sin ancho
}  # fmt: skip

ETIQUETAS = {
    Idioma.ES: {
        "perfil": "Perfil",
        "experiencia": "Experiencia",
        "proyectos": "Proyectos",
        "habilidades": "Habilidades técnicas",
        "formacion": "Formación",
        "idiomas": "Idiomas",
        "certificaciones": "Certificaciones",
    },
    Idioma.EN: {
        "perfil": "Summary",
        "experiencia": "Experience",
        "proyectos": "Projects",
        "habilidades": "Technical skills",
        "formacion": "Education",
        "idiomas": "Languages",
        "certificaciones": "Certifications",
    },
}


def texto_pdf(texto: str) -> str:
    """Texto seguro para la fuente core Helvetica (latin-1): nunca lanza.

    1. Aplica `REEMPLAZOS` (— → -, → → ->, comillas tipográficas, viñetas…).
    2. Deja intacto lo que ya es latin-1 imprimible (tildes, ñ, ¿, ·…).
    3. Un carácter fuera de latin-1 que descompone en ASCII (p. ej. «ő» → «o») se simplifica;
       cualquier otro (emojis, CJK) pasa a `?`.
    Los saltos de línea y tabuladores se conservan; los demás caracteres de control se quitan.
    """
    salida: list[str] = []
    for c in unicodedata.normalize("NFC", texto):
        if c in REEMPLAZOS:
            salida.append(REEMPLAZOS[c])
        elif c in "\n\t":
            salida.append(c)
        elif ord(c) < 32 or 127 <= ord(c) < 160:
            continue
        elif ord(c) <= LATIN1_MAX:
            salida.append(c)
        else:
            base = unicodedata.normalize("NFKD", c).encode("ascii", "ignore").decode()
            salida.append(base or "?")
    return "".join(salida)


def _url(enlace: str) -> str:
    return enlace if re.match(r"^[a-z]+://", enlace) else f"{PREFIJO_LINK}{enlace}"


class _Lienzo:
    """Un FPDF con los helpers de maquetación que usan el CV y la carta."""

    def __init__(self, titulo: str, autor: str, margen_izq_der: float, margen_sup: float) -> None:
        self.pdf = FPDF(orientation="P", unit="mm", format="A4")
        self.pdf.set_margins(margen_izq_der, margen_sup, margen_izq_der)
        self.pdf.set_auto_page_break(auto=True, margin=MARGEN_INF)
        self.pdf.set_title(texto_pdf(titulo))
        self.pdf.set_author(texto_pdf(autor))
        self.pdf.set_creator("ApplyOps")
        self.pdf.add_page()

    @property
    def ancho(self) -> float:
        return float(self.pdf.epw)

    def fuente(self, tam: float, estilo: str = "", color: tuple[int, int, int] = TINTA) -> None:
        self.pdf.set_font(FUENTE, estilo, tam)
        self.pdf.set_text_color(*color)

    def lineas(self, ancho: float, alto: float, texto: str) -> int:
        """Cuántas líneas ocupará el texto con la fuente actual (sin pintar)."""
        resultado = self.pdf.multi_cell(
            ancho, alto, texto, dry_run=True, output="LINES", new_x="LMARGIN", new_y="NEXT"
        )
        return max(1, len(cast(list[str], resultado)))

    def parrafo(
        self,
        texto: str,
        tam: float = 9.6,
        estilo: str = "",
        color: tuple[int, int, int] = TINTA,
        alto: float = 4.6,
        sangria: float = 0.0,
        markdown: bool = False,
    ) -> None:
        self.fuente(tam, estilo, color)
        limpio = texto_pdf(texto)
        ancho = self.ancho - sangria
        if self.pdf.will_page_break(self.lineas(ancho, alto, limpio) * alto):
            self.pdf.add_page()
        self.pdf.set_x(self.pdf.l_margin + sangria)
        self.pdf.multi_cell(
            ancho, alto, limpio, new_x="LMARGIN", new_y="NEXT", markdown=markdown, align="L"
        )

    def vineta(self, texto: str, markdown: bool = False) -> None:
        self.fuente(9.6)
        limpio = texto_pdf(texto)
        ancho = self.ancho - SANGRIA_VINETA
        alto = 4.6
        if self.pdf.will_page_break(self.lineas(ancho, alto, limpio) * alto):
            self.pdf.add_page()
        y = self.pdf.get_y()
        self.pdf.set_fill_color(*ACENTO)
        self.pdf.ellipse(self.pdf.l_margin + 1.0, y + alto / 2 - 0.55, 1.1, 1.1, style="F")
        self.pdf.set_x(self.pdf.l_margin + SANGRIA_VINETA)
        self.pdf.multi_cell(
            ancho, alto, limpio, new_x="LMARGIN", new_y="NEXT", markdown=markdown, align="L"
        )

    def seccion(self, titulo: str) -> None:
        if self.pdf.will_page_break(ALTO_MIN_SECCION):
            self.pdf.add_page()
        self.pdf.ln(3.5)
        self.fuente(9, "B", ACENTO)
        self.pdf.set_char_spacing(0.5)
        self.pdf.cell(0, 5, texto_pdf(titulo.upper()), new_x="LMARGIN", new_y="NEXT")
        self.pdf.set_char_spacing(0)
        y = self.pdf.get_y()
        self.pdf.set_draw_color(*LINEA)
        self.pdf.set_line_width(0.25)
        self.pdf.line(self.pdf.l_margin, y, self.pdf.l_margin + self.ancho, y)
        self.pdf.ln(1.8)

    def fila(self, izquierda: str, derecha: str = "", url: str | None = None) -> None:
        """Texto en negrita a la izquierda y la fecha (o un enlace) a la derecha, alineados."""
        alto = 5.0
        self.fuente(8.8, "", GRIS)
        der = texto_pdf(derecha)
        ancho_der = self.pdf.get_string_width(der) + 2 if der else 0.0
        self.fuente(10.2, "B", TINTA_FUERTE)
        izq = texto_pdf(izquierda)
        ancho_izq = self.ancho - ancho_der
        n = self.lineas(ancho_izq, alto, izq)
        if self.pdf.will_page_break(n * alto):
            self.pdf.add_page()
        y = self.pdf.get_y()
        self.pdf.multi_cell(ancho_izq, alto, izq, new_x="RIGHT", new_y="TOP", align="L")
        if der:
            self.fuente(8.8, "", ACENTO if url else GRIS)
            self.pdf.set_xy(self.pdf.l_margin + ancho_izq, y)
            self.pdf.cell(ancho_der, alto, der, align="R", link=_url(url) if url else "")
        self.pdf.set_xy(self.pdf.l_margin, y + n * alto)

    def destacado(self, texto: str) -> None:
        """Franja con las cifras de impacto: fondo suave y barra de acento a la izquierda."""
        self.fuente(9.2, "", TINTA)
        limpio = texto_pdf(texto)
        ancho = self.ancho - 4.0
        alto = 4.6
        n = self.lineas(ancho - 4.0, alto, limpio)
        if self.pdf.will_page_break(n * alto + 4):
            self.pdf.add_page()
        y = self.pdf.get_y() + 1.0
        self.pdf.set_fill_color(*FONDO_DESTACADO)
        self.pdf.rect(self.pdf.l_margin, y, self.ancho, n * alto + 3, style="F")
        self.pdf.set_fill_color(*ACENTO)
        self.pdf.rect(self.pdf.l_margin, y, 0.9, n * alto + 3, style="F")
        self.pdf.set_xy(self.pdf.l_margin + 3.5, y + 1.5)
        self.pdf.multi_cell(
            self.ancho - 5.0, alto, limpio, new_x="LMARGIN", new_y="NEXT", align="L"
        )
        self.pdf.set_y(y + n * alto + 3 + 1.0)

    def bytes(self) -> bytes:
        return bytes(self.pdf.output())


def _contacto(lienzo: _Lienzo, c: ContenidoDocumentos) -> None:
    """Dos líneas grises: ubicación · email · teléfono y, debajo, los enlaces clicables."""
    pdf = lienzo.pdf
    lienzo.fuente(8.6, "", GRIS)
    primera = " · ".join(x for x in (c.ubicacion, c.email, c.telefono) if x)
    if primera:
        pdf.multi_cell(0, 4.2, texto_pdf(primera), new_x="LMARGIN", new_y="NEXT", align="L")
    for i, enlace in enumerate(c.enlaces):
        lienzo.fuente(8.6, "", ACENTO)
        pdf.write(4.2, texto_pdf(enlace), link=_url(enlace))
        lienzo.fuente(8.6, "", GRIS)
        if i < len(c.enlaces) - 1:
            pdf.write(4.2, " · ")
    if c.enlaces:
        pdf.ln(4.2)


def _logros(lienzo: _Lienzo, logros: tuple[LogroCv, ...]) -> None:
    anterior: str | None = None
    for logro in logros:
        if logro.grupo and logro.grupo != anterior:
            lienzo.parrafo(logro.grupo, tam=9.6, estilo="B", color=TINTA_FUERTE)
            anterior = logro.grupo
        lienzo.vineta(logro.texto)


def _experiencia(lienzo: _Lienzo, e: ExperienciaCv) -> None:
    lienzo.fila(f"{e.empresa} — {e.cargo}", e.periodo)
    if e.contexto:
        lienzo.parrafo(e.contexto, tam=8.8, color=GRIS, alto=4.2)
    if e.destacado:
        lienzo.destacado(e.destacado)
    _logros(lienzo, e.logros)
    if e.stack:
        lienzo.parrafo(" · ".join(e.stack), tam=8.5, estilo="I", color=GRIS, alto=4.2)
    lienzo.pdf.ln(1.5)


def _proyecto(lienzo: _Lienzo, p: ProyectoCv) -> None:
    lienzo.fila(p.nombre, "repo" if p.url else "", url=p.url)
    if p.descripcion:
        lienzo.parrafo(p.descripcion, tam=8.8, color=GRIS, alto=4.2)
    _logros(lienzo, p.logros)
    lienzo.pdf.ln(1.5)


def _habilidades(lienzo: _Lienzo, grupos: tuple[GrupoHabilidadesCv, ...]) -> None:
    alto = 4.6
    ancho_items = lienzo.ancho - ANCHO_CATEGORIA - 2
    for g in grupos:
        categoria, items = texto_pdf(g.categoria), texto_pdf(", ".join(g.items))
        lienzo.fuente(9.6, "B", TINTA_FUERTE)
        n_cat = lienzo.lineas(ANCHO_CATEGORIA, alto, categoria)
        lienzo.fuente(9.6)
        n_items = lienzo.lineas(ancho_items, alto, items)
        n = max(n_cat, n_items)
        if lienzo.pdf.will_page_break(n * alto):
            lienzo.pdf.add_page()
        y = lienzo.pdf.get_y()
        lienzo.fuente(9.6, "B", TINTA_FUERTE)
        lienzo.pdf.multi_cell(
            ANCHO_CATEGORIA, alto, categoria, new_x="LEFT", new_y="TOP", align="L"
        )
        lienzo.fuente(9.6)
        lienzo.pdf.set_xy(lienzo.pdf.l_margin + ANCHO_CATEGORIA + 2, y)
        lienzo.pdf.multi_cell(ancho_items, alto, items, new_x="LMARGIN", new_y="NEXT", align="L")
        lienzo.pdf.set_y(y + n * alto + 0.8)


def _negrita_inicial(texto: str) -> str:
    """«Título — detalle» → «**Título** — detalle» (markdown de fpdf2) para la formación."""
    cabeza, separador, cola = texto.partition(" — ")
    return f"**{cabeza}**{separador}{cola}" if separador else texto


class GeneradorPdfFpdf:
    """`GeneradorPdf` con fpdf2: bytes de un PDF A4 listo para descargar."""

    def cv(self, contenido: ContenidoDocumentos) -> bytes:
        c = contenido
        etiquetas = ETIQUETAS[c.idioma]
        lienzo = _Lienzo(f"{c.nombre} - CV", c.nombre, MARGEN_IZQ_DER, MARGEN_SUP)
        lienzo.parrafo(c.nombre, tam=21, estilo="B", color=TINTA_FUERTE, alto=9)
        lienzo.parrafo(c.titular, tam=11, estilo="B", color=ACENTO, alto=5.2)
        _contacto(lienzo, c)
        lienzo.seccion(etiquetas["perfil"])
        lienzo.parrafo(c.resumen)
        lienzo.seccion(etiquetas["experiencia"])
        for e in c.experiencias:
            _experiencia(lienzo, e)
        if c.proyectos:
            lienzo.seccion(etiquetas["proyectos"])
            for p in c.proyectos:
                _proyecto(lienzo, p)
        if c.habilidades:
            lienzo.seccion(etiquetas["habilidades"])
            _habilidades(lienzo, c.habilidades)
        if c.formacion:
            lienzo.seccion(etiquetas["formacion"])
            for f in c.formacion:
                lienzo.vineta(_negrita_inicial(f), markdown=True)
        if c.idiomas:
            lienzo.seccion(etiquetas["idiomas"])
            lienzo.parrafo(" · ".join(c.idiomas))
        if c.certificaciones:
            lienzo.seccion(etiquetas["certificaciones"])
            for cert in c.certificaciones:
                lienzo.vineta(cert)
        return lienzo.bytes()

    def carta(self, contenido: ContenidoDocumentos) -> bytes:
        c = contenido
        carta = c.carta
        lienzo = _Lienzo(f"{c.nombre} - {carta.empresa}", c.nombre, MARGEN_CARTA, MARGEN_CARTA)
        lienzo.parrafo(c.nombre, tam=16, estilo="B", color=TINTA_FUERTE, alto=7)
        lienzo.parrafo(c.titular, tam=9.5, estilo="B", color=ACENTO, alto=5)
        _contacto(lienzo, c)
        pdf = lienzo.pdf
        pdf.ln(2)
        pdf.set_draw_color(*LINEA)
        pdf.set_line_width(0.25)
        pdf.line(pdf.l_margin, pdf.get_y(), pdf.l_margin + lienzo.ancho, pdf.get_y())
        pdf.ln(7)
        lienzo.parrafo(carta.fecha, tam=10.5, color=GRIS, alto=5.6)
        pdf.ln(4)
        lienzo.parrafo(carta.saludo, tam=10.5, estilo="B", alto=5.6)
        pdf.ln(2)
        for p in carta.parrafos:
            lienzo.parrafo(p, tam=10.5, alto=5.6)
            pdf.ln(3)
        lienzo.parrafo(carta.despedida, tam=10.5, alto=5.6)
        pdf.ln(7)
        lienzo.parrafo(carta.firma, tam=10.5, estilo="B", alto=5.6)
        return lienzo.bytes()
