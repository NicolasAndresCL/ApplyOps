"""Caso de uso `GenerarDocumentos` sobre fakes: respaldo a plantilla, idioma y borrado.

Congela el contrato del hito 3: sin Claude (o si falla, o si el validador rechaza su texto) el CV y
la carta salen con plantilla y el motivo queda anotado; cada generación es una versión guardada con
sus PDF; el log no lleva el texto redactado ni datos personales.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-01
"""

from __future__ import annotations

import logging
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from applyops.application.documentos import (
    MOTIVO_DESACTIVADO,
    MOTIVO_SIN_CLAUDE,
    GenerarDocumentos,
)
from applyops.application.postulaciones import SeguirPostulaciones
from applyops.domain.cv import DocumentoGenerado, Idioma, OrigenRedaccion, Redaccion
from applyops.domain.errores import (
    DocumentoNoEncontradoError,
    PerfilCvInvalidoError,
    PerfilCvNoConfiguradoError,
    PostulacionNoEncontradaError,
)
from tests.fakes import (
    AHORA,
    FuentePerfilCvFalsa,
    GeneradorPdfFalso,
    RedactorFalso,
    RepoDocumentosEnMemoria,
    RepoEnMemoria,
    RepoPostulacionesEnMemoria,
    ids_secuenciales,
    un_perfil_cv,
    una_puntuada,
)

CLAUDE_OK = Redaccion(
    resumen="Ingeniera backend en Python que reduce reportes de 30 min a 5 min.",
    parrafos_carta=("Me interesa el cargo.", "Trabajo con FastAPI y Docker.", "Gracias."),
    hechos_citados=("a1", "a2"),
)


class Reloj:
    def __init__(self) -> None:
        self.ahora = AHORA

    def __call__(self) -> datetime:
        return self.ahora


class Escenario:
    """Postulación `po1` sobre la oferta `falsa:1` y el caso de uso armado con fakes."""

    def __init__(
        self,
        redactor: RedactorFalso | None = None,
        fuente: FuentePerfilCvFalsa | None = None,
        con_oferta: bool = True,
        **cambios_oferta: object,
    ) -> None:
        self.reloj = Reloj()
        self.postulaciones = RepoPostulacionesEnMemoria()
        self.documentos = RepoDocumentosEnMemoria()
        self.redactor = redactor
        # La postulación guarda la foto de la oferta: se crea con la oferta presente...
        al_crear = RepoEnMemoria()
        al_crear.guardar([una_puntuada(**cambios_oferta)])
        self.seguir = SeguirPostulaciones(
            self.postulaciones,
            al_crear,
            self.reloj,
            ids_secuenciales("po"),
            repo_documentos=self.documentos,
        )
        self.seguir.crear("falsa:1")
        # ...y el caso de uso de documentos ve la bandeja actual (con o sin ella).
        self.ofertas = RepoEnMemoria()
        if con_oferta:
            self.ofertas.guardar([una_puntuada(**cambios_oferta)])
        self.generar = GenerarDocumentos(
            self.postulaciones,
            self.ofertas,
            fuente or FuentePerfilCvFalsa(),
            redactor,
            GeneradorPdfFalso(),
            self.documentos,
            self.reloj,
            ids_secuenciales("doc"),
        )


def test_sin_redactor_genera_con_plantilla_y_guarda_la_version() -> None:
    e = Escenario()
    doc = e.generar.generar("po1")
    assert doc.id == "doc1"
    assert doc.postulacion_id == "po1"
    assert doc.origen is OrigenRedaccion.PLANTILLA
    assert doc.modelo is None
    assert doc.motivo_respaldo == MOTIVO_SIN_CLAUDE
    assert doc.idioma is Idioma.ES
    assert doc.creado_en == AHORA
    assert doc.hechos_citados  # la plantilla también cita los hechos que usó
    assert doc.cv_pdf.startswith(b"%PDF-falso CV Ada Ejemplo")
    assert doc.carta_pdf.startswith(b"%PDF-falso CARTA ACME")
    assert doc.contenido.carta.cargo == "Backend Developer Python"
    assert doc.contenido.carta.saludo == "Estimado equipo de ACME:"
    assert e.documentos.obtener("doc1") == doc
    assert e.generar.listar("po1") == [doc]


def test_con_claude_y_texto_valido_el_origen_es_claude() -> None:
    redactor = RedactorFalso(CLAUDE_OK, modelo="claude-opus-5-5")
    doc = Escenario(redactor).generar.generar("po1")
    assert doc.origen is OrigenRedaccion.CLAUDE
    assert doc.modelo == "claude-opus-5-5"
    assert doc.motivo_respaldo is None
    assert doc.contenido.resumen == CLAUDE_OK.resumen
    assert doc.contenido.carta.parrafos == CLAUDE_OK.parrafos_carta
    assert doc.hechos_citados == ("a1", "a2")


