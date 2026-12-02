"""Consulta de la bandeja con la misma vacante agrupada: se agrupa ANTES de aplicar el límite.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-02
"""

from __future__ import annotations

from datetime import timedelta

import pytest

from applyops.application.consultar import TOPE_ANTES_DE_AGRUPAR, ConsultarOfertas
from applyops.domain.errores import OfertaNoEncontradaError
from applyops.domain.puertos import FiltroOfertas
from tests.fakes import AHORA, RepoEnMemoria, una_puntuada


def _caso(repo: RepoEnMemoria) -> ConsultarOfertas:
    return ConsultarOfertas(repo, reloj=lambda: AHORA)


def _repo(*ofertas: object) -> RepoEnMemoria:
    repo = RepoEnMemoria()
    repo.guardar(list(ofertas))  # type: ignore[arg-type]
    return repo


def test_la_misma_vacante_en_dos_fuentes_sale_una_vez_con_su_tambien_en() -> None:
    repo = _repo(
        una_puntuada(fuente="getonboard", id_externo="a", url="https://g/a"),
        una_puntuada(fuente="remotive", id_externo="b", url="https://r/b"),
        una_puntuada(fuente="lever", id_externo="c", titulo="Otro cargo", url="https://l/c"),
    )
    bandeja = _caso(repo).listar(FiltroOfertas())

    assert len(bandeja) == 2
    agrupada = next(g for g in bandeja if len(g.tambien_en) == 1)
    otra = agrupada.tambien_en[0]
    assert {agrupada.representante.oferta.fuente, otra.fuente} == {"getonboard", "remotive"}


def test_se_agrupa_antes_de_aplicar_el_limite() -> None:
    """Con límite 2 y 3 publicaciones de la misma vacante + 1 distinta, salen 2 grupos."""
    repo = _repo(
        una_puntuada(fuente="a", id_externo="1"),
        una_puntuada(fuente="b", id_externo="2"),
        una_puntuada(fuente="c", id_externo="3"),
        una_puntuada(fuente="d", id_externo="4", titulo="Otro cargo"),
    )
    bandeja = _caso(repo).listar(FiltroOfertas(limite=2))

    assert len(bandeja) == 2
    assert sorted(len(g.tambien_en) for g in bandeja) == [0, 2]


def test_el_tope_previo_a_agrupar_es_mayor_que_el_limite_maximo_de_la_api() -> None:
    assert TOPE_ANTES_DE_AGRUPAR >= 500


def test_el_detalle_trae_las_hermanas_vigentes() -> None:
    repo = _repo(
        una_puntuada(fuente="getonboard", id_externo="a", url="https://g/a"),
        una_puntuada(fuente="remotive", id_externo="b", url="https://r/b"),
    )
    detalle = _caso(repo).obtener("remotive:b")

    assert detalle.representante.oferta.clave == "remotive:b"
    assert [(h.fuente, h.clave, h.url) for h in detalle.tambien_en] == [
        ("getonboard", "getonboard:a", "https://g/a")
    ]


def test_el_detalle_de_una_oferta_sola_no_tiene_hermanas() -> None:
    repo = _repo(una_puntuada(fuente="getonboard", id_externo="a"))
    assert _caso(repo).obtener("getonboard:a").tambien_en == ()


def test_el_detalle_de_una_oferta_inexistente_falla() -> None:
    with pytest.raises(OfertaNoEncontradaError):
        _caso(RepoEnMemoria()).obtener("x:nope")


def test_una_oferta_expirada_por_fecha_no_sale_en_la_bandeja() -> None:
    repo = _repo(
        una_puntuada(fuente="himalayas", id_externo="a", vence_en=AHORA - timedelta(seconds=1)),
        una_puntuada(fuente="himalayas", id_externo="b", titulo="Otro", vence_en=AHORA),
        una_puntuada(fuente="himalayas", id_externo="c", titulo="Tercero", vence_en=None),
        una_puntuada(
            fuente="himalayas", id_externo="d", titulo="Cuarto", vence_en=AHORA + timedelta(days=1)
        ),
    )
    claves = [g.representante.oferta.clave for g in _caso(repo).listar(FiltroOfertas())]
    assert sorted(claves) == ["himalayas:c", "himalayas:d"]


def test_incluir_vencidas_tambien_muestra_las_expiradas_por_fecha() -> None:
    repo = _repo(una_puntuada(id_externo="a", vence_en=AHORA - timedelta(days=1)))
    assert len(_caso(repo).listar(FiltroOfertas(incluir_vencidas=True))) == 1


def test_la_expirada_no_es_representante_ni_aparece_en_tambien_en() -> None:
    repo = _repo(
        una_puntuada(fuente="himalayas", id_externo="a", vence_en=AHORA - timedelta(days=1)),
        una_puntuada(fuente="getonboard", id_externo="b"),
        una_puntuada(fuente="remotive", id_externo="c"),
    )
    bandeja = _caso(repo).listar(FiltroOfertas())
    assert len(bandeja) == 1
    assert [p.fuente for p in bandeja[0].tambien_en] != []
    assert "himalayas" not in {p.fuente for p in bandeja[0].tambien_en}
    detalle = _caso(repo).obtener("getonboard:b")
    assert [h.fuente for h in detalle.tambien_en] == ["remotive"]


def test_el_detalle_de_una_expirada_responde_marcandola_vencida() -> None:
    vence = AHORA - timedelta(days=2)
    repo = _repo(una_puntuada(fuente="himalayas", id_externo="a", vence_en=vence))
    detalle = _caso(repo).obtener("himalayas:a")
    assert detalle.representante.vencida_en == vence


def test_el_detalle_respeta_la_vencida_por_recoleccion_ya_marcada() -> None:
    repo = _repo(una_puntuada(fuente="himalayas", id_externo="a", vence_en=AHORA - timedelta(1)))
    repo.marcar_vencidas("himalayas", [], AHORA - timedelta(hours=1))
    assert _caso(repo).obtener("himalayas:a").representante.vencida_en == AHORA - timedelta(hours=1)
