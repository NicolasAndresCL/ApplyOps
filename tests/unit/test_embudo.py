"""Embudo comercial: transiciones del dominio y caso de uso sobre el repositorio en memoria.

Refactor: Nicolás Cano Leal / Fecha: 2026-11-29
"""

from __future__ import annotations

from datetime import timedelta

import pytest

from applyops.application.servicios.embudo import DatosProspecto, GestionarEmbudo
from applyops.domain.errores import (
    OportunidadNoEncontradaError,
    ProspectoInvalidoError,
    ProspectoNoEncontradoError,
    TransicionInvalidaError,
)
from applyops.domain.servicios.embudo import TRANSICIONES, Canal, Etapa, Oportunidad
from tests.fakes import AHORA, RepoEmbudoEnMemoria, ids_secuenciales


def _oportunidad(**cambios: object) -> Oportunidad:
    datos: dict[str, object] = {
        "id": "o1", "prospecto_id": "p1", "titulo": "Back-office de despachos",
        "creada_en": AHORA, "actualizada_en": AHORA,
    }  # fmt: skip
    datos.update(cambios)
    return Oportunidad(**datos)  # type: ignore[arg-type]


@pytest.fixture
def repo() -> RepoEmbudoEnMemoria:
    return RepoEmbudoEnMemoria()


@pytest.fixture
def embudo(repo: RepoEmbudoEnMemoria) -> GestionarEmbudo:
    return GestionarEmbudo(repo, reloj=lambda: AHORA, generar_id=ids_secuenciales())


# --- Dominio -----------------------------------------------------------------------------


def test_recorrido_feliz_deja_historial() -> None:
    o = _oportunidad()
    for i, etapa in enumerate((Etapa.CONTACTADO, Etapa.REUNION, Etapa.PROPUESTA, Etapa.GANADO)):
        o = o.avanzar(etapa, AHORA + timedelta(days=i + 1), nota=f"paso {i}")
    assert o.etapa is Etapa.GANADO
    assert o.cerrada
    assert [c.hacia for c in o.historial] == [
        Etapa.CONTACTADO, Etapa.REUNION, Etapa.PROPUESTA, Etapa.GANADO,
    ]  # fmt: skip
    assert o.actualizada_en == AHORA + timedelta(days=4)
    assert o.creada_en == AHORA


def test_se_puede_saltar_la_reunion() -> None:
    o = _oportunidad(etapa=Etapa.CONTACTADO).avanzar(Etapa.PROPUESTA, AHORA)
    assert o.etapa is Etapa.PROPUESTA


@pytest.mark.parametrize(
    ("desde", "hacia"),
    [
        (Etapa.IDENTIFICADO, Etapa.PROPUESTA),
        (Etapa.IDENTIFICADO, Etapa.GANADO),
        (Etapa.REUNION, Etapa.CONTACTADO),
        (Etapa.GANADO, Etapa.PERDIDO),
        (Etapa.PERDIDO, Etapa.CONTACTADO),
    ],
)
def test_transiciones_no_permitidas(desde: Etapa, hacia: Etapa) -> None:
    with pytest.raises(TransicionInvalidaError):
        _oportunidad(etapa=desde).avanzar(hacia, AHORA, motivo="x")


def test_ganado_y_perdido_son_terminales() -> None:
    assert TRANSICIONES[Etapa.GANADO] == frozenset()
    assert TRANSICIONES[Etapa.PERDIDO] == frozenset()
    assert all(Etapa.PERDIDO in TRANSICIONES[e] for e in Etapa if TRANSICIONES[e])


def test_perder_exige_motivo_y_lo_guarda() -> None:
    with pytest.raises(TransicionInvalidaError, match="motivo"):
        _oportunidad().avanzar(Etapa.PERDIDO, AHORA, motivo="  ")
    perdida = _oportunidad().avanzar(Etapa.PERDIDO, AHORA, motivo="Presupuesto bajo")
    assert perdida.motivo_perdida == "Presupuesto bajo"


def test_avanzar_no_modifica_la_original() -> None:
    o = _oportunidad()
    o.avanzar(Etapa.CONTACTADO, AHORA)
    assert o.etapa is Etapa.IDENTIFICADO
    assert o.historial == ()


def test_invariantes() -> None:
    with pytest.raises(ProspectoInvalidoError):
        _oportunidad(titulo="  ")
    with pytest.raises(ProspectoInvalidoError):
        _oportunidad(monto_estimado_usd=-1)


# --- Caso de uso -------------------------------------------------------------------------


def test_registrar_y_abrir(embudo: GestionarEmbudo) -> None:
    p = embudo.registrar_prospecto(
        DatosProspecto(empresa="  Distribuidora Sur ", canal=Canal.LINKEDIN, contacto="Ana")
    )
    assert (p.id, p.empresa, p.creado_en) == ("id1", "Distribuidora Sur", AHORA)
    x = embudo.abrir_oportunidad(p.id, "Back-office de despachos", 3000)
    assert x.oportunidad.etapa is Etapa.IDENTIFICADO
    assert x.prospecto == p
    assert [y.oportunidad.id for y in embudo.listar()] == [x.oportunidad.id]


def test_prospecto_sin_empresa(embudo: GestionarEmbudo) -> None:
    with pytest.raises(ProspectoInvalidoError):
        embudo.registrar_prospecto(DatosProspecto(empresa="   "))


def test_abrir_para_prospecto_inexistente(embudo: GestionarEmbudo) -> None:
    with pytest.raises(ProspectoNoEncontradoError):
        embudo.abrir_oportunidad("nadie", "Algo")


def test_mover_persiste_y_filtra_por_etapa(embudo: GestionarEmbudo) -> None:
    p = embudo.registrar_prospecto(DatosProspecto(empresa="Academia Norte"))
    a = embudo.abrir_oportunidad(p.id, "Agenda con WhatsApp").oportunidad
    embudo.abrir_oportunidad(p.id, "Portal de alumnos")
    movida = embudo.mover(a.id, Etapa.CONTACTADO, nota="DM por LinkedIn")
    assert movida.oportunidad.historial[-1].nota == "DM por LinkedIn"
    assert [x.oportunidad.id for x in embudo.listar(Etapa.CONTACTADO)] == [a.id]
    assert len(embudo.listar(Etapa.IDENTIFICADO)) == 1


def test_borrar_prospecto_borra_sus_oportunidades(
    embudo: GestionarEmbudo, repo: RepoEmbudoEnMemoria
) -> None:
    p = embudo.registrar_prospecto(DatosProspecto(empresa="Ferretería Centro"))
    o = embudo.abrir_oportunidad(p.id, "Inventario").oportunidad
    embudo.borrar_prospecto(p.id)
    assert repo.prospectos == {}
    with pytest.raises(OportunidadNoEncontradaError):
        embudo.obtener(o.id)
    with pytest.raises(ProspectoNoEncontradoError):
        embudo.borrar_prospecto(p.id)
