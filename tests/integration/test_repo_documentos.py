"""Repositorio de documentos generados contra una base real creada con las migraciones.

Congela que los PDF vuelven BYTE A BYTE (incluidos bytes nulos y altos) y que el contenido
pintado sobrevive a la ida y vuelta por JSON, para poder bajar exactamente lo que se envió.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-01
"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, timedelta

import pytest
from sqlalchemy.orm import Session, sessionmaker

from applyops.adapters.outbound.repo_documentos_sqlalchemy import RepoDocumentosSqlAlchemy
from applyops.domain.cv import DocumentoGenerado, Idioma, OrigenRedaccion
from applyops.domain.errores import DocumentoNoEncontradoError
from tests.fakes import AHORA, un_contenido

pytestmark = pytest.mark.integracion

PDF_BINARIO = b"%PDF-1.7\n\x00\x01\xff\xfe binario \x80\x9f\nendobj\n" * 50


@pytest.fixture
def repo(sesiones: sessionmaker[Session]) -> RepoDocumentosSqlAlchemy:
    return RepoDocumentosSqlAlchemy(sesiones)


def _doc(id: str = "d1", postulacion: str = "po1", **cambios: object) -> DocumentoGenerado:
    base = DocumentoGenerado(
        id=id,
        postulacion_id=postulacion,
        creado_en=AHORA,
        idioma=Idioma.ES,
        origen=OrigenRedaccion.PLANTILLA,
        modelo=None,
        motivo_respaldo="Claude no está configurado (sin ANTHROPIC_API_KEY)",
        contenido=un_contenido(),
        hechos_citados=("a1", "a2"),
        cv_pdf=PDF_BINARIO,
        carta_pdf=PDF_BINARIO[::-1],
    )
    return replace(base, **cambios)


def test_ida_y_vuelta_conserva_contenido_bytes_y_zona(repo: RepoDocumentosSqlAlchemy) -> None:
    original = _doc(
        origen=OrigenRedaccion.CLAUDE,
        modelo="claude-opus-5-5",
        motivo_respaldo=None,
        idioma=Idioma.EN,
        contenido=un_contenido(Idioma.EN),
    )
    repo.guardar(original)
    leido = repo.obtener("d1")
    assert leido == original
    assert leido.cv_pdf == PDF_BINARIO
    assert leido.carta_pdf == PDF_BINARIO[::-1]
    assert leido.creado_en.tzinfo is not None
    assert leido.creado_en == AHORA.astimezone(UTC)
    assert leido.hechos_citados == ("a1", "a2")
    assert leido.origen is OrigenRedaccion.CLAUDE
    assert leido.idioma is Idioma.EN


def test_guardar_dos_veces_el_mismo_id_actualiza(repo: RepoDocumentosSqlAlchemy) -> None:
    repo.guardar(_doc())
    repo.guardar(_doc(modelo="otro", origen=OrigenRedaccion.CLAUDE))
    assert repo.obtener("d1").modelo == "otro"
    assert len(repo.listar_por_postulacion("po1")) == 1


def test_obtener_inexistente(repo: RepoDocumentosSqlAlchemy) -> None:
    with pytest.raises(DocumentoNoEncontradoError):
        repo.obtener("nada")


def test_listar_por_postulacion_las_mas_nuevas_primero(repo: RepoDocumentosSqlAlchemy) -> None:
    repo.guardar(_doc("d1", creado_en=AHORA))
    repo.guardar(_doc("d2", creado_en=AHORA + timedelta(hours=2)))
    repo.guardar(_doc("d3", creado_en=AHORA + timedelta(hours=1)))
    repo.guardar(_doc("otro", "po2"))
    assert [d.id for d in repo.listar_por_postulacion("po1")] == ["d2", "d3", "d1"]
    assert [d.id for d in repo.listar_por_postulacion("po2")] == ["otro"]
    assert repo.listar_por_postulacion("nada") == []


def test_borrar_por_postulacion_es_real_cuenta_y_no_toca_otras(
    repo: RepoDocumentosSqlAlchemy,
) -> None:
    repo.guardar(_doc("d1"))
    repo.guardar(_doc("d2"))
    repo.guardar(_doc("d3", "po2"))
    assert repo.borrar_por_postulacion("po1") == 2
    assert repo.listar_por_postulacion("po1") == []
    assert [d.id for d in repo.listar_por_postulacion("po2")] == ["d3"]
    assert repo.borrar_por_postulacion("po1") == 0  # sin versiones no es un error
    assert repo.borrar_por_postulacion("nada") == 0
