"""Repositorio del embudo contra una base real creada con las migraciones.

Refactor: Nicolás Cano Leal / Fecha: 2026-11-29
"""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta

import pytest
from sqlalchemy.orm import Session, sessionmaker

from applyops.adapters.outbound.repo_embudo_sqlalchemy import RepoEmbudoSqlAlchemy
from applyops.domain.errores import OportunidadNoEncontradaError, ProspectoNoEncontradoError
from applyops.domain.servicios.cotizacion import SeleccionCotizacion
from applyops.domain.servicios.embudo import Canal, Etapa, Oportunidad, Prospecto
from tests.fakes import AHORA

pytestmark = pytest.mark.integracion


@pytest.fixture
def repo(sesiones: sessionmaker[Session]) -> RepoEmbudoSqlAlchemy:
    return RepoEmbudoSqlAlchemy(sesiones)


def _prospecto(id: str = "p1", **cambios: object) -> Prospecto:
    datos: dict[str, object] = {"id": id, "empresa": "Distribuidora Sur",
                                "canal": Canal.LINKEDIN, "creado_en": AHORA}  # fmt: skip
    datos.update(cambios)
    return Prospecto(**datos)  # type: ignore[arg-type]


def _oportunidad(id: str = "o1", prospecto_id: str = "p1") -> Oportunidad:
    return Oportunidad(
        id=id, prospecto_id=prospecto_id, titulo="Despachos", creada_en=AHORA,
        actualizada_en=AHORA, monto_estimado_usd=3000,
    )  # fmt: skip


def test_ida_y_vuelta_con_historial(repo: RepoEmbudoSqlAlchemy) -> None:
    repo.guardar_prospecto(_prospecto(contacto="Ana", notas="Vino por un post"))
    o = (
        _oportunidad()
        .avanzar(Etapa.CONTACTADO, AHORA + timedelta(hours=1), nota="DM")
        .avanzar(Etapa.PERDIDO, AHORA + timedelta(hours=2), motivo="Sin presupuesto")
    )
    repo.guardar_oportunidad(o)
    leida = repo.obtener_oportunidad("o1")
    assert leida == o
    assert leida.historial[0].momento.tzinfo is not None
    assert repo.obtener_prospecto("p1") == _prospecto(contacto="Ana", notas="Vino por un post")


def test_guarda_la_seleccion_de_cotizacion(repo: RepoEmbudoSqlAlchemy) -> None:
    repo.guardar_prospecto(_prospecto())
    seleccion = SeleccionCotizacion("esencial", ("integracion", "integracion"), "pro", 10)
    repo.guardar_oportunidad(replace(_oportunidad(), seleccion=seleccion))
    assert repo.obtener_oportunidad("o1").seleccion == seleccion
    repo.guardar_oportunidad(replace(_oportunidad(), seleccion=None))
    assert repo.obtener_oportunidad("o1").seleccion is None


def test_guardar_actualiza_y_lista_por_etapa(repo: RepoEmbudoSqlAlchemy) -> None:
    repo.guardar_prospecto(_prospecto())
    repo.guardar_oportunidad(_oportunidad("o1"))
    repo.guardar_oportunidad(_oportunidad("o2"))
    movida = _oportunidad("o2").avanzar(Etapa.CONTACTADO, AHORA + timedelta(days=1))
    repo.guardar_oportunidad(movida)
    assert [o.id for o in repo.listar_oportunidades()] == ["o2", "o1"]
    assert [o.id for o in repo.listar_oportunidades(Etapa.CONTACTADO)] == ["o2"]


def test_borrar_prospecto_en_cascada(repo: RepoEmbudoSqlAlchemy) -> None:
    repo.guardar_prospecto(_prospecto("p1"))
    repo.guardar_prospecto(_prospecto("p2", empresa="Academia Norte"))
    repo.guardar_oportunidad(_oportunidad("o1", "p1"))
    repo.guardar_oportunidad(_oportunidad("o2", "p2"))
    repo.borrar_prospecto("p1")
    assert [p.id for p in repo.listar_prospectos()] == ["p2"]
    assert [o.id for o in repo.listar_oportunidades()] == ["o2"]
    with pytest.raises(OportunidadNoEncontradaError):
        repo.obtener_oportunidad("o1")
    with pytest.raises(ProspectoNoEncontradoError):
        repo.borrar_prospecto("p1")
