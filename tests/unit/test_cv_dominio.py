"""Dominio del CV: selección determinística, validador de lo redactado y plantilla.

Congela la regla del hito 3: Claude solo reordena y redacta, así que el validador rechaza
cifras y tecnologías que no estén en el perfil y la plantilla (sin IA) siempre pasa el validador.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-01
"""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import date

import pytest

from applyops.domain.cv import (
    MAX_LOGROS,
    MAX_PROYECTOS,
    MIN_LOGROS,
    ContenidoDocumentos,
    Idioma,
    Logro,
    PerfilCv,
    Redaccion,
    Seleccion,
    TextoBilingue,
    armar_contenido,
    construir_contexto,
    fecha_larga,
    formatear_periodo,
    hechos,
    nombre_archivo,
    seleccionar,
    tecnologias_perfil,
    textos_fuente,
)
from applyops.domain.cv_redaccion import (
    MAX_PALABRAS_CARTA,
    MAX_PALABRAS_RESUMEN,
    redactar_con_plantilla,
    tecnologias_en_texto,
    validar_redaccion,
)
from applyops.domain.errores import PerfilCvInvalidoError
from tests.fakes import un_contenido, un_perfil_cv

ES, EN = Idioma.ES, Idioma.EN
PERFIL = un_perfil_cv()
EMPRESA = "Zeta SA"
TITULO = "Backend Developer"


def _sel(texto: str = "", techs: tuple[str, ...] = (), idioma: Idioma = ES) -> Seleccion:
    return seleccionar(PERFIL, texto, techs, idioma)


def _t(*palabras: str) -> str:
    return " ".join(palabras)


def _red(
    resumen: str = "Ingeniera backend en Python y Docker.",
    parrafos: tuple[str, ...] = ("Me interesa el cargo.", "Reduje un reporte.", "Gracias."),
    citados: tuple[str, ...] = ("a1",),
) -> Redaccion:
    return Redaccion(resumen, parrafos, citados)


def _tipos(redaccion: Redaccion, perfil: PerfilCv = PERFIL) -> list[str]:
    return [h.tipo for h in validar_redaccion(redaccion, perfil, EMPRESA, TITULO)]


# --- Perfil -------------------------------------------------------------------------------


def test_texto_bilingue_cae_al_espanol_si_falta_la_traduccion() -> None:
    assert TextoBilingue("hola", "hello").texto(EN) == "hello"
    assert TextoBilingue("hola").texto(EN) == "hola"
    assert TextoBilingue("hola", "  ").texto(EN) == "hola"
    assert TextoBilingue("hola", "hello").todos() == ("hola", "hello")
    assert TextoBilingue("hola").todos() == ("hola",)


def test_hechos_indexa_logros_de_experiencias_y_proyectos() -> None:
    por_id = hechos(PERFIL)
    assert {"a1", "b3", "v1", "o1"} <= set(por_id)
    assert por_id["a1"].texto.es.startswith("Reduje")


def test_tecnologias_del_perfil_sin_duplicados_y_con_el_termino_base() -> None:
    tecnologias = tecnologias_perfil(PERFIL)
    assert "Docker" in tecnologias  # de «Docker (multi-stage)» y de logros/stack
    assert len([t for t in tecnologias if t.casefold() == "docker"]) == 1
    assert "Traefik" in tecnologias


def test_textos_fuente_incluye_ambos_idiomas_anios_y_habilidades() -> None:
    fuente = "\n".join(textos_fuente(PERFIL))
    assert "Cut a report from 30 min" in fuente
    assert "2024" in fuente
    assert "CI from day one" in fuente


