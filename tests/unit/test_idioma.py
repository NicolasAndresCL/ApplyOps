"""Inferir el idioma que pide una oferta desde su texto (`domain.idioma`).

Los textos son inventados pero calcados de los patrones reales que se midieron el 2026-12-05 contra
96 ofertas de Get on Board con idioma publicado (90 coincidencias; en los 6 desacuerdos la etiqueta
de la fuente contradecía el propio texto).

Refactor: Nicolás Cano Leal / Fecha: 2026-12-05
"""

from __future__ import annotations

import pytest

from applyops.domain.idioma import completar_idioma, inferir_idioma
from tests.fakes import una_oferta

ES = (
    "Buscamos un desarrollador backend para sumarse a nuestro equipo. Trabajarás con Python y "
    "PostgreSQL en el desarrollo de nuestra plataforma. Requisitos: experiencia de 3 años con "
    "APIs, conocimientos de Docker y muy buena comunicación con el resto del equipo."
)
EN = (
    "We are looking for a backend engineer to join our team. You will work with Python and "
    "PostgreSQL on our platform. Requirements: 3 years of experience with APIs, strong skills "
    "in Docker and the ability to communicate with the rest of the team."
)
PT = (
    "Estamos buscando uma pessoa desenvolvedora backend para nossa equipe. Você vai trabalhar com "
    "Python e PostgreSQL na nossa plataforma. Requisitos: experiência de 3 anos com APIs, "
    "conhecimentos em Docker e boa comunicação com os outros membros da equipe."
)


@pytest.mark.parametrize(("texto", "esperado"), [(ES, "es"), (EN, "en"), (PT, "pt")])
def test_reconoce_el_idioma_en_que_esta_escrita(texto: str, esperado: str) -> None:
    assert inferir_idioma("Backend Developer", texto) == esperado


def test_un_texto_corto_no_alcanza_para_decidir() -> None:
    assert inferir_idioma("Backend Developer", "Python, Docker, PostgreSQL.") is None


def test_un_texto_bilingue_no_se_adivina() -> None:
    assert inferir_idioma("Backend Developer", f"{ES}\n\n{EN}") is None


@pytest.mark.parametrize(
    "requisito",
    [
        "Inglés avanzado (excluyente).",
        "Inglés intermedio-avanzado o avanzado (B2/C1).",
        "Habilidades avanzadas de comunicación en inglés, escrita y verbal.",
        "Posición bilingüe.",
    ],
)
def test_escrita_en_espanol_pero_exige_ingles_pide_ingles(requisito: str) -> None:
    # Get on Board marca `lang: en` en estas: el idioma es el que la oferta PIDE.
    assert inferir_idioma("Ingeniero de Software", f"{ES} {requisito}") == "en"


@pytest.mark.parametrize(
    "mencion",
    [
        "Inglés intermedio (deseable).",
        "Git avanzado e inglés técnico de lectura.",
        "Inglés intermedio (B1) de lectura técnica.",
        "Idioma inglés intermedio (B1 MCER).",
    ],
)
def test_ingles_deseable_o_de_lectura_no_es_pedir_ingles(mencion: str) -> None:
    # Cada frase trae una palabra de requisito («intermedio», «avanzado»): sin la regla de lo
    # deseable y la lectura, las cuatro pasarían a pedir inglés (comprobado con una mutación).
    assert inferir_idioma("Ingeniero de Software", f"{ES} {mencion}") == "es"


@pytest.mark.parametrize(
    "requisito",
    ["Fluent Spanish is required.", "Native Spanish speaker.", "You will work in Spanish."],
)
def test_escrita_en_ingles_pero_exige_espanol_pide_espanol(requisito: str) -> None:
    assert inferir_idioma("Backend Engineer", f"{EN} {requisito}") == "es"


def test_espanol_como_plus_no_cambia_nada() -> None:
    # «Fluent Spanish» ya calza con la regla de exigir español: solo el «plus» la anula.
    assert inferir_idioma("Backend Engineer", f"{EN} Fluent Spanish is a plus.") == "en"


@pytest.mark.parametrize(
    "mencion",
    [
        "No se requiere inglés avanzado.",
        "Inglés avanzado no excluyente.",
        "El inglés avanzado no es un requisito.",
        "Inglés avanzado opcional.",
    ],
)
def test_ingles_negado_no_es_pedir_ingles(mencion: str) -> None:
    # Revisión Sourcery, PR #28: cada frase trae «avanzado»; sin las negaciones pedía inglés.
    assert inferir_idioma("Ingeniero de Software", f"{ES} {mencion}") == "es"


def test_espanol_negado_no_es_pedir_espanol() -> None:
    assert inferir_idioma("Backend Engineer", f"{EN} Fluent Spanish is not required.") == "en"


@pytest.mark.parametrize(
    "requisito", ["Fluent English.", "English is required.", "Advanced English."]
)
def test_requisito_de_ingles_escrito_en_ingles_dentro_de_un_texto_en_espanol(
    requisito: str,
) -> None:
    assert inferir_idioma("Ingeniero de Software", f"{ES} {requisito}") == "en"


def test_ignora_las_etiquetas_html() -> None:
    # El atributo trae más palabras en español que el texto en inglés: si contara, ganaría (o
    # empataría) el español.
    atributo = " ".join(["de la el los que con para por una del las"] * 3)
    con_html = f"<p data-x='{atributo}'>{EN}</p>"
    assert inferir_idioma("Backend Engineer", con_html) == "en"


def test_completar_respeta_el_idioma_que_publico_la_fuente() -> None:
    publicada = una_oferta(idioma="pt", descripcion=EN)
    assert completar_idioma(publicada) is publicada


def test_completar_marca_lo_inferido() -> None:
    completada = completar_idioma(una_oferta(idioma=None, descripcion=EN))
    assert (completada.idioma, completada.idioma_inferido) == ("en", True)


def test_completar_sin_certeza_deja_la_oferta_igual() -> None:
    sin_certeza = una_oferta(idioma=None, descripcion="Python y Docker.")
    assert completar_idioma(sin_certeza) is sin_certeza
