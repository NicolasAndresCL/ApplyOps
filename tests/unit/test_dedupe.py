"""Deduplicación entre fuentes: `grupo_de` y `agrupar` (dominio puro).

Refactor: Nicolás Cano Leal / Fecha: 2026-12-02
"""

from __future__ import annotations

from datetime import timedelta

import pytest

from applyops.domain.dedupe import (
    LARGO_MAXIMO_GRUPO,
    OfertaAgrupada,
    OtraPublicacion,
    agrupar,
    grupo_de,
)
from applyops.domain.scoring import OfertaPuntuada, Puntaje
from tests.fakes import AHORA, una_oferta, una_puntuada


def _p(total: int = 80, **cambios: object) -> OfertaPuntuada:
    p = una_puntuada(**cambios)
    return OfertaPuntuada(p.oferta, Puntaje(total=total, componentes=()), p.vista_en)


def test_grupo_de_normaliza_mayusculas_tildes_y_puntuacion() -> None:
    a = grupo_de("Acme", "Desarrollador Backend (Python)")
    b = grupo_de("ACME", "desarrollador   backend - PYTHON!")
    assert a == b == "acme|desarrollador backend python"
    assert grupo_de("Café Ñandú", "Ingeniero") == "cafe nandu|ingeniero"


@pytest.mark.parametrize(
    "empresa",
    [
        "Acme",
        "Acme Inc",
        "Acme, Inc.",
        "ACME LLC",
        "Acme Ltd.",
        "Acme S.A.",
        "Acme SpA",
        "Acme GmbH",
    ],
)
def test_grupo_de_quita_la_forma_societaria_de_la_empresa(empresa: str) -> None:
    assert grupo_de(empresa, "Dev") == "acme|dev"


def test_grupo_de_conserva_la_empresa_que_seria_solo_un_sufijo() -> None:
    assert grupo_de("Inc", "Dev") == "inc|dev"
    assert grupo_de("S.A.", "Dev") == "sa|dev"


def test_grupo_de_no_quita_el_seniority_del_titulo() -> None:
    assert grupo_de("Acme", "Senior Python Developer") != grupo_de("Acme", "Python Developer")
    assert grupo_de("Acme", "Python Developer") != grupo_de("Acme", "Python Developer II")


def test_grupo_de_distingue_empresas_y_conserva_otros_alfabetos() -> None:
    assert grupo_de("Acme", "Dev") != grupo_de("Beta", "Dev")
    # Sin la letra latina, dos títulos japoneses distintos no deben colapsar en el mismo grupo.
    assert grupo_de("Acme", "開発者") != grupo_de("Acme", "営業")
    assert grupo_de("Moody's & Co", "Dev") == "moodys and|dev"


def test_grupo_de_acota_el_largo() -> None:
    assert len(grupo_de("e" * 500, "t" * 500)) == LARGO_MAXIMO_GRUPO


def test_agrupar_sin_duplicados_deja_todo_igual_y_en_orden() -> None:
    a = _p(90, id_externo="a", titulo="Dev A")
    b = _p(80, id_externo="b", titulo="Dev B")
    resultado = agrupar([a, b])
    assert [x.representante for x in resultado] == [a, b]
    assert all(x.tambien_en == () for x in resultado)


def test_agrupar_elige_el_mayor_puntaje_y_lista_las_otras() -> None:
    en_a = _p(70, fuente="remotive", id_externo="1", url="https://remotive.com/1")
    en_b = _p(90, fuente="greenhouse", id_externo="2", url="https://gh.io/2")
    en_c = _p(80, fuente="himalayas", id_externo="3", url="https://himalayas.app/3")
    (grupo,) = agrupar([en_a, en_b, en_c])
    assert grupo.representante is en_b
    assert grupo.tambien_en == (
        OtraPublicacion("himalayas", "himalayas:3", "https://himalayas.app/3"),
        OtraPublicacion("remotive", "remotive:1", "https://remotive.com/1"),
    )


def test_agrupar_agrupa_aunque_cambien_tildes_mayusculas_y_forma_societaria() -> None:
    a = _p(80, id_externo="1", empresa="Café Inc.", titulo="Backend Engineer")
    b = _p(80, fuente="otra", id_externo="2", empresa="CAFE", titulo="backend  engineer")
    assert len(agrupar([a, b])) == 1


def test_agrupar_empate_de_puntaje_prefiere_la_que_publica_sueldo() -> None:
    sin_sueldo = _p(80, fuente="a", sueldo_min_usd=None, sueldo_max_usd=None)
    con_sueldo = _p(80, fuente="b", sueldo_min_usd=2000, sueldo_max_usd=None)
    assert agrupar([sin_sueldo, con_sueldo])[0].representante is con_sueldo


def test_agrupar_empate_de_sueldo_prefiere_la_mas_reciente() -> None:
    vieja = _p(80, fuente="a", publicada_en=AHORA - timedelta(days=5))
    nueva = _p(80, fuente="b", publicada_en=AHORA)
    sin_fecha = _p(80, fuente="c", publicada_en=None)
    assert agrupar([vieja, sin_fecha, nueva])[0].representante is nueva
    # Sin fecha cuenta como la más antigua.
    assert agrupar([sin_fecha, vieja])[0].representante is vieja


def test_agrupar_empate_total_desempata_por_clave() -> None:
    b = _p(80, fuente="b", id_externo="1")
    a = _p(80, fuente="a", id_externo="1")
    assert agrupar([b, a])[0].representante is a


def test_agrupar_conserva_el_orden_de_aparicion_de_los_grupos() -> None:
    primero = _p(95, id_externo="1", titulo="Dev A")
    segundo = _p(90, id_externo="2", titulo="Dev B")
    hermana_del_primero = _p(60, fuente="otra", id_externo="3", titulo="Dev A")
    resultado = agrupar([primero, segundo, hermana_del_primero])
    assert [x.representante for x in resultado] == [primero, segundo]
    assert resultado[0].tambien_en == (
        OtraPublicacion("otra", "otra:3", "https://ejemplo.cl/ofertas/1"),
    )


def test_agrupar_trata_igual_a_las_manuales() -> None:
    manual = _p(70, fuente="manual", id_externo="abc")
    auto = _p(85, fuente="greenhouse", id_externo="9")
    (grupo,) = agrupar([manual, auto])
    assert isinstance(grupo, OfertaAgrupada)
    assert grupo.representante is auto
    assert [o.fuente for o in grupo.tambien_en] == ["manual"]


def test_agrupar_lista_vacia() -> None:
    assert agrupar([]) == []


def test_una_oferta_y_otra_con_distinto_titulo_no_se_agrupan() -> None:
    a = una_oferta(titulo="Backend Developer")
    b = una_oferta(id_externo="2", titulo="Backend Developer Senior")
    assert grupo_de(a.empresa, a.titulo) != grupo_de(b.empresa, b.titulo)
