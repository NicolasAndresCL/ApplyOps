"""API HTTP con el contenedor armado con fakes: contrato de respuestas y errores.

Desde la 0.15.0, que al arrancar re-puntúa las ofertas guardadas con el perfil actual.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-05
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from applyops import __version__
from applyops.application.recolectar import RecolectarOfertas
from applyops.domain.errores import ApplyOpsError, RecoleccionEnCursoError
from applyops.domain.scoring import puntuar
from applyops.main import crear_app
from tests.fakes import (
    AHORA,
    FuenteCaida,
    FuenteFalsa,
    RepoEnMemoria,
    contenedor_de_prueba,
    un_perfil,
    una_oferta,
    una_puntuada,
)


def _app(repo: RepoEnMemoria, fuentes: list[FuenteFalsa] | None = None) -> FastAPI:
    recolectar = RecolectarOfertas(fuentes or [], repo, un_perfil(), reloj=lambda: AHORA)
    return crear_app(contenedor_de_prueba(repo, recolectar=recolectar))


@pytest.fixture
def repo() -> RepoEnMemoria:
    return RepoEnMemoria()


@pytest.fixture
def cliente(repo: RepoEnMemoria) -> Iterator[TestClient]:
    fuente = FuenteFalsa(
        "falsa",
        {
            "python": [
                una_oferta(),
                una_oferta(id_externo="2", titulo="Ventas Python"),  # descartada
                una_oferta(
                    id_externo="3",
                    titulo="Diseñador de producto",  # otro título: si no, se agruparía con la 1
                    descripcion="Figma",
                    sueldo_max_usd=None,
                    sueldo_min_usd=None,
                ),
            ]
        },
    )
    with TestClient(_app(repo, [fuente]), raise_server_exceptions=False) as c:
        yield c


def test_health(cliente: TestClient) -> None:
    assert cliente.get("/health").json() == {"estado": "ok", "version": __version__}


def test_ready_ok_y_degradado() -> None:
    with TestClient(_app(RepoEnMemoria(disponible=True))) as c:
        assert c.get("/ready").status_code == 200
    with TestClient(_app(RepoEnMemoria(disponible=False))) as c:
        respuesta = c.get("/ready")
    assert respuesta.status_code == 503
    assert respuesta.json() == {"estado": "degradado", "base_de_datos": False}


def test_recolectar_y_listar_priorizado(cliente: TestClient) -> None:
    resumen = cliente.post("/recolecciones").json()
    assert resumen["total_nuevas"] == 3
    assert resumen["resultados"] == [
        {"fuente": "falsa", "encontradas": 3, "nuevas": 3, "error": None, "vencidas": 0}
    ]

    bandeja = cliente.get("/ofertas").json()
    assert [o["clave"] for o in bandeja] == ["falsa:1", "falsa:3"]
    assert bandeja[0]["puntaje"] > bandeja[1]["puntaje"]

    con_descartadas = cliente.get("/ofertas", params={"incluir_descartadas": True}).json()
    assert len(con_descartadas) == 3


def test_filtros_validados(cliente: TestClient) -> None:
    cliente.post("/recolecciones")
    assert len(cliente.get("/ofertas", params={"min_puntaje": 90}).json()) == 1
    assert len(cliente.get("/ofertas", params={"limite": 1}).json()) == 1
    assert cliente.get("/ofertas", params={"min_puntaje": 101}).status_code == 422


def test_filtro_por_idioma(cliente: TestClient) -> None:
    cliente.post("/recolecciones")
    assert len(cliente.get("/ofertas", params={"idioma": "es"}).json()) == 2
    assert cliente.get("/ofertas", params={"idioma": "en"}).json() == []
    assert cliente.get("/ofertas", params={"idioma": "no_indica"}).json() == []
    sin_idioma = {k: v for k, v in OFERTA_LINKEDIN.items() if k != "idioma"}
    clave = cliente.post("/ofertas", json=sin_idioma).json()["clave"]
    no_indica = cliente.get("/ofertas", params={"idioma": "no_indica"}).json()
    assert [o["clave"] for o in no_indica] == [clave]
    rechazo = cliente.get("/ofertas", params={"idioma": "klingon"})
    assert rechazo.status_code == 422
    assert rechazo.json()["error"]["codigo"] == "entrada_invalida"


def test_detalle_trae_desglose(cliente: TestClient) -> None:
    cliente.post("/recolecciones")
    detalle = cliente.get("/ofertas/falsa:1").json()
    assert detalle["puntaje"] == 95
    assert [c["nombre"] for c in detalle["componentes"]] == [
        "stack",
        "modalidad",
        "sueldo",
        "seniority",
        "idioma",
    ]
    assert detalle["descripcion"].startswith("Buscamos")


def test_oferta_inexistente_responde_404_con_contrato_de_error(cliente: TestClient) -> None:
    respuesta = cliente.get("/ofertas/falsa:nope")
    assert respuesta.status_code == 404
    assert respuesta.json() == {
        "error": {"codigo": "oferta_no_encontrada", "mensaje": "No existe la oferta 'falsa:nope'"}
    }


def test_recoleccion_en_curso_responde_409(repo: RepoEnMemoria) -> None:
    class RecolectarOcupado(RecolectarOfertas):
        def ejecutar(self) -> object:  # type: ignore[override]
            raise RecoleccionEnCursoError

    ocupado = RecolectarOcupado([], repo, un_perfil(), reloj=lambda: AHORA)
    app = crear_app(contenedor_de_prueba(repo, recolectar=ocupado))
    with TestClient(app) as c:
        respuesta = c.post("/recolecciones")
    assert respuesta.status_code == 409
    assert respuesta.json()["error"]["codigo"] == "recoleccion_en_curso"


def test_error_de_dominio_sin_mapeo_y_error_inesperado_son_500(repo: RepoEnMemoria) -> None:
    class RepoRoto(RepoEnMemoria):
        def __init__(self, error: Exception) -> None:
            super().__init__()
            self._error = error

        def listar(self, filtro: object) -> list[object]:  # type: ignore[override]
            raise self._error

    for error in (ApplyOpsError("x"), RuntimeError("detalle interno")):
        roto = RepoRoto(error)
        app = crear_app(contenedor_de_prueba(roto))
        with TestClient(app, raise_server_exceptions=False) as c:
            respuesta = c.get("/ofertas")
        assert respuesta.status_code == 500
        assert respuesta.json()["error"]["codigo"] == "error_interno"
        assert "detalle interno" not in respuesta.text, "el stack no sale al cliente"


def test_500_inesperado_conserva_el_correlation_id() -> None:
    """Regresión (pendiente de la 0.3.1): el 500 salía sin cabecera y su log sin el id."""
    from applyops.infra.logs import correlation_id

    vistos: list[str] = []

    class RepoRoto(RepoEnMemoria):
        def listar(self, filtro: object) -> list[object]:  # type: ignore[override]
            raise RuntimeError("bug")

    class Captura(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            vistos.append(correlation_id.get())

    captura = Captura(level=logging.ERROR)
    logging.getLogger("applyops").addHandler(captura)
    try:
        app = crear_app(contenedor_de_prueba(RepoRoto()))
        with TestClient(app, raise_server_exceptions=False) as c:
            respuesta = c.get("/ofertas", headers={"X-Correlation-ID": "traza-500"})
    finally:
        logging.getLogger("applyops").removeHandler(captura)
    assert respuesta.status_code == 500
    assert respuesta.json()["error"]["codigo"] == "error_interno"
    assert respuesta.headers["X-Correlation-ID"] == "traza-500"
    assert vistos == ["traza-500"], "el log del error lleva el id de la request"


def test_correlation_id_se_respeta_o_se_genera(cliente: TestClient) -> None:
    propio = cliente.get("/health", headers={"X-Correlation-ID": "n8n-123"})
    assert propio.headers["X-Correlation-ID"] == "n8n-123"

    invalido = cliente.get("/health", headers={"X-Correlation-ID": "id con espacios"})
    assert invalido.headers["X-Correlation-ID"] != "id con espacios"
    assert len(cliente.get("/health").headers["X-Correlation-ID"]) == 12


OFERTA_LINKEDIN = {
    "url": "https://www.linkedin.com/jobs/view/123/?trk=abc",
    "titulo": "Backend Engineer Python",
    "empresa": "Acme Remote",
    "descripcion": "Buscamos Python, FastAPI y PostgreSQL para equipo remoto en LATAM.",
    "modalidad": "remoto",
    "sueldo_min_usd": 2500,
    "sueldo_max_usd": 3500,
    "seniority": "semi_senior",
    "idioma": "en",
}


def test_registrar_oferta_manual_la_puntua_y_es_idempotente(cliente: TestClient) -> None:
    creada = cliente.post("/ofertas", json=OFERTA_LINKEDIN)
    assert creada.status_code == 201
    detalle = creada.json()
    assert detalle["fuente"] == "manual"
    assert detalle["clave"].startswith("manual:")
    assert detalle["puntaje"] > 80
    assert detalle["componentes"][0]["nombre"] == "stack"

    # Misma oferta con otro parámetro de rastreo: actualiza, no duplica.
    otra_copia = {
        **OFERTA_LINKEDIN,
        "url": "https://www.linkedin.com/jobs/view/123?refId=xyz",
        "titulo": "Backend Engineer Python (Sr)",
    }
    repetida = cliente.post("/ofertas", json=otra_copia).json()
    assert repetida["clave"] == detalle["clave"]
    assert repetida["titulo"] == "Backend Engineer Python (Sr)"
    assert len(cliente.get("/ofertas").json()) == 1


def test_registrar_oferta_manual_valida_con_el_contrato_de_error(cliente: TestClient) -> None:
    sin_url = cliente.post("/ofertas", json={**OFERTA_LINKEDIN, "url": "no-es-url"})
    assert sin_url.status_code == 422
    assert sin_url.json()["error"]["codigo"] == "entrada_invalida"
    assert "url" in sin_url.json()["error"]["mensaje"]

    invertido = cliente.post(
        "/ofertas", json={**OFERTA_LINKEDIN, "sueldo_min_usd": 5000, "sueldo_max_usd": 1000}
    )
    assert invertido.status_code == 422
    assert invertido.json()["error"]["codigo"] == "oferta_invalida"


def test_ruta_y_metodo_inexistentes_usan_el_contrato(cliente: TestClient) -> None:
    """Regresión (Sourcery, 2026-11-25): salían con `{"detail": ...}` de FastAPI."""
    ruta = cliente.get("/no-existe")
    assert ruta.status_code == 404
    assert ruta.json()["error"]["codigo"] == "ruta_no_encontrada"
    metodo = cliente.delete("/ofertas")
    assert metodo.status_code == 405
    assert metodo.json()["error"]["codigo"] == "metodo_no_permitido"


def test_error_de_dominio_sin_mapeo_no_filtra_su_mensaje(repo: RepoEnMemoria) -> None:
    """Regresión (Sourcery, 2026-11-25): el 500 devolvía str(error) al cliente."""

    class RepoQueFalla(RepoEnMemoria):
        def listar(self, filtro: object) -> list[object]:  # type: ignore[override]
            raise ApplyOpsError("ruta interna /srv/secreto y motivo crudo")

    roto = RepoQueFalla()
    with TestClient(crear_app(contenedor_de_prueba(roto)), raise_server_exceptions=False) as c:
        respuesta = c.get("/ofertas")
    assert respuesta.status_code == 500
    assert "secreto" not in respuesta.text
    assert respuesta.json()["error"]["mensaje"] == "Error interno; revisa los logs del servicio"


def test_http_exception_5xx_no_filtra_detalle_y_405_conserva_allow(repo: RepoEnMemoria) -> None:
    """Regresión (Sourcery, PR #5)."""
    from fastapi import HTTPException

    app = crear_app(contenedor_de_prueba(repo))

    @app.get("/roto")
    def roto() -> None:
        raise HTTPException(status_code=503, detail="host interno db-1:5432 caído")

    with TestClient(app) as c:
        respuesta = c.get("/roto")
        metodo = c.delete("/ofertas")
    assert respuesta.status_code == 503
    assert "db-1" not in respuesta.text
    assert respuesta.json()["error"]["codigo"] == "error_interno"
    assert "GET" in metodo.headers["allow"]


# ---------------------------------------------------------------------------------------------
# 0.11.0: dedupe (`tambien_en`) y GET /fuentes
# ---------------------------------------------------------------------------------------------


def _cliente_con_duplicada(repo: RepoEnMemoria) -> TestClient:
    getonboard = FuenteFalsa("getonboard", {"python": [una_oferta(fuente="getonboard")]})
    remotive = FuenteFalsa(
        "remotive",
        {"python": [una_oferta(fuente="remotive", url="https://remotive.com/remote-jobs/x/1")]},
    )
    return TestClient(_app(repo, [getonboard, remotive]), raise_server_exceptions=False)


def test_la_bandeja_agrupa_la_misma_vacante_y_lista_tambien_en(repo: RepoEnMemoria) -> None:
    with _cliente_con_duplicada(repo) as c:
        c.post("/recolecciones")
        bandeja = c.get("/ofertas").json()

    assert len(bandeja) == 1
    assert len(bandeja[0]["tambien_en"]) == 1
    otra = bandeja[0]["tambien_en"][0]
    assert set(otra) == {"fuente", "clave", "url"}
    assert otra["fuente"] != bandeja[0]["fuente"]


def test_el_detalle_trae_las_otras_publicaciones(repo: RepoEnMemoria) -> None:
    with _cliente_con_duplicada(repo) as c:
        c.post("/recolecciones")
        detalle = c.get("/ofertas/remotive:1").json()

    assert detalle["clave"] == "remotive:1"
    assert [p["clave"] for p in detalle["tambien_en"]] == ["getonboard:1"]


def test_una_oferta_sin_duplicados_trae_tambien_en_vacio(cliente: TestClient) -> None:
    cliente.post("/recolecciones")
    assert cliente.get("/ofertas/falsa:1").json()["tambien_en"] == []


def test_fuentes_lista_estado_circuito_y_ultima_recoleccion(repo: RepoEnMemoria) -> None:
    sana = FuenteFalsa("sana", {"python": [una_oferta(fuente="sana")]})
    caida = FuenteCaida()
    recolectar = RecolectarOfertas(
        [sana, caida], repo, un_perfil(), reloj=lambda: AHORA, deshabilitadas=("remotive",)
    )
    with TestClient(crear_app(contenedor_de_prueba(repo, recolectar=recolectar))) as c:
        antes = c.get("/fuentes").json()
        assert antes[0]["ultima_recoleccion"] is None
        for _ in range(4):  # el 4.º ciclo ya encuentra el circuito abierto
            c.post("/recolecciones")
        fuentes = {f["nombre"]: f for f in c.get("/fuentes").json()}

    assert set(fuentes) == {"sana", "caida", "remotive"}
    assert fuentes["sana"]["habilitada"] is True
    assert fuentes["sana"]["circuito"] == {"estado": "cerrado", "hasta": None, "fallos_seguidos": 0}
    assert fuentes["sana"]["ultima_recoleccion"]["error"] is None
    assert fuentes["caida"]["circuito"]["estado"] == "abierto"
    assert fuentes["caida"]["circuito"]["fallos_seguidos"] == 3
    assert fuentes["caida"]["circuito"]["hasta"] is not None
    assert fuentes["caida"]["ultima_recoleccion"]["error"].startswith("circuito abierto")
    assert fuentes["remotive"] == {
        "nombre": "remotive",
        "habilitada": False,
        "ultima_recoleccion": None,
        "circuito": {"estado": "cerrado", "hasta": None, "fallos_seguidos": 0},
    }


def test_al_arrancar_re_puntua_las_ofertas_con_el_perfil_actual() -> None:
    # El perfil se lee al arrancar: lo guardado con el anterior se re-ordena sin recolectar.
    repo = RepoEnMemoria()
    vieja = una_puntuada()  # 80 puntos «del perfil anterior»
    repo.guardar([vieja])
    perfil = un_perfil()
    with TestClient(_app(repo)) as c:
        assert c.get("/health").status_code == 200
        assert _hasta(lambda: repo.filas[vieja.oferta.clave].puntaje.total != 80)
    assert repo.filas[vieja.oferta.clave].puntaje == puntuar(vieja.oferta, perfil)


def _hasta(condicion: Callable[[], bool], segundos: float = 5) -> bool:
    fin = time.monotonic() + segundos
    while time.monotonic() < fin:
        if condicion():
            return True
        time.sleep(0.02)
    return condicion()


def test_las_ofertas_dicen_si_el_idioma_es_inferido() -> None:
    repo = RepoEnMemoria()
    repo.guardar([una_puntuada(idioma="en", idioma_inferido=True)])
    c = TestClient(_app(repo))  # sin `with`: sin arranque, sin re-puntuar
    resumen = c.get("/ofertas").json()[0]
    assert (resumen["idioma"], resumen["idioma_inferido"]) == ("en", True)
    assert c.get(f"/ofertas/{resumen['clave']}").json()["idioma_inferido"] is True
