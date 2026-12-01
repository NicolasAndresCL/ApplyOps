"""Repositorio de postulaciones contra una base real creada con las migraciones.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-01
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy.orm import Session, sessionmaker

from applyops.adapters.outbound.repo_postulaciones_sqlalchemy import RepoPostulacionesSqlAlchemy
from applyops.domain.errores import PostulacionDuplicadaError, PostulacionNoEncontradaError
from applyops.domain.postulaciones import EstadoPostulacion, Postulacion
from tests.fakes import AHORA

pytestmark = pytest.mark.integracion

E = EstadoPostulacion


@pytest.fixture
def repo(sesiones: sessionmaker[Session]) -> RepoPostulacionesSqlAlchemy:
    return RepoPostulacionesSqlAlchemy(sesiones)


def _postulacion(id: str = "po1", oferta_clave: str = "falsa:1") -> Postulacion:
    return Postulacion(
        id=id,
        oferta_clave=oferta_clave,
        titulo="Backend Python",
        empresa="ACME",
        url="https://ejemplo.cl/1",
        creada_en=AHORA,
        actualizada_en=AHORA,
    )


def test_ida_y_vuelta_con_historial_y_fechas_aware(repo: RepoPostulacionesSqlAlchemy) -> None:
    p = (
        _postulacion()
        .avanzar(E.POSTULADA, AHORA + timedelta(hours=1), nota="LinkedIn")
        .anotar("Escribí al reclutador", AHORA + timedelta(hours=2))
        .avanzar(E.RECHAZADA, AHORA + timedelta(hours=3), motivo="Buscan senior")
    )
    repo.guardar(p)
    leida = repo.obtener("po1")
    assert leida == p
    assert leida.creada_en.tzinfo is not None
    assert leida.actualizada_en.tzinfo is not None
    assert leida.postulada_en is not None
    assert leida.postulada_en.tzinfo is not None
    assert all(e.momento.tzinfo is not None for e in leida.historial)
    assert leida.motivo_cierre == "Buscan senior"


def test_guardar_actualiza_por_id_y_la_oferta_conserva_su_postulacion(
    repo: RepoPostulacionesSqlAlchemy,
) -> None:
    repo.guardar(_postulacion())
    repo.guardar(_postulacion().avanzar(E.POSTULADA, AHORA + timedelta(days=1)))
    assert [p.estado for p in repo.listar()] == [E.POSTULADA]


def test_unique_por_oferta_se_traduce_a_duplicada(repo: RepoPostulacionesSqlAlchemy) -> None:
    repo.guardar(_postulacion("po1"))
    with pytest.raises(PostulacionDuplicadaError):
        repo.guardar(_postulacion("po2"))  # otra postulación para la misma oferta
    assert [p.id for p in repo.listar()] == ["po1"]
    # La sesión sigue sirviendo tras el rechazo.
    repo.guardar(_postulacion("po3", "falsa:3"))
    assert {p.id for p in repo.listar()} == {"po1", "po3"}


def test_obtener_por_oferta(repo: RepoPostulacionesSqlAlchemy) -> None:
    assert repo.obtener_por_oferta("falsa:1") is None
    repo.guardar(_postulacion())
    encontrada = repo.obtener_por_oferta("falsa:1")
    assert encontrada is not None
    assert encontrada.id == "po1"


def test_listar_por_actividad_y_por_estado(repo: RepoPostulacionesSqlAlchemy) -> None:
    repo.guardar(_postulacion("po1", "falsa:1"))
    repo.guardar(_postulacion("po2", "falsa:2"))
    repo.guardar(_postulacion("po2", "falsa:2").avanzar(E.POSTULADA, AHORA + timedelta(days=1)))
    assert [p.id for p in repo.listar()] == ["po2", "po1"]
    assert [p.id for p in repo.listar(E.POSTULADA)] == ["po2"]
    assert repo.listar(E.OFERTA) == []


def test_borrar(repo: RepoPostulacionesSqlAlchemy) -> None:
    repo.guardar(_postulacion())
    repo.borrar("po1")
    assert repo.listar() == []
    with pytest.raises(PostulacionNoEncontradaError):
        repo.obtener("po1")
    with pytest.raises(PostulacionNoEncontradaError):
        repo.borrar("po1")