def test_claude_recibe_la_oferta_completa_y_los_hechos_pero_no_los_datos_de_contacto() -> None:
    redactor = RedactorFalso(CLAUDE_OK)
    Escenario(redactor).generar.generar("po1")
    (contexto,) = redactor.contextos
    assert "FastAPI y PostgreSQL" in contexto.oferta_descripcion
    assert "Python" in contexto.oferta_tecnologias
    assert contexto.hechos
    assert "ada@ejemplo.cl" not in repr(contexto)


def test_si_claude_falla_cae_a_la_plantilla_con_el_motivo() -> None:
    redactor = RedactorFalso(motivo_error="timeout")
    doc = Escenario(redactor).generar.generar("po1")
    assert doc.origen is OrigenRedaccion.PLANTILLA
    assert doc.modelo is None
    assert doc.motivo_respaldo == "Claude no respondió: timeout"
    assert len(redactor.contextos) == 1


def test_si_claude_inventa_una_cifra_el_validador_lo_rechaza_y_se_usa_la_plantilla() -> None:
    inventado = Redaccion("Reduje el reporte en 37 minutos.", CLAUDE_OK.parrafos_carta, ("a1",))
    doc = Escenario(RedactorFalso(inventado)).generar.generar("po1")
    assert doc.origen is OrigenRedaccion.PLANTILLA
    assert doc.motivo_respaldo == "El validador rechazó el texto: cifra 37 no está en el perfil"
    assert "37" not in doc.contenido.resumen  # lo que se pinta es la plantilla, no lo inventado


def test_el_motivo_del_validador_resume_a_lo_sumo_tres_hallazgos() -> None:
    muchos = Redaccion(
        "Uso Kafka, Spark, Kubernetes, Rust y 41.", CLAUDE_OK.parrafos_carta, ("a1",)
    )
    doc = Escenario(RedactorFalso(muchos)).generar.generar("po1")
    assert doc.motivo_respaldo is not None
    assert doc.motivo_respaldo.startswith("El validador rechazó el texto: ")
    assert doc.motivo_respaldo.count(";") == 2


def test_usar_claude_false_no_llama_al_redactor() -> None:
    redactor = RedactorFalso(CLAUDE_OK)
    doc = Escenario(redactor).generar.generar("po1", usar_claude=False)
    assert redactor.contextos == []
    assert doc.origen is OrigenRedaccion.PLANTILLA
    assert doc.motivo_respaldo == MOTIVO_DESACTIVADO


def test_el_idioma_por_defecto_es_el_de_la_oferta_si_es_ingles_si_no_espanol() -> None:
    assert Escenario(idioma="en").generar.generar("po1").idioma is Idioma.EN
    assert Escenario(idioma="es").generar.generar("po1").idioma is Idioma.ES
    assert Escenario(idioma="pt").generar.generar("po1").idioma is Idioma.ES
    assert Escenario(idioma=None).generar.generar("po1").idioma is Idioma.ES


def test_el_idioma_pedido_manda_sobre_el_de_la_oferta() -> None:
    e = Escenario(idioma="en")
    doc = e.generar.generar("po1", idioma=Idioma.ES)
    assert doc.idioma is Idioma.ES
    en = Escenario(idioma="es").generar.generar("po1", idioma=Idioma.EN)
    assert en.contenido.carta.saludo == "Dear ACME team,"


def test_si_la_oferta_ya_no_esta_usa_el_titulo_y_la_empresa_de_la_postulacion() -> None:
    e = Escenario()
    e.ofertas.filas.clear()  # la oferta salió de la bandeja
    doc = e.generar.generar("po1")
    assert doc.contenido.carta.cargo == "Backend Developer Python"
    assert doc.contenido.carta.empresa == "ACME"
    assert doc.idioma is Idioma.ES


def test_postulacion_inexistente() -> None:
    with pytest.raises(PostulacionNoEncontradaError):
        Escenario().generar.generar("nada")


def test_perfil_no_configurado_no_guarda_nada() -> None:
    fuente = FuentePerfilCvFalsa(error=PerfilCvNoConfiguradoError("perfil/perfil.yaml"))
    e = Escenario(fuente=fuente)
    with pytest.raises(PerfilCvNoConfiguradoError, match=r"perfil\.example\.yaml"):
        e.generar.generar("po1")
    assert e.documentos.filas == {}


