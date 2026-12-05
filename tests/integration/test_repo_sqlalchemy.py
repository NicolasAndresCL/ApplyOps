"""Repositorio SQLAlchemy contra una base real (SQLite o PostgreSQL según el entorno).

Desde la 0.15.0 cubre `actualizar_puntajes` (solo el puntaje, por tandas), `listar` sin límite,
`idioma_inferido` y la migración 0010 que infiere el idioma de lo ya guardado.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-05
"""

from __future__ import annotations

import os
import time
from dataclasses import replace
from datetime import timedelta

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import Engine, event, inspect, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker

import applyops.adapters.outbound.repo_sqlalchemy as modulo_repo
from applyops.adapters.outbound.modelos_sqlalchemy import Base
from applyops.adapters.outbound.repo_sqlalchemy import RepoOfertasSqlAlchemy
from applyops.domain.dedupe import grupo_de
from applyops.domain.errores import OfertaNoEncontradaError
from applyops.domain.oferta import Modalidad, Seniority
from applyops.domain.puertos import IDIOMA_NO_INDICA, FiltroOfertas
from applyops.domain.scoring import OfertaPuntuada, puntuar
from applyops.infra.db import crear_motor
from tests.fakes import AHORA, un_perfil, una_oferta
from tests.integration.conftest import _migrar

pytestmark = pytest.mark.integracion


def _puntuada(**cambios: object) -> OfertaPuntuada:
    oferta = una_oferta(**cambios)
    return OfertaPuntuada(oferta, puntuar(oferta, un_perfil()), AHORA)


@pytest.fixture
def repo(sesiones: sessionmaker[Session]) -> RepoOfertasSqlAlchemy:
    return RepoOfertasSqlAlchemy(sesiones, reloj=lambda: AHORA)


def test_las_migraciones_coinciden_con_los_modelos(motor: Engine) -> None:
    """Si alguien cambia un modelo sin migración, este test lo detecta."""
    with motor.connect() as conexion:
        diferencias = compare_metadata(MigrationContext.configure(conexion), Base.metadata)
    assert diferencias == []


def test_ida_y_vuelta_conserva_todos_los_campos(repo: RepoOfertasSqlAlchemy) -> None:
    original = _puntuada(paises=("Chile", "Perú"), idioma="en", idioma_inferido=True)
    assert repo.guardar([original]) == 1
    leida = repo.obtener(original.oferta.clave)

    assert leida.oferta == original.oferta
    assert leida.puntaje == original.puntaje
    assert leida.vista_en == AHORA
    assert leida.oferta.publicada_en is not None
    assert leida.oferta.publicada_en.tzinfo is not None


def test_guardar_es_idempotente_y_actualiza_sin_tocar_vista_en(
    repo: RepoOfertasSqlAlchemy,
) -> None:
    primera = _puntuada()
    repo.guardar([primera])

    cambiada = _puntuada(titulo="Backend Developer Python Sr", seniority=Seniority.SENIOR)
    cambiada = replace(cambiada, vista_en=AHORA + timedelta(days=1))
    assert repo.guardar([cambiada]) == 0

    leida = repo.obtener(primera.oferta.clave)
    assert leida.oferta.titulo == "Backend Developer Python Sr"
    assert leida.puntaje == cambiada.puntaje
    assert leida.vista_en == AHORA, "vista_en registra la primera aparición"


def test_guardar_lote_con_nuevas_y_existentes(repo: RepoOfertasSqlAlchemy) -> None:
    repo.guardar([_puntuada(id_externo="a")])
    assert repo.guardar([_puntuada(id_externo="a"), _puntuada(id_externo="b")]) == 1
    assert repo.guardar([]) == 0


def test_listar_ordena_y_filtra(repo: RepoOfertasSqlAlchemy) -> None:
    repo.guardar(
        [
            _puntuada(id_externo="alta"),
            _puntuada(id_externo="media", modalidad=Modalidad.PRESENCIAL, paises=("Chile",)),
            _puntuada(id_externo="vieja", publicada_en=AHORA - timedelta(days=3)),
            _puntuada(id_externo="descartada", titulo="Ventas"),
        ]
    )
    claves = [p.oferta.id_externo for p in repo.listar(FiltroOfertas())]
    # A igual puntaje, la publicada más recientemente va primero.
    assert claves == ["alta", "vieja", "media"]

    assert len(repo.listar(FiltroOfertas(incluir_descartadas=True))) == 4
    assert [p.oferta.id_externo for p in repo.listar(FiltroOfertas(min_puntaje=90))] == [
        "alta",
        "vieja",
    ]
    assert len(repo.listar(FiltroOfertas(limite=1))) == 1


