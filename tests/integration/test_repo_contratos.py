"""Repositorio de contratos contra una base real creada con las migraciones.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-01
"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, timedelta

import pytest
from sqlalchemy.orm import Session, sessionmaker

from applyops.adapters.outbound.repo_contratos_sqlalchemy import RepoContratosSqlAlchemy
from applyops.domain.errores import ContratoNoEncontradoError
from applyops.domain.servicios.contratos import Contrato, EstadoContrato, TipoEvento
from tests.fakes import AHORA, un_catalogo

pytestmark = pytest.mark.integracion

E = EstadoContrato


@pytest.fixture
def repo(sesiones: sessionmaker[Session]) -> RepoContratosSqlAlchemy:
    return RepoContratosSqlAlchemy(sesiones)


def _contrato(
    id: str = "ct1", oportunidad: str = "op1", prospecto: str = "pr1", plan: str = "estandar"
) -> Contrato:
    return Contrato.firmar(
        id=id,
        oportunidad_id=oportunidad,
        prospecto_id=prospecto,
        empresa="Acme",
        plan=un_catalogo().buscar_plan(plan),
        inicio=date(2026, 1, 10),
        momento=AHORA,
    )


def test_ida_y_vuelta_con_historial_horas_y_fechas(repo: RepoContratosSqlAlchemy) -> None:
    c = (
        _contrato()
        .registrar_horas(date(2026, 1, 20), 1.5, "Parche", AHORA)
        .pausar(date(2026, 3, 15), AHORA + timedelta(hours=1), nota="Vacaciones")
        .reanudar(date(2026, 5, 5), AHORA + timedelta(hours=2))
        .cambiar_plan(
            un_catalogo().buscar_plan("pro"), date(2026, 6, 1), AHORA + timedelta(hours=3)
        )
        .registrar_horas(date(2026, 6, 2), 2, "", AHORA + timedelta(hours=4))
        .terminar(date(2026, 8, 31), AHORA + timedelta(hours=5), "Cambió de proveedor")
    )
    repo.guardar(c)
    leido = repo.obtener("ct1")
    assert leido == c
    # Las fechas efectivas siguen siendo `date` y los instantes siguen llevando zona.
    assert type(leido.inicio) is date
    assert leido.fin == date(2026, 8, 31)
    assert all(type(e.fecha) is date for e in leido.historial)
    assert all(type(h.fecha) is date for h in leido.horas)
    assert leido.creado_en.tzinfo is not None
    assert leido.actualizado_en.tzinfo is not None
    assert leido.creado_en == AHORA.astimezone(UTC)
    assert [e.tipo for e in leido.historial] == [
        TipoEvento.ALTA,
        TipoEvento.PAUSA,
        TipoEvento.REANUDACION,
        TipoEvento.CAMBIO_PLAN,
        TipoEvento.TERMINO,
    ]
    assert leido.historial[1].nota == "Vacaciones"
    assert (leido.historial[3].precio_mensual_usd, leido.historial[3].horas_mes) == (500, 8)
    assert leido.motivo_termino == "Cambió de proveedor"
    assert (leido.horas[0].horas, leido.horas[0].nota) == (1.5, "Parche")


def test_guardar_actualiza_por_id(repo: RepoContratosSqlAlchemy) -> None:
    repo.guardar(_contrato())
    repo.guardar(_contrato().pausar(date(2026, 3, 1), AHORA + timedelta(days=1)))
    assert [c.estado for c in repo.listar()] == [E.PAUSADO]


def test_obtener_inexistente(repo: RepoContratosSqlAlchemy) -> None:
    with pytest.raises(ContratoNoEncontradoError):
        repo.obtener("nada")


def test_listar_por_actividad_y_por_estado(repo: RepoContratosSqlAlchemy) -> None:
    repo.guardar(_contrato("ct1", "op1", "pr1"))
    repo.guardar(_contrato("ct2", "op2", "pr2"))
    repo.guardar(_contrato("ct2", "op2", "pr2").pausar(date(2026, 3, 1), AHORA + timedelta(days=1)))
    assert [c.id for c in repo.listar()] == ["ct2", "ct1"]
    assert [c.id for c in repo.listar(E.PAUSADO)] == ["ct2"]
    assert [c.id for c in repo.listar(E.ACTIVO)] == ["ct1"]
    assert repo.listar(E.TERMINADO) == []


def test_de_oportunidad_incluye_los_terminados_y_ordena_por_creacion(
    repo: RepoContratosSqlAlchemy,
) -> None:
    viejo = _contrato("ct1", "op1").terminar(date(2026, 2, 1), AHORA, "Fin")
    nuevo = replace(_contrato("ct2", "op1"), creado_en=AHORA + timedelta(days=1))
    otra = _contrato("ct3", "op2", "pr2")
    for c in (viejo, nuevo, otra):
        repo.guardar(c)
    assert [c.id for c in repo.de_oportunidad("op1")] == ["ct2", "ct1"]
    assert [c.id for c in repo.de_oportunidad("op2")] == ["ct3"]
    assert repo.de_oportunidad("nada") == []


def test_borrar_de_prospecto_es_real_y_cuenta_lo_borrado(repo: RepoContratosSqlAlchemy) -> None:
    repo.guardar(_contrato("ct1", "op1", "pr1"))
    repo.guardar(_contrato("ct2", "op2", "pr1").terminar(date(2026, 2, 1), AHORA, "Fin"))
    repo.guardar(_contrato("ct3", "op3", "pr2"))
    assert repo.borrar_de_prospecto("pr1") == 2
    assert [c.id for c in repo.listar()] == ["ct3"]
    assert repo.borrar_de_prospecto("pr1") == 0  # sin contratos no es un error
    assert repo.borrar_de_prospecto("nada") == 0