def test_estado_del_redactor() -> None:
    sin = Escenario().generar.estado_redactor()
    assert (sin.perfil_configurado, sin.redactor, sin.modelo, sin.problema) == (
        True,
        "plantilla",
        None,
        None,
    )
    con = Escenario(RedactorFalso(CLAUDE_OK, modelo="m")).generar.estado_redactor()
    assert (con.redactor, con.modelo) == ("claude", "m")
    faltante = FuentePerfilCvFalsa(error=PerfilCvNoConfiguradoError("perfil/perfil.yaml"))
    estado = Escenario(fuente=faltante).generar.estado_redactor()
    assert estado.perfil_configurado is False
    assert estado.problema is not None
    assert "perfil.example.yaml" in estado.problema
    roto = FuentePerfilCvFalsa(error=PerfilCvInvalidoError("perfil.yaml: persona.nombre: falta"))
    assert Escenario(fuente=roto).generar.estado_redactor().problema == (
        "perfil.yaml: persona.nombre: falta"
    )


def test_cada_generacion_es_una_version_nueva_y_se_listan_las_mas_nuevas_primero() -> None:
    e = Escenario()
    primero = e.generar.generar("po1")
    e.reloj.ahora = AHORA + timedelta(hours=1)
    segundo = e.generar.generar("po1")
    assert [d.id for d in e.generar.listar("po1")] == [segundo.id, primero.id]
    assert e.generar.obtener(primero.id) == primero


def test_obtener_y_listar_inexistentes() -> None:
    e = Escenario()
    with pytest.raises(DocumentoNoEncontradoError):
        e.generar.obtener("nada")
    with pytest.raises(PostulacionNoEncontradaError):
        e.generar.listar("nada")


def test_el_nombre_del_pdf_usa_la_fecha_local_de_chile() -> None:
    e = Escenario()
    e.reloj.ahora = datetime(2026, 12, 2, 2, 30, tzinfo=UTC)  # aún es 1-dic a las 23:30 en Chile
    doc = e.generar.generar("po1")
    assert e.generar.nombre_pdf(doc, "CV") == "CV_ACME_2026-12-01.pdf"
    assert doc.contenido.carta.fecha == "1 de diciembre de 2026"


def test_borrar_la_postulacion_borra_sus_documentos_y_solo_los_suyos() -> None:
    e = Escenario()
    e.generar.generar("po1")
    e.generar.generar("po1")
    otro = e.documentos.obtener("doc1")
    e.documentos.guardar(_con_otra_postulacion(otro))
    e.seguir.borrar("po1")
    assert [d.postulacion_id for d in e.documentos.filas.values()] == ["otra"]
    with pytest.raises(PostulacionNoEncontradaError):
        e.seguir.obtener("po1")


def test_borrar_una_postulacion_inexistente_no_toca_documentos() -> None:
    e = Escenario()
    e.generar.generar("po1")
    with pytest.raises(PostulacionNoEncontradaError):
        e.seguir.borrar("nada")
    assert len(e.documentos.filas) == 1


def test_el_log_registra_origen_y_modelo_pero_no_el_texto_ni_datos_personales(
    caplog: pytest.LogCaptureFixture,
) -> None:
    redactor = RedactorFalso(CLAUDE_OK, modelo="claude-opus-5-5")
    with caplog.at_level(logging.INFO):
        Escenario(redactor).generar.generar("po1")
    registro = next(r for r in caplog.records if r.getMessage() == "Documentos generados")
    assert registro.__dict__["origen"] == "claude"
    assert registro.__dict__["modelo"] == "claude-opus-5-5"
    assert registro.__dict__["hallazgos"] == 0
    volcado = caplog.text + repr(registro.__dict__)
    for privado in ("Ada Ejemplo", "ada@ejemplo.cl", "1111 2222", CLAUDE_OK.resumen):
        assert privado not in volcado


def test_el_rechazo_del_validador_se_loguea_sin_el_texto(caplog: pytest.LogCaptureFixture) -> None:
    inventado = Redaccion("Reduje el reporte en 37 minutos.", CLAUDE_OK.parrafos_carta, ("a1",))
    with caplog.at_level(logging.WARNING):
        Escenario(RedactorFalso(inventado)).generar.generar("po1")
    registro = next(r for r in caplog.records if "validador" in r.getMessage())
    assert registro.__dict__["hallazgos"] == 1
    assert "37 minutos" not in caplog.text


def test_el_perfil_se_carga_en_cada_generacion_para_que_editarlo_no_pida_reiniciar() -> None:
    fuente = FuentePerfilCvFalsa(un_perfil_cv())
    e = Escenario(fuente=fuente)
    e.generar.generar("po1")
    e.generar.generar("po1")
    assert fuente.cargas == 2


def _con_otra_postulacion(doc: DocumentoGenerado) -> DocumentoGenerado:
    return replace(doc, id="docX", postulacion_id="otra")
