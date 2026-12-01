"""Caso de uso del seguimiento de postulaciones sobre fakes y con reloj fijo.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-01
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from applyops.application.postulaciones import SeguirPostulaciones
from applyops.domain.errores import (
    OfertaNoEncontradaError,
    PostulacionDuplicadaError,
    PostulacionInvalidaError,
    PostulacionNoEncontradaError,
    TransicionInvalidaError,
)
from applyops.domain.postulaciones import DIAS_SEGUIMIENTO, EstadoPostulacion
from tests.fakes import (
    AHORA,
    RepoEnMemoria,
    RepoPostulacionesEnMemoria,
    ids_secuenciales,
    una_puntuada,
)

E = EstadoPostulacion
SANTIAGO = ZoneInfo("America/Santiago")


class Reloj:
    """Reloj que el test mueve a voluntad."""

    def __init__(self, ahora: datetime = AHORA) -> None:
        self.ahora = ahora

    def __call__(self) -> datetime:
        return self.ahora


@pytest.fixture
def reloj() -> Reloj:
    return Reloj()


@pytest.fixture
def repo_ofertas() -> RepoEnMemoria:
    repo = RepoEnMemoria()
    repo.guardar(
        [una_puntuada(), una_puntuada(id_externo="2", titulo="Data Engineer", empresa="Beta")]
    )
    return repo


@pytest.fixture
def seguir(reloj: Reloj, repo_ofertas: RepoEnMemoria) -> SeguirPostulaciones:
    return SeguirPostulaciones(
        RepoPostulacionesEnMemoria(),
        repo_ofertas,
        reloj=reloj,
        generar_id=ids_secuenciales("po"),
    )


def test_crear_toma_la_foto_de_la_oferta_y_nace_guardada(seguir: SeguirPostulaciones) -> None:
    creada = seguir.crear("falsa:1").postulacion
    assert creada.id == "po1"
    assert creada.estado is E.GUARDADA
    assert (creada.titulo, creada.empresa, creada.url) == (
        "Backend Developer Python",
        "ACME",
        "https://ejemplo.cl/ofertas/1",
    )
    assert creada.oferta_clave == "falsa:1"
    assert creada.creada_en == creada.actualizada_en == AHORA
    assert creada.historial == ()


def test_crear_con_nota_deja_un_evento_inicial(seguir: SeguirPostulaciones) -> None:
    creada = seguir.crear("falsa:1", nota=" Me la pasó Ana ").postulacion
    assert creada.estado is E.GUARDADA
    assert [(e.desde, e.hacia, e.nota) for e in creada.historial] == [
        (E.GUARDADA, E.GUARDADA, "Me la pasó Ana")
    ]


def test_la_foto_sobrevive_si_la_oferta_cambia(
    seguir: SeguirPostulaciones, repo_ofertas: RepoEnMemoria
) -> None:
    seguir.crear("falsa:1")
    repo_ofertas.guardar([una_puntuada(titulo="Otro título", empresa="Otra")])
    assert seguir.obtener("po1").postulacion.titulo == "Backend Developer Python"


def test_crear_oferta_inexistente_es_404(seguir: SeguirPostulaciones) -> None:
    with pytest.raises(OfertaNoEncontradaError):
        seguir.crear("falsa:99")


def test_crear_duplicada_es_409(seguir: SeguirPostulaciones) -> None:
    seguir.crear("falsa:1")
    with pytest.raises(PostulacionDuplicadaError):
        seguir.crear("falsa:1")
    assert len(seguir.listar()) == 1


def test_mover_y_anotar_actualizan_la_actividad(seguir: SeguirPostulaciones, reloj: Reloj) -> None:
    seguir.crear("falsa:1")
    reloj.ahora = AHORA + timedelta(days=1)
    movida = seguir.mover("po1", E.POSTULADA, nota="Por LinkedIn").postulacion
    assert movida.postulada_en == reloj.ahora
    reloj.ahora = AHORA + timedelta(days=2)
    anotada = seguir.anotar("po1", "Primera ronda el lunes").postulacion
    assert anotada.estado is E.POSTULADA
    assert anotada.actualizada_en == reloj.ahora
    assert len(anotada.historial) == 2


def test_mover_invalido_y_anotar_vacio(seguir: SeguirPostulaciones) -> None:
    seguir.crear("falsa:1")
    with pytest.raises(TransicionInvalidaError):
        seguir.mover("po1", E.OFERTA)
    with pytest.raises(PostulacionInvalidaError):
        seguir.anotar("po1", "  ")
    with pytest.raises(PostulacionNoEncontradaError):
        seguir.mover("nada", E.POSTULADA)


def test_obtener_por_oferta(seguir: SeguirPostulaciones) -> None:
    assert seguir.obtener_por_oferta("falsa:1") is None
    seguir.crear("falsa:1")
    encontrada = seguir.obtener_por_oferta("falsa:1")
    assert encontrada is not None
    assert encontrada.postulacion.id == "po1"


def test_listar_por_estado(seguir: SeguirPostulaciones) -> None:
    seguir.crear("falsa:1")
    seguir.crear("falsa:2")
    seguir.mover("po2", E.POSTULADA)
    assert [x.postulacion.id for x in seguir.listar(E.POSTULADA)] == ["po2"]
    assert {x.postulacion.id for x in seguir.listar()} == {"po1", "po2"}


def test_solo_seguimiento_filtra_por_el_reloj(seguir: SeguirPostulaciones, reloj: Reloj) -> None:
    seguir.crear("falsa:1")
    seguir.crear("falsa:2")
    seguir.mover("po1", E.POSTULADA)  # postulada hoy
    seguir.mover("po2", E.POSTULADA)
    reloj.ahora = AHORA + timedelta(days=DIAS_SEGUIMIENTO - 1)
    seguir.anotar("po2", "Les escribí")  # corre su reloj
    reloj.ahora = AHORA + timedelta(days=DIAS_SEGUIMIENTO)
    pendientes = seguir.listar(solo_seguimiento=True)
    assert [x.postulacion.id for x in pendientes] == ["po1"]
    assert pendientes[0].toca_seguimiento
    assert pendientes[0].proximo_seguimiento == AHORA + timedelta(days=DIAS_SEGUIMIENTO)
    assert len(seguir.listar()) == 2


def test_borrar(seguir: SeguirPostulaciones) -> None:
    seguir.crear("falsa:1")
    seguir.borrar("po1")
    assert seguir.listar() == []
    with pytest.raises(PostulacionNoEncontradaError):
        seguir.borrar("po1")
    # Tras borrar, la oferta se puede volver a seguir.
    assert seguir.crear("falsa:1").postulacion.estado is E.GUARDADA


def test_resumen_de_la_semana_de_hoy_en_santiago(seguir: SeguirPostulaciones, reloj: Reloj) -> None:
    seguir.crear("falsa:1")
    seguir.mover("po1", E.POSTULADA)  # miércoles 25-nov
    resumen = seguir.resumen_semanal()
    assert resumen.inicio == datetime(2026, 11, 23, tzinfo=SANTIAGO)
    assert resumen.fin == datetime(2026, 11, 30, tzinfo=SANTIAGO)
    assert resumen.postuladas == 1
    # Una referencia de otra semana no la ve.
    assert seguir.resumen_semanal(date(2026, 12, 2)).postuladas == 0
    # Cualquier día de la semana (aquí el domingo) cae en la misma.
    assert seguir.resumen_semanal(date(2026, 11, 29)).postuladas == 1


def test_domingo_de_noche_en_chile_sigue_en_la_semana_anterior(
    seguir: SeguirPostulaciones, reloj: Reloj
) -> None:
    # Domingo 29-nov 23:30 en Chile (UTC-3 en verano) = lunes 30-nov 02:30 UTC.
    reloj.ahora = datetime(2026, 11, 30, 2, 30, tzinfo=UTC)
    assert reloj.ahora.astimezone(SANTIAGO).strftime("%a %H:%M") == "Sun 23:30"
    seguir.crear("falsa:1")
    seguir.mover("po1", E.POSTULADA)
    resumen = seguir.resumen_semanal()
    assert resumen.inicio == datetime(2026, 11, 23, tzinfo=SANTIAGO)
    assert resumen.postuladas == 1
    # En UTC ya sería lunes y caería en la semana siguiente: no es el caso.
    assert seguir.resumen_semanal(date(2026, 11, 30)).postuladas == 0


def test_zona_inyectable(repo_ofertas: RepoEnMemoria) -> None:
    reloj = Reloj(datetime(2026, 11, 30, 2, 30, tzinfo=UTC))
    en_utc = SeguirPostulaciones(
        RepoPostulacionesEnMemoria(), repo_ofertas, reloj=reloj, zona=ZoneInfo("UTC")
    )
    assert en_utc.resumen_semanal().inicio == datetime(2026, 11, 30, tzinfo=ZoneInfo("UTC"))
