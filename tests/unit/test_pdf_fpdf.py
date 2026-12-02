"""PDF del CV y la carta con fpdf2: texto latin-1 seguro y documentos legibles.

`texto_pdf` es la defensa contra el límite de la fuente core Helvetica (solo latin-1): una raya o
una flecha fuera de la tabla no puede tumbar la generación. Los PDF se leen de vuelta con `pypdf`.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-01
"""

from __future__ import annotations

import io
from dataclasses import replace

import pytest
from pypdf import PdfReader

from applyops.adapters.outbound.pdf_fpdf import GeneradorPdfFpdf, texto_pdf
from applyops.domain.cv import ContenidoDocumentos, Idioma, LogroCv
from tests.fakes import un_contenido

PDF = GeneradorPdfFpdf()


def _texto(pdf: bytes) -> str:
    """Todo el texto del PDF con los espacios normalizados (el ajuste de línea parte frases)."""
    lector = PdfReader(io.BytesIO(pdf))
    return " ".join(" ".join(p.extract_text() for p in lector.pages).split())


def _paginas(pdf: bytes) -> int:
    return len(PdfReader(io.BytesIO(pdf)).pages)


# --- texto_pdf ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("entrada", "esperado"),
    [
        ("20—25 min", "20-25 min"),  # raya
        ("20–25 min", "20-25 min"),  # raya corta
        ("de 37 → 10 min", "de 37 -> 10 min"),
        ("a ← b ↔ c ⇒ d", "a <- b <-> c => d"),
        ("espera…", "espera..."),
        ("“hola” y „chao“", '"hola" y "chao"'),
        ("‘a’ y ‚b‘", "'a' y 'b'"),
        ("• uno ▪ dos", "- uno - dos"),
        ("≥ 3, ≤ 4, ≈ 5, ≠ 6", ">= 3, <= 4, ~ 5, != 6"),
        ("✓ hecho", "v hecho"),
        ("10 €", "10 EUR"),
        ("Marca™", "Marca(TM)"),
        ("a\u00a0b\u2009c\u202fd", "a b c d"),  # espacios no cortable, fino y estrecho
        ("sin​ancho", "sinancho"),
    ],
)
def test_texto_pdf_aplica_la_tabla_de_reemplazos(entrada: str, esperado: str) -> None:
    assert texto_pdf(entrada) == esperado


def test_texto_pdf_conserva_el_latin1_y_los_saltos_de_linea() -> None:
    texto = "Ñandú, ¿qué más? Año 2026 · Ingeniería\nsegunda línea\tcon tab"
    assert texto_pdf(texto) == texto


def test_texto_pdf_nunca_deja_algo_fuera_de_latin1() -> None:
    sucio = "ok 😀 日本 ő \x00\x07\x85 fin"
    limpio = texto_pdf(sucio)
    assert limpio.encode("latin-1")  # no lanza
    assert "?" in limpio  # emojis y CJK
    assert "o" in limpio  # «ő» se simplifica a ASCII
    assert "\x00" not in limpio
    assert limpio.startswith("ok ")
    assert limpio.endswith(" fin")


# --- CV y carta ---------------------------------------------------------------------------


@pytest.mark.parametrize("idioma", [Idioma.ES, Idioma.EN])
def test_el_cv_es_un_pdf_con_los_datos_del_perfil(idioma: Idioma) -> None:
    contenido = un_contenido(idioma)
    pdf = PDF.cv(contenido)
    assert pdf.startswith(b"%PDF")
    texto = _texto(pdf)
    assert "Ada Ejemplo" in texto
    assert contenido.titular in texto
    assert contenido.experiencias[0].logros[0].texto in texto
    assert "Acme Logística" in texto
    assert contenido.experiencias[0].periodo.replace("–", "-") in texto
    assert 1 <= _paginas(pdf) <= 2


def test_el_cv_en_ingles_usa_los_titulos_en_ingles() -> None:
    texto = _texto(PDF.cv(un_contenido(Idioma.EN)))
    assert "EXPERIENCE" in texto
    assert "TECHNICAL SKILLS" in texto
    assert "Computer Engineering" in texto


def test_el_cv_tiene_titulo_y_autor_en_los_metadatos() -> None:
    meta = PdfReader(io.BytesIO(PDF.cv(un_contenido()))).metadata
    assert meta is not None
    assert meta.author == "Ada Ejemplo"
    assert meta.title is not None
    assert "Ada Ejemplo" in meta.title


def test_la_carta_es_una_pagina_con_empresa_saludo_y_firma() -> None:
    contenido = un_contenido(empresa="Zeta SA")
    pdf = PDF.carta(contenido)
    assert pdf.startswith(b"%PDF")
    assert _paginas(pdf) == 1
    texto = _texto(pdf)
    assert "Estimado equipo de Zeta SA:" in texto
    assert "Ada Ejemplo" in texto
    assert "1 de diciembre de 2026" in texto
    assert "Atentamente," in texto
    assert contenido.carta.parrafos[0] in texto


def test_rayas_y_flechas_no_rompen_ni_se_pierden() -> None:
    base = un_contenido()
    conflictivo = replace(
        base,
        resumen="Pasé de 20—25 min → <5 min “sin romper” … y con emoji 😀",
        carta=replace(base.carta, parrafos=("Uno — dos → tres …", "Otro 😀 párrafo", "Fin")),
    )
    cv, carta = PDF.cv(conflictivo), PDF.carta(conflictivo)
    assert "20-25 min -> <5 min" in _texto(cv)
    assert '"sin romper"' in _texto(cv)
    assert "Uno - dos -> tres ..." in _texto(carta)


def test_un_cv_largo_pasa_a_otra_pagina_sin_perder_texto() -> None:
    base = un_contenido()
    muchos = tuple(
        LogroCv(f"l{i}", f"Logro número {i} " + "con bastante texto " * 12) for i in range(45)
    )
    largo = replace(
        base, experiencias=(replace(base.experiencias[0], logros=muchos), *base.experiencias[1:])
    )
    pdf = PDF.cv(largo)
    texto = _texto(pdf)
    assert _paginas(pdf) >= 3
    assert "Logro número 44" in texto
    assert "CERTIFICACIONES" in texto


def test_un_cv_sin_secciones_opcionales_ni_contacto_se_genera() -> None:
    base = un_contenido()
    minimo: ContenidoDocumentos = replace(
        base,
        email="",
        telefono="",
        ubicacion="",
        enlaces=(),
        proyectos=(),
        habilidades=(),
        formacion=(),
        idiomas=(),
        certificaciones=(),
        experiencias=tuple(
            replace(e, contexto=None, destacado=None, stack=()) for e in base.experiencias
        ),
    )
    cv, carta = PDF.cv(minimo), PDF.carta(minimo)
    assert "PROYECTOS" not in _texto(cv)
    assert "Ada Ejemplo" in _texto(carta)


def test_proyecto_con_url_y_descripcion() -> None:
    base = un_contenido()
    con_url = replace(
        base,
        proyectos=(
            replace(
                base.proyectos[0], url="https://github.com/ada/vps", descripcion="Descripción corta"
            ),
        ),
    )
    texto = _texto(PDF.cv(con_url))
    assert "Descripción corta" in texto
    assert "repo" in texto