def test_listar_filtra_por_idioma(repo: RepoOfertasSqlAlchemy) -> None:
    repo.guardar(
        [
            _puntuada(id_externo="es", idioma="es"),
            _puntuada(id_externo="en", idioma="en"),
            _puntuada(id_externo="sin", idioma=None),
        ]
    )

    def ids(idioma: str | None) -> set[str]:
        return {p.oferta.id_externo for p in repo.listar(FiltroOfertas(idioma=idioma))}

    assert ids(None) == {"es", "en", "sin"}
    assert ids("en") == {"en"}
    assert ids(IDIOMA_NO_INDICA) == {"sin"}
    assert ids("pt") == set()


def test_obtener_inexistente(repo: RepoOfertasSqlAlchemy) -> None:
    with pytest.raises(OfertaNoEncontradaError):
        repo.obtener("falsa:no-existe")


def test_disponible(repo: RepoOfertasSqlAlchemy) -> None:
    assert repo.disponible() is True


def test_no_disponible_si_la_base_no_responde_y_sin_colgarse() -> None:
    """Regresión: sin connect_timeout, /ready tardó 130 s con la base caída (2026-11-25)."""
    motor = crear_motor("postgresql+psycopg://x:x@127.0.0.1:1/x", timeout_conexion_s=2)
    repo = RepoOfertasSqlAlchemy(sessionmaker(motor))
    inicio = time.monotonic()
    assert repo.disponible() is False
    assert time.monotonic() - inicio < 15
    motor.dispose()


@pytest.mark.skipif(
    not os.environ.get("DATABASE_URL_TEST", "").startswith("postgresql"),
    reason="statement_timeout es de PostgreSQL (corre en CI)",
)
def test_consulta_trabada_se_corta_por_statement_timeout() -> None:
    motor = crear_motor(os.environ["DATABASE_URL_TEST"], timeout_consulta_ms=200)
    inicio = time.monotonic()
    try:
        with pytest.raises(OperationalError, match="statement timeout"), motor.connect() as c:
            c.execute(text("SELECT pg_sleep(5)"))
    finally:
        motor.dispose()
    assert time.monotonic() - inicio < 3


def test_motor_pasa_los_timeouts_solo_a_postgresql(monkeypatch: pytest.MonkeyPatch) -> None:
    capturado: dict[str, object] = {}
    monkeypatch.setattr(
        "applyops.infra.db.create_engine", lambda url, **kw: capturado.update(kw["connect_args"])
    )
    crear_motor("postgresql+psycopg://x:x@h/x", timeout_conexion_s=3, timeout_consulta_ms=900)
    assert capturado == {"connect_timeout": 3, "options": "-c statement_timeout=900"}
    capturado.clear()
    crear_motor("postgresql+psycopg://x:x@h/x", timeout_consulta_ms=None)
    assert "options" not in capturado
    capturado.clear()
    # Las options de la URL se conservan (Sourcery, PR #8): connect_args las pisaba.
    crear_motor(
        "postgresql+psycopg://x:x@h/x?options=-csearch_path%3Dotro", timeout_consulta_ms=900
    )
    assert capturado["options"] == "-csearch_path=otro -c statement_timeout=900"
    capturado.clear()
    crear_motor("sqlite+pysqlite:///:memory:")
    assert capturado == {}


def test_marcar_vencidas_y_revivir(repo: RepoOfertasSqlAlchemy) -> None:
    repo.guardar([_puntuada(id_externo="a"), _puntuada(id_externo="b"),
                  _puntuada(fuente="otra", id_externo="c")])  # fmt: skip
    momento = AHORA + timedelta(days=1)
    assert repo.marcar_vencidas("falsa", ["falsa:a"], momento) == 1
    assert repo.marcar_vencidas("falsa", ["falsa:a"], momento) == 0, "idempotente"

    assert [p.oferta.clave for p in repo.listar(FiltroOfertas())] == ["falsa:a", "otra:c"]
    vencida = repo.obtener("falsa:b")
    assert vencida.vencida_en == momento
    assert len(repo.listar(FiltroOfertas(incluir_vencidas=True))) == 3

    repo.guardar([_puntuada(id_externo="b")])  # reapareció en la fuente
    assert repo.obtener("falsa:b").vencida_en is None


def test_marcar_vencidas_sin_vigentes_vence_toda_la_fuente(repo: RepoOfertasSqlAlchemy) -> None:
    repo.guardar([_puntuada(id_externo="a"), _puntuada(fuente="otra", id_externo="c")])
    assert repo.marcar_vencidas("falsa", [], AHORA) == 1
    assert repo.obtener("otra:c").vencida_en is None


# ---------------------------------------------------------------------------------------------
# 0.11.0: grupo (dedupe entre fuentes) y migración 0009
# ---------------------------------------------------------------------------------------------