@pytest.mark.parametrize(
    ("cambio", "mensaje"),
    [
        ("id_repetido", "repetido"),
        ("id_logro_igual_a_experiencia", "repetido"),
        ("id_vacio", "id vacío"),
        ("hasta_antes_de_desde", "termina antes"),
        ("sin_nombre", "nombre"),
        ("sin_resumen", "resumen"),
        ("logro_sin_texto", "no tiene texto"),
    ],
)
def test_perfil_invalido(cambio: str, mensaje: str) -> None:
    acme, beta = PERFIL.experiencias
    persona = PERFIL.persona
    casos = {
        "id_repetido": {"experiencias": (acme, replace(beta, id="acme"))},
        "id_logro_igual_a_experiencia": {
            "experiencias": (acme, replace(beta, logros=(Logro("acme", TextoBilingue("x")),)))
        },
        "id_vacio": {"experiencias": (replace(acme, id=" "), beta)},
        "hasta_antes_de_desde": {"experiencias": (acme, replace(beta, hasta=date(2020, 1, 1)))},
        "sin_nombre": {"persona": replace(persona, nombre=" ")},
        "sin_resumen": {"resumen_base": TextoBilingue(" ", "x")},
        "logro_sin_texto": {
            "experiencias": (acme, replace(beta, logros=(Logro("z", TextoBilingue("", "x")),)))
        },
    }
    with pytest.raises(PerfilCvInvalidoError, match=mensaje):
        un_perfil_cv(**casos[cambio])


# --- Selección ----------------------------------------------------------------------------


def test_las_experiencias_conservan_el_orden_cronologico_del_perfil() -> None:
    # Aunque la oferta calce mejor con el trabajo antiguo, no se reordenan los trabajos.
    sel = _sel("BigQuery SQL Pandas", ("BigQuery", "SQL", "Pandas"))
    assert [e.experiencia_id for e in sel.experiencias] == ["acme", "beta"]


def test_logros_por_relevancia_y_solo_los_que_calzan() -> None:
    sel = _sel("Python FastAPI", ("Python", "FastAPI"))
    acme, beta = sel.experiencias
    # a1 (Python + FastAPI) antes que a5 (solo Python); b1 es lo único que calza en beta
    # y se completa hasta el mínimo con el primero en orden original.
    assert acme.logro_ids == ("a1", "a5")
    assert beta.logro_ids == ("b1", "b2")


def test_respeta_el_maximo_de_logros_por_experiencia() -> None:
    texto = "Python FastAPI Docker GitHub Actions PostgreSQL Selenium NiceGUI scikit-learn"
    sel = _sel(texto)
    assert len(sel.experiencias[0].logro_ids) == MAX_LOGROS
    # a4 no calza con nada (solo etiquetas) y es el que queda fuera.
    assert "a4" not in sel.experiencias[0].logro_ids


def test_sin_coincidencias_completa_el_minimo_en_orden_original() -> None:
    sel = _sel("Cobol mainframe")
    assert sel.experiencias[0].logro_ids == ("a1", "a2")
    assert len(sel.experiencias[1].logro_ids) == MIN_LOGROS


def test_experiencia_con_menos_logros_que_el_minimo_los_muestra_todos() -> None:
    acme, beta = PERFIL.experiencias
    una = replace(beta, logros=beta.logros[:1])
    sel = seleccionar(un_perfil_cv(experiencias=(acme, una)), "", (), ES)
    assert sel.experiencias[1].logro_ids == ("b1",)


def test_logros_del_mismo_grupo_quedan_juntos() -> None:
    texto = "Python Selenium NiceGUI FastAPI"
    ids = _sel(texto).experiencias[0].logro_ids
    posicion = {i: n for n, i in enumerate(ids)}
    # a5 y a6 comparten grupo: contiguos aunque a1 (sin grupo) puntúe más que a6.
    assert abs(posicion["a5"] - posicion["a6"]) == 1


def test_proyectos_por_relevancia_con_tope() -> None:
    sel = _sel("PostgreSQL", ("PostgreSQL",))
    assert [p.proyecto_id for p in sel.proyectos] == ["p-mnemo", "p-vps", "p-cmd"]
    assert len(sel.proyectos) == MAX_PROYECTOS


