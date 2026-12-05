"""Repositorio de oportunidades externas contra una base real creada con las migraciones.

Cubre la idempotencia, que releer no pisa la primera vez vista ni el vínculo con el embudo, el
vencimiento por fuente, el orden y los filtros de la bandeja, las fechas con zona y el recorte de
textos largos. La 0008 se compara contra los modelos en `test_repo_sqlalchemy.py`. Desde el
2026-12-05 también el desempate por fecha de publicación cuando no hay cierre, y
`actualizar_puntajes` (re-puntuar): solo cambia el puntaje, ignora claves inexistentes y trabaja
por tandas.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-05
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone

import pytest
from sqlalchemy import event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from applyops.adapters.outbound import repo_oportunidades_externas_sqlalchemy as modulo_repo
from applyops.adapters.outbound.repo_oportunidades_externas_sqlalchemy import (
    RepoOportunidadesExternasSqlAlchemy,
)
from applyops.domain.errores import OportunidadExternaNoEncontradaError
from applyops.domain.servicios.oportunidades_externas import (
    OportunidadExterna,
    OportunidadPuntuada,
    puntuar_oportunidad,
)
from applyops.domain.servicios.puertos import FiltroOportunidades
from tests.fakes import AHORA, RepoOportunidadesEnMemoria, un_criterios, una_externa

pytestmark = pytest.mark.integracion


@pytest.fixture
def repo(sesiones: sessionmaker[Session]) -> RepoOportunidadesExternasSqlAlchemy:
    return RepoOportunidadesExternasSqlAlchemy(sesiones)


def _puntuada(externa: OportunidadExterna | None = None, visto: datetime = AHORA):  # type: ignore[no-untyped-def]
    externa = externa or una_externa()
    return OportunidadPuntuada(
        oportunidad=externa,
        puntaje=puntuar_oportunidad(externa, un_criterios(), AHORA),
        vista_por_primera_vez=visto,
        vista_por_ultima_vez=visto,
    )


def test_ida_y_vuelta_conserva_todo_con_fechas_aware(
    repo: RepoOportunidadesExternasSqlAlchemy,
) -> None:
    santiago = timezone(timedelta(hours=-3))
    externa = una_externa(cierra_en=datetime(2026, 12, 12, 9, 0, tzinfo=santiago))
    assert repo.guardar([_puntuada(externa)]) == 1

    leida = repo.obtener(externa.clave)

    assert leida.oportunidad == una_externa(cierra_en=datetime(2026, 12, 12, 12, 0, tzinfo=UTC))
    assert leida.oportunidad.cierra_en is not None and leida.oportunidad.cierra_en.tzinfo
    assert leida.vista_por_primera_vez == AHORA and leida.vista_por_primera_vez.tzinfo
    assert leida.puntaje == _puntuada(externa).puntaje
    assert leida.vencida_en is None and leida.oportunidad_embudo_id is None


def test_guardar_dos_veces_es_idempotente_y_conserva_primera_vez_vista(
    repo: RepoOportunidadesExternasSqlAlchemy,
) -> None:
    assert repo.guardar([_puntuada()]) == 1
    despues = AHORA + timedelta(days=2)
    editada = una_externa(titulo="Título corregido")
    assert repo.guardar([_puntuada(editada, visto=despues)]) == 0

    leida = repo.obtener(editada.clave)
    assert leida.oportunidad.titulo == "Título corregido"
    assert leida.vista_por_primera_vez == AHORA, "la primera vez vista no se pisa"
    assert leida.vista_por_ultima_vez == despues
    assert len(repo.listar(FiltroOportunidades())) == 1


def test_releer_no_pisa_el_vinculo_con_el_embudo_y_revive_una_vencida(
    repo: RepoOportunidadesExternasSqlAlchemy,
) -> None:
    externa = una_externa()
    repo.guardar([_puntuada(externa)])
    repo.marcar_en_embudo(externa.clave, "op1")
    repo.marcar_vencidas("mercadopublico", [], AHORA)
    assert repo.obtener(externa.clave).vencida

    repo.guardar([_puntuada(externa)])

    leida = repo.obtener(externa.clave)
    assert leida.oportunidad_embudo_id == "op1"
    assert not leida.vencida

    repo.marcar_en_embudo(externa.clave, None)
    assert repo.obtener(externa.clave).oportunidad_embudo_id is None


def test_marcar_vencidas_por_fuente_y_sin_repetir(
    repo: RepoOportunidadesExternasSqlAlchemy,
) -> None:
    gob = una_externa(fuente="getonboard_freelance", id_externo="g1", tipo="freelance")
    repo.guardar(
        [
            _puntuada(una_externa()),
            _puntuada(una_externa(id_externo="2")),
            _puntuada(gob),
        ]
    )
    vence = AHORA + timedelta(hours=1)

    assert repo.marcar_vencidas("mercadopublico", ["mercadopublico:1000-1-LE26"], vence) == 1
    assert repo.obtener("mercadopublico:2").vencida_en == vence
    assert not repo.obtener(gob.clave).vencida, "otra fuente no se toca"
    assert repo.marcar_vencidas("mercadopublico", ["mercadopublico:1000-1-LE26"], vence) == 0
    # Sin vigentes: se vence todo lo vigente de esa fuente.
    assert repo.marcar_vencidas("getonboard_freelance", [], vence) == 1


def test_listar_ordena_filtra_y_limita(repo: RepoOportunidadesExternasSqlAlchemy) -> None:
    pronto = una_externa(id_externo="a", cierra_en=AHORA + timedelta(days=8))
    tarde = una_externa(id_externo="b", cierra_en=AHORA + timedelta(days=20))
    sin_cierre = una_externa(id_externo="c", cierra_en=None)
    descartada = una_externa(id_externo="d", titulo="Obras de software")
    repo.guardar([_puntuada(x) for x in (tarde, sin_cierre, descartada, pronto)])
    repo.marcar_vencidas(
        "mercadopublico", [x.clave for x in (tarde, sin_cierre, descartada)], AHORA
    )

    def ids(**filtro: object) -> list[str]:
        return [x.oportunidad.id_externo for x in repo.listar(FiltroOportunidades(**filtro))]  # type: ignore[arg-type]

    orden = ids()
    assert sorted(orden) == ["b", "c"], "sin la descartada ni la vencida (a)"
    puntajes = [x.puntaje.total for x in repo.listar(FiltroOportunidades())]
    assert puntajes == sorted(puntajes, reverse=True)
    # A igual puntaje: cierra antes primero y sin fecha al final, luego por clave.
    iguales = [x for x in repo.listar(FiltroOportunidades()) if x.puntaje.total == puntajes[0]]
    fechas = [x.oportunidad.cierra_en for x in iguales]
    con_fecha = [f for f in fechas if f is not None]
    assert con_fecha == sorted(con_fecha)
    assert all(f is not None for f in fechas[: len(con_fecha)])
    assert sorted(ids(incluir_descartadas=True)) == ["b", "c", "d"]
    assert sorted(ids(incluir_descartadas=True, incluir_vencidas=True)) == ["a", "b", "c", "d"]
    assert len(ids(limite=2)) == 2
    assert ids(min_puntaje=101) == []
    assert ids(fuente="getonboard_freelance") == []


def test_a_igual_puntaje_y_sin_cierre_gana_la_publicada_mas_reciente(
    repo: RepoOportunidadesExternasSqlAlchemy,
) -> None:
    # Los encargos freelance no traen cierre: sin este desempate salían por clave (azar).
    vieja = una_externa(id_externo="a", cierra_en=None, publicada_en=AHORA - timedelta(days=9))
    nueva = una_externa(id_externo="b", cierra_en=None, publicada_en=AHORA - timedelta(days=1))
    sin_fecha = una_externa(id_externo="c", cierra_en=None, publicada_en=None)
    repo.guardar([_puntuada(x) for x in (sin_fecha, vieja, nueva)])

    listadas = repo.listar(FiltroOportunidades())

    assert len({x.puntaje.total for x in listadas}) == 1, "el test supone el mismo puntaje"
    assert [x.oportunidad.id_externo for x in listadas] == ["b", "a", "c"]


def test_el_doble_en_memoria_ordena_igual_que_el_repo_sql(
    repo: RepoOportunidadesExternasSqlAlchemy,
) -> None:
    # Los tests unitarios usan el doble: si ordenara distinto, no verían una regresión del orden.
    escenario = [
        una_externa(id_externo="a", cierra_en=None, publicada_en=AHORA - timedelta(days=9)),
        una_externa(id_externo="b", cierra_en=None, publicada_en=AHORA - timedelta(days=1)),
        una_externa(id_externo="c", cierra_en=None, publicada_en=None),
        una_externa(id_externo="d", cierra_en=AHORA + timedelta(days=20)),
        una_externa(id_externo="e", cierra_en=AHORA + timedelta(days=8)),
        una_externa(id_externo="f", titulo="Obras de software"),
    ]
    doble = RepoOportunidadesEnMemoria()
    for destino in (repo, doble):
        destino.guardar([_puntuada(x) for x in escenario])

    def orden(r: RepoOportunidadesExternasSqlAlchemy | RepoOportunidadesEnMemoria) -> list[str]:
        filtro = FiltroOportunidades(incluir_descartadas=True)
        return [x.oportunidad.id_externo for x in r.listar(filtro)]

    assert orden(doble) == orden(repo)
    assert orden(repo)[:5] == ["e", "d", "b", "a", "c"]


def test_listar_incluye_vencidas_solo_si_se_piden(
    repo: RepoOportunidadesExternasSqlAlchemy,
) -> None:
    repo.guardar([_puntuada()])
    repo.marcar_vencidas("mercadopublico", [], AHORA)
    assert repo.listar(FiltroOportunidades()) == []
    assert len(repo.listar(FiltroOportunidades(incluir_vencidas=True))) == 1


def test_textos_largos_se_recortan_al_largo_de_la_columna(
    repo: RepoOportunidadesExternasSqlAlchemy,
) -> None:
    externa = una_externa(
        titulo="T" * 900,
        comprador="C" * 900,
        unidad="U" * 900,
        region="R" * 900,
        tipo="X" * 50,
        moneda="M" * 30,
    )
    repo.guardar([_puntuada(externa)])
    leida = repo.obtener(externa.clave).oportunidad
    assert len(leida.titulo) == 500
    assert len(leida.comprador) == 510
    assert (leida.unidad, leida.region) == ("U" * 510, "R" * 510)
    assert (leida.tipo, leida.moneda) == ("X" * 20, "M" * 10)


def test_guardar_nada_no_hace_nada(repo: RepoOportunidadesExternasSqlAlchemy) -> None:
    assert repo.guardar([]) == 0


def test_una_inexistente_lanza_no_encontrada(repo: RepoOportunidadesExternasSqlAlchemy) -> None:
    with pytest.raises(OportunidadExternaNoEncontradaError):
        repo.obtener("mercadopublico:nada")
    with pytest.raises(OportunidadExternaNoEncontradaError):
        repo.marcar_en_embudo("mercadopublico:nada", "op1")


def test_listar_filtra_vistas_desde_antes_del_limite(
    repo: RepoOportunidadesExternasSqlAlchemy,
) -> None:
    vieja = _puntuada(una_externa(id_externo="vieja"), visto=AHORA - timedelta(days=3))
    nueva = _puntuada(una_externa(id_externo="nueva"), visto=AHORA)
    repo.guardar([vieja, nueva])

    filtro = FiltroOportunidades(limite=1, vistas_desde=AHORA - timedelta(hours=24))

    assert [p.oportunidad.id_externo for p in repo.listar(filtro)] == ["nueva"]


def test_actualizar_puntajes_solo_cambia_el_puntaje(
    repo: RepoOportunidadesExternasSqlAlchemy,
) -> None:
    externa = una_externa()
    repo.guardar([_puntuada(externa)])
    repo.marcar_en_embudo(externa.clave, "op-1")
    antes = repo.obtener(externa.clave)
    descarte = puntuar_oportunidad(externa, un_criterios(palabras_excluidas=("software",)), AHORA)

    assert (
        repo.actualizar_puntajes({externa.clave: descarte, "mercadopublico:no-existe": descarte})
        == 1
    )

    despues = repo.obtener(externa.clave)
    assert despues.puntaje == descarte
    assert despues.descartada_motivo == "El título contiene «software»"
    assert despues.oportunidad == antes.oportunidad
    assert (despues.vista_por_primera_vez, despues.vista_por_ultima_vez) == (
        antes.vista_por_primera_vez,
        antes.vista_por_ultima_vez,
    )
    assert (despues.oportunidad_embudo_id, despues.vencida_en) == ("op-1", None)


def test_actualizar_puntajes_por_tandas(
    repo: RepoOportunidadesExternasSqlAlchemy, motor: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(modulo_repo, "TANDA_CLAVES", 2)
    externas = [una_externa(id_externo=str(i)) for i in range(5)]
    repo.guardar([_puntuada(e) for e in externas])
    cero = puntuar_oportunidad(externas[0], un_criterios(palabras_excluidas=("software",)), AHORA)
    selects: list[int] = []

    def contar(_conn, _cursor, sentencia, parametros, _contexto, _many):  # type: ignore[no-untyped-def]
        if (
            sentencia.lstrip().upper().startswith("SELECT")
            and "oportunidades_externas" in sentencia
        ):
            selects.append(len(parametros) if isinstance(parametros, (list, tuple, dict)) else 0)

    event.listen(motor, "before_cursor_execute", contar)
    try:
        assert repo.actualizar_puntajes({e.clave: cero for e in externas}) == 5
    finally:
        event.remove(motor, "before_cursor_execute", contar)
    # 5 claves en tandas de 2 = 3 consultas, ninguna con más de 2 claves (Sourcery, PR #24).
    assert len(selects) == 3
    assert max(selects) <= 2
    assert {repo.obtener(e.clave).puntaje.total for e in externas} == {0}
    assert repo.actualizar_puntajes({}) == 0


def test_listar_sin_limite_trae_todas(repo: RepoOportunidadesExternasSqlAlchemy) -> None:
    repo.guardar([_puntuada(una_externa(id_externo=str(i))) for i in range(60)])
    assert len(repo.listar(FiltroOportunidades())) == 50
    assert len(repo.listar(FiltroOportunidades(limite=None))) == 60