def test_guardar_calcula_el_grupo_y_lo_recalcula_si_cambia_el_titulo(
    repo: RepoOfertasSqlAlchemy, motor: Engine
) -> None:
    repo.guardar([_puntuada(empresa="ACME S.A.", titulo="Backend Developer")])

    def grupo() -> str:
        with motor.connect() as c:
            return str(c.execute(text("SELECT grupo FROM ofertas")).scalar_one())

    assert grupo() == grupo_de("ACME", "Backend Developer")
    repo.guardar([_puntuada(empresa="ACME S.A.", titulo="Backend Developer Sr")])
    assert grupo() == grupo_de("ACME", "Backend Developer Sr")


def test_otras_del_grupo_trae_las_hermanas_vigentes_de_otras_fuentes(
    repo: RepoOfertasSqlAlchemy,
) -> None:
    propia = _puntuada(fuente="getonboard", id_externo="1")
    repo.guardar(
        [
            propia,
            _puntuada(fuente="remotive", id_externo="2", empresa="Acme, Inc."),
            _puntuada(fuente="lever", id_externo="3", empresa="acme"),
            _puntuada(fuente="ashby", id_externo="4", titulo="Otro cargo"),
            _puntuada(fuente="himalayas", id_externo="5"),
        ]
    )
    repo.marcar_vencidas("himalayas", [], AHORA)

    hermanas = repo.otras_del_grupo(propia)
    assert [h.oferta.clave for h in hermanas] == ["lever:3", "remotive:2"]


def test_la_migracion_0009_rellena_el_grupo_de_lo_ya_recolectado(
    repo: RepoOfertasSqlAlchemy, motor: Engine
) -> None:
    repo.guardar(
        [
            _puntuada(fuente="getonboard", id_externo="1", empresa="ACME S.A."),
            _puntuada(fuente="remotive", id_externo="2", empresa="Acme"),
            _puntuada(fuente="lever", id_externo="3", titulo="Otro cargo"),
        ]
    )
    _migrar(motor, "0008", subir=False)
    with motor.connect() as c:
        assert "grupo" not in {f["name"] for f in inspect(c).get_columns("ofertas")}

    _migrar(motor, "0009", subir=True)
    with motor.connect() as c:
        grupos = {f.clave: f.grupo for f in c.execute(text("SELECT clave, grupo FROM ofertas"))}
        indices = {i["name"] for i in inspect(c).get_indexes("ofertas")}
    assert (
        grupos["getonboard:1"]
        == grupos["remotive:2"]
        == grupo_de("ACME", "Backend Developer Python")
    )
    assert grupos["lever:3"] == grupo_de("ACME", "Otro cargo")
    assert "ix_ofertas_grupo" in indices


def test_la_migracion_0009_es_reversible_y_tolera_filas_con_texto_raro(
    repo: RepoOfertasSqlAlchemy, motor: Engine
) -> None:
    repo.guardar([_puntuada(empresa="Ñandú & Hijos", titulo="Ingeniería — 日本語")])
    _migrar(motor, "0008", subir=False)
    _migrar(motor, "0009", subir=True)
    with motor.connect() as c:
        assert c.execute(text("SELECT grupo FROM ofertas")).scalar_one() != ""


def test_vence_en_hace_ida_y_vuelta_con_zona_y_es_opcional(repo: RepoOfertasSqlAlchemy) -> None:
    vence = AHORA + timedelta(days=30)
    repo.guardar([_puntuada(id_externo="con", vence_en=vence), _puntuada(id_externo="sin")])
    con = repo.obtener("falsa:con").oferta.vence_en
    assert con == vence and con is not None and con.tzinfo is not None
    assert repo.obtener("falsa:sin").oferta.vence_en is None


def test_la_migracion_0009_agrega_y_quita_vence_en(
    repo: RepoOfertasSqlAlchemy, motor: Engine
) -> None:
    repo.guardar([_puntuada(id_externo="x", vence_en=AHORA)])
    _migrar(motor, "0008", subir=False)
    with motor.connect() as c:
        assert "vence_en" not in {f["name"] for f in inspect(c).get_columns("ofertas")}
    _migrar(motor, "0009", subir=True)
    with motor.connect() as c:
        columnas = {f["name"]: f for f in inspect(c).get_columns("ofertas")}
        assert columnas["vence_en"]["nullable"] is True
        assert c.execute(text("SELECT vence_en FROM ofertas")).scalar_one_or_none() is None


def test_listar_filtra_vistas_desde_antes_del_limite(repo: RepoOfertasSqlAlchemy) -> None:
    """Revisión Sourcery (PR #16): el resumen diario perdía las nuevas si las viejas llenaban el
    límite. `vistas_desde` se aplica en la consulta, antes del `LIMIT`."""
    vieja = replace(_puntuada(id_externo="vieja"), vista_en=AHORA - timedelta(days=3))
    nueva = replace(_puntuada(id_externo="nueva", titulo="Otro cargo"), vista_en=AHORA)
    repo.guardar([vieja, nueva])

    filtro = FiltroOfertas(limite=1, vistas_desde=AHORA - timedelta(hours=24))

    assert [p.oferta.clave for p in repo.listar(filtro)] == ["falsa:nueva"]