def test_habilidades_pedidas_por_la_oferta_van_primero_y_el_resto_conserva_el_orden() -> None:
    sel = _sel("Buscamos BigQuery y Docker", ("BigQuery", "Docker"))
    assert sel.habilidades[0] == (
        "Docker (multi-stage)",
        "BigQuery",
        "SQL",
        "Pandas",
        "FastAPI",
        "Python",
    )


def test_habilidades_en_el_idioma_pedido() -> None:
    assert _sel(idioma=EN).habilidades[1] == ("CI from day one", "ADRs")


def test_destacados_para_la_carta_son_los_mas_relevantes() -> None:
    sel = _sel("Python FastAPI Docker", ("Python", "FastAPI", "Docker"))
    assert sel.destacados[0] == "a1"
    assert len(sel.destacados) == 3


def test_seleccion_es_determinista() -> None:
    assert _sel("Python Docker", ("Python",)) == _sel("Python Docker", ("Python",))


# --- Contexto, contenido y serialización -------------------------------------------------


def test_el_contexto_del_redactor_no_lleva_datos_de_contacto() -> None:
    sel = _sel("Python", ("Python",))
    contexto = construir_contexto(PERFIL, sel, "Backend", "Acme", "Python en remoto")
    volcado = repr(contexto)
    assert "ada@ejemplo.cl" not in volcado
    assert "+56 9 1111 2222" not in volcado
    assert "github.com" not in volcado
    assert {h.id for h in contexto.hechos} == set(sel.logro_ids)
    assert contexto.titular == "Ingeniera backend · Python y Docker"


def test_contenido_en_espanol_e_ingles() -> None:
    es = un_contenido(ES)
    en = un_contenido(EN)
    assert es.experiencias[0].periodo == "ene. 2024 – presente"
    assert en.experiencias[0].periodo == "Jan 2024 – present"
    assert es.experiencias[1].periodo == "mar. 2021 – dic. 2023"
    assert es.carta.saludo == "Estimado equipo de Acme:"
    assert en.carta.saludo == "Dear Acme team,"
    assert (es.carta.despedida, en.carta.despedida) == ("Atentamente,", "Sincerely,")
    assert es.carta.fecha == "1 de diciembre de 2026"
    assert en.carta.fecha == "December 1, 2026"
    assert es.titular != en.titular
    assert es.formacion[0].startswith("Ingeniería")


def test_contenido_ida_y_vuelta_por_json() -> None:
    original = un_contenido(EN)
    leido = ContenidoDocumentos.desde_dict(json.loads(json.dumps(original.a_dict())))
    assert leido == original


def test_formatos_de_fecha_y_nombre_de_archivo() -> None:
    assert formatear_periodo(date(2020, 9, 1), date(2021, 1, 1), ES) == "sept. 2020 – ene. 2021"
    assert fecha_larga(date(2026, 3, 9), ES) == "9 de marzo de 2026"
    assert nombre_archivo("CV", "Acme Logística S.A.", date(2026, 12, 1)) == (
        "CV_Acme_Logistica_S_A_2026-12-01.pdf"
    )
    assert nombre_archivo("Carta", "???", date(2026, 12, 1)) == "Carta_empresa_2026-12-01.pdf"


# --- Validador ----------------------------------------------------------------------------


def test_un_texto_que_solo_usa_hechos_del_perfil_pasa() -> None:
    texto = Redaccion(
        "Ingeniera backend en Python; en Acme Logística reduje un reporte de 30 min a 5 min.",
        ("Trabajo con FastAPI y Docker desde 2024.", "Armé una base de 12,000 filas.", "Gracias."),
        ("a1", "a3"),
    )
    assert validar_redaccion(texto, PERFIL, EMPRESA, TITULO) == ()


