"""Métricas Prometheus y access log estructurado (0.12.0).

Refactor: Nicolás Cano Leal / Fecha: 2026-12-04
"""

from __future__ import annotations

import logging

import pytest
from fastapi.testclient import TestClient

from applyops import __version__
from applyops.application.recolectar import RecolectarOfertas
from applyops.main import crear_app
from tests.fakes import (
    AHORA,
    FuenteCaida,
    FuenteFalsa,
    FuenteOportunidadesFalsa,
    RepoEnMemoria,
    contenedor_de_prueba,
    un_perfil,
    una_oferta,
    una_puntuada,
)


def _metricas(cliente: TestClient) -> str:
    respuesta = cliente.get("/metrics")
    assert respuesta.status_code == 200
    assert respuesta.headers["content-type"].startswith("text/plain")
    return respuesta.text


def test_cuenta_peticiones_por_plantilla_de_ruta_no_por_id() -> None:
    repo = RepoEnMemoria()
    repo.guardar([una_puntuada()])
    with TestClient(crear_app(contenedor_de_prueba(repo))) as cliente:
        cliente.get("/ofertas/falsa:1")
        cliente.get("/ofertas/falsa:no-existe")
        cliente.get("/no-hay-tal-ruta")
        texto = _metricas(cliente)

    assert (
        'applyops_http_peticiones_total{estado="200",metodo="GET",ruta="/ofertas/{clave}"} 1.0'
        in texto
    )
    assert (
        'applyops_http_peticiones_total{estado="404",metodo="GET",ruta="/ofertas/{clave}"} 1.0'
        in texto
    )
    assert 'ruta="sin_ruta"' in texto
    assert "falsa:no-existe" not in texto
    assert "applyops_http_duracion_segundos_bucket" in texto
    assert f'applyops_info{{version="{__version__}"}} 1.0' in texto


def test_expone_el_estado_de_las_fuentes_tras_una_recoleccion() -> None:
    repo = RepoEnMemoria()
    fuentes = [FuenteFalsa("falsa", {"python": [una_oferta()]}), FuenteCaida("caida")]
    recolectar = RecolectarOfertas(fuentes, repo, un_perfil(), reloj=lambda: AHORA)
    contenedor = contenedor_de_prueba(
        repo,
        recolectar=recolectar,
        fuentes_oportunidades=[FuenteOportunidadesFalsa("gob", configurada=False)],
    )
    with TestClient(crear_app(contenedor)) as cliente:
        cliente.post("/recolecciones")
        texto = _metricas(cliente)

    # Prometheus escribe los floats grandes en notación científica (1.795608e+09).
    linea = next(
        x
        for x in texto.splitlines()
        if x.startswith('applyops_fuente_ultimo_ciclo_timestamp_seconds{fuente="falsa"')
    )
    assert float(linea.rsplit(" ", 1)[1]) == AHORA.timestamp()
    assert 'applyops_fuente_ultimo_ciclo_con_error{fuente="caida",tipo="ofertas"} 1.0' in texto
    assert 'applyops_fuente_ultimo_ciclo_con_error{fuente="falsa",tipo="ofertas"} 0.0' in texto
    assert 'applyops_fuente_circuito_abierto{fuente="falsa",tipo="ofertas"} 0.0' in texto
    assert 'applyops_fuente_habilitada{fuente="gob",tipo="oportunidades"} 0.0' in texto
    # Una fuente sin breaker no emite la serie del circuito.
    assert 'circuito_abierto{fuente="gob"' not in texto


def test_access_log_json_con_ruta_estado_duracion_y_correlation_id(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG, logger="applyops.acceso")
    with TestClient(crear_app(contenedor_de_prueba(RepoEnMemoria()))) as cliente:
        cliente.get("/ofertas/falsa:9", headers={"X-Correlation-ID": "abc-123"})
        cliente.get("/health")

    registros = [r for r in caplog.records if r.name == "applyops.acceso"]
    oferta = next(r for r in registros if r.__dict__["ruta"] == "/ofertas/{clave}")
    assert oferta.levelno == logging.INFO
    assert oferta.__dict__["estado"] == 404
    assert oferta.__dict__["duracion_ms"] >= 0
    salud = next(r for r in registros if r.__dict__["ruta"] == "/health")
    assert salud.levelno == logging.DEBUG  # las sondas no tapan el resto


def test_el_access_log_lleva_el_correlation_id() -> None:
    """Se formatea con `FormatoJson`: el id del request queda en la línea."""
    from applyops.infra.logs import FormatoJson

    capturados: list[str] = []

    class Capturar(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            capturados.append(FormatoJson().format(record))

    logger = logging.getLogger("applyops.acceso")
    handler = Capturar()
    logger.addHandler(handler)
    nivel = logger.level
    logger.setLevel(logging.INFO)
    try:
        with TestClient(crear_app(contenedor_de_prueba(RepoEnMemoria()))) as cliente:
            cliente.get("/ofertas", headers={"X-Correlation-ID": "abc-123"})
    finally:
        logger.removeHandler(handler)
        logger.setLevel(nivel)

    assert any('"correlation_id": "abc-123"' in c and '"ruta": "/ofertas"' in c for c in capturados)


def test_los_logs_de_uvicorn_pasan_al_handler_json_y_su_access_log_se_apaga() -> None:
    from applyops.infra.logs import LOGGERS_UVICORN, configurar_logs

    raiz = logging.getLogger()
    previos, nivel = raiz.handlers[:], raiz.level
    logging.getLogger("uvicorn").addHandler(logging.NullHandler())
    try:
        configurar_logs("INFO")
        for nombre in LOGGERS_UVICORN:
            assert logging.getLogger(nombre).handlers == []
            assert logging.getLogger(nombre).propagate
        assert logging.getLogger("uvicorn.access").level == logging.WARNING
    finally:
        raiz.handlers[:] = previos
        raiz.setLevel(nivel)
        logging.getLogger("uvicorn.access").setLevel(logging.NOTSET)


def test_el_color_message_de_uvicorn_no_entra_al_json() -> None:
    from applyops.infra.logs import FormatoJson

    registro = logging.LogRecord("uvicorn.error", logging.INFO, "", 0, "Started", None, None)
    registro.color_message = "\x1b[36mStarted\x1b[0m"

    assert "color_message" not in FormatoJson().format(registro)


def test_un_ciclo_parcial_de_oportunidades_cuenta_como_error() -> None:
    """Revisión Sourcery (PR #16): `parcial` salía como sano en `/metrics`."""
    contenedor = contenedor_de_prueba(
        RepoEnMemoria(),
        fuentes_oportunidades=[
            FuenteOportunidadesFalsa("gob", completa=False, motivo="cortó por tope")
        ],
    )
    with TestClient(crear_app(contenedor)) as cliente:
        cliente.post("/recolecciones/oportunidades")
        texto = _metricas(cliente)

    assert 'applyops_fuente_ultimo_ciclo_con_error{fuente="gob",tipo="oportunidades"} 1.0' in texto