def test_actualizar_puntajes_solo_cambia_el_puntaje(repo: RepoOfertasSqlAlchemy) -> None:
    antes = _puntuada()
    repo.guardar([antes])
    # Vencida ANTES de re-puntuar: re-puntuar no debe revivirla (revisión Sourcery, PR #27).
    assert repo.marcar_vencidas(antes.oferta.fuente, [], AHORA) == 1
    nuevo = puntuar(antes.oferta, un_perfil(palabras_descarte=("backend",)))
    assert nuevo.descartada

    assert repo.actualizar_puntajes({antes.oferta.clave: nuevo, "falsa:no-existe": nuevo}) == 1

    despues = repo.obtener(antes.oferta.clave)
    assert despues.puntaje == nuevo, "total, componentes y descarte, ida y vuelta"
    assert (despues.oferta, despues.vista_en, despues.vencida_en) == (
        antes.oferta,
        antes.vista_en,
        AHORA,
    )


def test_actualizar_puntajes_por_tandas(
    repo: RepoOfertasSqlAlchemy, motor: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(modulo_repo, "TANDA_CLAVES", 2)
    guardadas = [_puntuada(id_externo=str(i)) for i in range(5)]
    repo.guardar(guardadas)
    cero = puntuar(guardadas[0].oferta, un_perfil(palabras_descarte=("backend",)))
    selects: list[int] = []

    def contar(_conn, _cursor, sentencia, parametros, _contexto, _many):  # type: ignore[no-untyped-def]
        if sentencia.lstrip().upper().startswith("SELECT") and "ofertas" in sentencia:
            selects.append(len(parametros) if isinstance(parametros, (list, tuple, dict)) else 0)

    event.listen(motor, "before_cursor_execute", contar)
    try:
        assert repo.actualizar_puntajes({g.oferta.clave: cero for g in guardadas}) == 5
    finally:
        event.remove(motor, "before_cursor_execute", contar)
    # 5 claves en tandas de 2 = 3 consultas, ninguna con más de 2 claves.
    assert len(selects) == 3
    assert max(selects) <= 2
    assert {repo.obtener(g.oferta.clave).puntaje.descarte for g in guardadas} == {cero.descarte}
    assert repo.actualizar_puntajes({}) == 0


def test_listar_sin_limite_trae_todas(repo: RepoOfertasSqlAlchemy) -> None:
    repo.guardar([_puntuada(id_externo=str(i)) for i in range(60)])
    assert len(repo.listar(FiltroOfertas())) == 50
    assert len(repo.listar(FiltroOfertas(limite=None))) == 60


_EN = (
    "We are looking for a backend engineer to join our team. You will work with Python and our "
    "platform, with strong skills and years of experience in the cloud for this role."
)


def test_la_migracion_0010_infiere_el_idioma_de_lo_ya_recolectado(
    repo: RepoOfertasSqlAlchemy, motor: Engine
) -> None:
    repo.guardar(
        [
            _puntuada(id_externo="sin", idioma=None, descripcion=_EN),
            _puntuada(id_externo="publicado", idioma="pt", descripcion=_EN),
            _puntuada(id_externo="dudosa", idioma=None, descripcion="Python y Docker."),
        ]
    )
    _migrar(motor, "0009", subir=False)
    with motor.connect() as c:
        assert "idioma_inferido" not in {f["name"] for f in inspect(c).get_columns("ofertas")}

    _migrar(motor, "0010", subir=True)
    leidas = {k: repo.obtener(f"falsa:{k}").oferta for k in ("sin", "publicado", "dudosa")}
    assert (leidas["sin"].idioma, leidas["sin"].idioma_inferido) == ("en", True)
    assert (leidas["publicado"].idioma, leidas["publicado"].idioma_inferido) == ("pt", False)
    assert (leidas["dudosa"].idioma, leidas["dudosa"].idioma_inferido) == (None, False)


def test_la_migracion_0010_al_bajar_borra_solo_lo_inferido(
    repo: RepoOfertasSqlAlchemy, motor: Engine
) -> None:
    repo.guardar(
        [
            _puntuada(id_externo="inferido", idioma="en", idioma_inferido=True),
            _puntuada(id_externo="publicado", idioma="en"),
        ]
    )
    _migrar(motor, "0009", subir=False)
    with motor.connect() as c:
        idiomas = dict(c.execute(text("SELECT clave, idioma FROM ofertas")).all())
    assert idiomas == {"falsa:inferido": None, "falsa:publicado": "en"}
    _migrar(motor, "0010", subir=True)