def test_cifra_inventada() -> None:
    hallazgos = validar_redaccion(
        _red(resumen="Reduje el reporte en 37 minutos."), PERFIL, EMPRESA, TITULO
    )
    assert [(h.tipo, h.detalle) for h in hallazgos] == [
        ("cifra_inventada", "cifra 37 no está en el perfil")
    ]


@pytest.mark.parametrize(
    "frase",
    [
        "Una base de 12.000 filas.",  # miles con punto (así está en el perfil en español)
        "Una base de 12,000 filas.",  # miles con coma (así está en inglés)
        "Unos ~5.000 pedidos al día.",
        "Entre 5–30 min de reporte.",  # rango: cada extremo existe en el perfil
        "Desde 2024 en Acme.",  # año de una experiencia
        "Un reporte de 30 min a <5 min.",
    ],
)
def test_cifras_que_si_existen_en_el_perfil_no_se_rechazan(frase: str) -> None:
    assert _tipos(_red(resumen=frase)) == []


@pytest.mark.parametrize("frase", ["Un reporte de 5–31 min.", "Desde 2019 en el rubro.", "13.000"])
def test_cifras_fuera_del_perfil_se_rechazan(frase: str) -> None:
    assert _tipos(_red(resumen=frase)) == ["cifra_inventada"]


def test_compara_el_numero_y_no_el_formato() -> None:
    perfil = un_perfil_cv(
        resumen_base=TextoBilingue("Más de 2.600+ tests y un 0,11 % de error", "2,600+ tests")
    )
    assert _tipos(_red(resumen="Tengo 2,600 tests y 0.11 % de error."), perfil) == []
    assert _tipos(_red(resumen="Tengo 26 tests."), perfil) == ["cifra_inventada"]
    assert _tipos(_red(resumen="Tengo 2.601 tests."), perfil) == ["cifra_inventada"]


def test_tecnologia_inventada() -> None:
    hallazgos = validar_redaccion(
        _red(resumen="Experta en Kafka y kubernetes."), PERFIL, EMPRESA, TITULO
    )
    assert sorted(h.detalle for h in hallazgos) == [
        "tecnología Kafka no está en el perfil",
        "tecnología Kubernetes no está en el perfil",
    ]


def test_tecnologias_del_perfil_no_se_rechazan() -> None:
    assert _tipos(_red(resumen="Python, FastAPI, Docker, PostgreSQL, Traefik y BigQuery.")) == []


def test_java_no_se_confunde_con_javascript_ni_go_con_una_palabra_comun() -> None:
    hallazgos = validar_redaccion(_red(resumen="Uso JavaScript."), PERFIL, EMPRESA, TITULO)
    assert [h.detalle for h in hallazgos] == ["tecnología JavaScript no está en el perfil"]
    assert _tipos(_red(resumen="Voy a go to production con calma.")) == []
    assert _tipos(_red(resumen="Programo en Go y Rust.")) == ["tecnologia_inventada"] * 2


def test_el_nombre_de_la_empresa_y_el_titulo_de_la_oferta_no_cuentan_como_afirmaciones() -> None:
    redaccion = _red(resumen="Me interesa Kafka Labs 2030 y el cargo de Backend Developer Java.")
    assert validar_redaccion(redaccion, PERFIL, "Kafka Labs 2030", "Backend Developer Java") == ()
    assert _tipos(redaccion) != []  # sin ignorarlos, sí se rechaza


def test_hechos_citados() -> None:
    assert _tipos(_red(citados=())) == ["sin_hechos"]
    hallazgos = validar_redaccion(_red(citados=("a1", "zzz")), PERFIL, EMPRESA, TITULO)
    assert [(h.tipo, h.detalle) for h in hallazgos] == [
        ("hecho_inexistente", "Cita el hecho 'zzz', que no existe en el perfil")
    ]


def test_limites_de_largo() -> None:
    assert _tipos(_red(resumen=_t(*["a"] * MAX_PALABRAS_RESUMEN))) == []
    assert _tipos(_red(resumen=_t(*["a"] * (MAX_PALABRAS_RESUMEN + 1)))) == ["largo"]
    assert _tipos(_red(resumen="  ")) == ["vacio"]
    assert _tipos(_red(parrafos=("uno",))) == ["largo"]  # carta de un solo párrafo
    assert _tipos(_red(parrafos=("a",) * 6)) == ["largo"]
    assert _tipos(_red(parrafos=("a", "", "c"))) == ["vacio"]
    justo = (_t(*["a"] * (MAX_PALABRAS_CARTA // 3)),) * 3
    assert _tipos(_red(parrafos=justo)) == []
    largo = (_t(*["a"] * (MAX_PALABRAS_CARTA // 3 + 1)),) * 3
    assert _tipos(_red(parrafos=largo)) == ["largo"]


def test_tecnologias_en_texto_usa_el_vocabulario_y_el_perfil() -> None:
    encontradas = tecnologias_en_texto(PERFIL, "Usamos Python, kubernetes, Traefik y go to market")
    assert set(encontradas) == {"Python", "Kubernetes", "Traefik"}


# --- Plantilla ----------------------------------------------------------------------------


@pytest.mark.parametrize("idioma", [ES, EN])
def test_la_plantilla_siempre_pasa_el_validador(idioma: Idioma) -> None:
    sel = _sel("Python FastAPI Docker", ("Python", "FastAPI", "Docker"), idioma)
    redaccion = redactar_con_plantilla(PERFIL, sel, TITULO, EMPRESA, idioma)
    assert validar_redaccion(redaccion, PERFIL, EMPRESA, TITULO) == ()
    assert len(redaccion.parrafos_carta) == 3
    assert EMPRESA in redaccion.parrafos_carta[0]
    assert TITULO in redaccion.parrafos_carta[0]
    assert redaccion.resumen == PERFIL.resumen_base.texto(idioma)
    # Los logros salen literales, en el idioma pedido.
    texto_logro = hechos(PERFIL)[redaccion.hechos_citados[0]].texto.texto(idioma)
    assert texto_logro in redaccion.parrafos_carta[1]
    assert 1 <= len(redaccion.hechos_citados) <= 3


def test_plantilla_en_ingles_usa_el_cierre_en_ingles() -> None:
    sel = _sel("Python", ("Python",), EN)
    cierre = redactar_con_plantilla(PERFIL, sel, TITULO, EMPRESA, EN).parrafos_carta[2]
    assert "Thank you" in cierre


def test_plantilla_corta_los_logros_largos_y_agrega_el_punto_final() -> None:
    largo = _t(*["palabra"] * 120)
    acme = PERFIL.experiencias[0]
    logros = tuple(
        Logro(f"x{i}", TextoBilingue(largo if i else "Sin punto final"), ("Python",))
        for i in range(3)
    )
    perfil = un_perfil_cv(experiencias=(replace(acme, logros=logros), PERFIL.experiencias[1]))
    sel = seleccionar(perfil, "Python", ("Python",), ES)
    redaccion = redactar_con_plantilla(perfil, sel, TITULO, EMPRESA, ES)
    assert redaccion.hechos_citados == ("x0", "x1")  # el tercero pasaría de 170 palabras
    assert "Sin punto final." in redaccion.parrafos_carta[1]


def test_armar_contenido_conserva_los_ids_de_lo_seleccionado() -> None:
    perfil = un_perfil_cv()
    sel = seleccionar(perfil, "Docker", ("Docker",), ES)
    contenido = armar_contenido(
        perfil, sel, redactar_con_plantilla(perfil, sel, "T", "E", ES), "T", "E", date(2026, 1, 2)
    )
    ids = [lg.id for e in contenido.experiencias for lg in e.logros]
    assert ids == [i for e in sel.experiencias for i in e.logro_ids]
