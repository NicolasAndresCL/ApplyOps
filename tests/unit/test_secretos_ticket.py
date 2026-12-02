"""El ticket de Mercado Público es un secreto: nunca en logs, errores, repr ni resúmenes.

Cubre `redactar_url()` (pura), el log de reintentos de `ClienteHttpResiliente` (que antes no
incluía la URL y ahora sí, redactada), los loggers de httpx/httpcore (que escriben la URL completa
y se silencian al importar el módulo) y un ciclo completo de recolección —exitoso, con la fuente
caída, con 10500 y con el servidor repitiendo el ticket en su mensaje— revisando con `caplog` que
el valor no aparece en ninguna parte.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-02
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from applyops.adapters.outbound.http_resiliente import (
    ClienteHttpResiliente,
    redactar_url,
)
from applyops.adapters.outbound.mercadopublico import FuenteMercadoPublico
from applyops.application.servicios.oportunidades_externas import RecolectarOportunidades
from applyops.infra.settings import Settings
from tests.fakes import AHORA, RepoOportunidadesEnMemoria, un_criterios

TICKET = "TICKET-ULTRA-SECRETO-98765"
FIXTURES = Path(__file__).parents[1] / "fixtures"


@pytest.mark.parametrize(
    ("entrada", "esperada"),
    [
        (
            "https://api.x.cl/l.json?estado=activas&ticket=ABC123",
            "https://api.x.cl/l.json?estado=activas&ticket=***",
        ),
        (
            "https://api.x.cl/l.json?ticket=ABC123&estado=activas",
            "https://api.x.cl/l.json?ticket=***&estado=activas",
        ),
        ("https://api.x.cl/l.json?TICKET=ABC123", "https://api.x.cl/l.json?TICKET=***"),
        (
            "https://api.x.cl/l.json?a=1&api_key=ZZZ#frag",
            "https://api.x.cl/l.json?a=1&api_key=***#frag",
        ),
        ("https://api.x.cl/l.json?token=T&key=K", "https://api.x.cl/l.json?token=***&key=***"),
        ("https://api.x.cl/l.json?estado=activas", "https://api.x.cl/l.json?estado=activas"),
        ("https://api.x.cl/ticket/ABC", "https://api.x.cl/ticket/ABC"),
        ("", ""),
    ],
)
def test_redactar_url(entrada: str, esperada: str) -> None:
    assert redactar_url(entrada) == esperada


def test_el_log_de_reintentos_lleva_la_url_sin_el_ticket(caplog: pytest.LogCaptureFixture) -> None:
    respuestas = [httpx.Response(503), httpx.Response(200, json={"ok": True})]
    http = ClienteHttpResiliente(
        httpx.Client(transport=httpx.MockTransport(lambda _: respuestas.pop(0))),
        "mercadopublico",
        dormir=lambda _: None,
    )
    with caplog.at_level(logging.DEBUG):
        http.get_json("https://api.x.cl/l.json", params={"estado": "activas", "ticket": TICKET})
    registro = next(
        r for r in caplog.records if r.getMessage() == "Fallo transitorio, se reintenta"
    )
    assert registro.url == "https://api.x.cl/l.json?estado=activas&ticket=***"  # type: ignore[attr-defined]
    assert TICKET not in caplog.text


def test_los_loggers_de_httpx_no_escriben_la_url_con_el_ticket(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """httpx loguea «HTTP Request: GET <url completa>» en INFO: aquí debe quedar mudo."""
    with caplog.at_level(logging.DEBUG):
        cliente = httpx.Client(
            transport=httpx.MockTransport(lambda _: httpx.Response(200, json={}))
        )
        cliente.get("https://api.x.cl/l.json", params={"ticket": TICKET})
    assert TICKET not in caplog.text
    assert logging.getLogger("httpx").level == logging.WARNING
    assert logging.getLogger("httpcore").level == logging.WARNING


def _recolector(manejar: Any) -> tuple[RecolectarOportunidades, FuenteMercadoPublico]:
    http = ClienteHttpResiliente(
        httpx.Client(transport=httpx.MockTransport(manejar)),
        "mercadopublico",
        dormir=lambda _: None,
    )
    fuente = FuenteMercadoPublico(
        http, un_criterios(), SecretStr(TICKET), pausa_ms=0, dormir=lambda _: None, azar=lambda: 0.0
    )
    recolector = RecolectarOportunidades(
        [fuente], RepoOportunidadesEnMemoria(), un_criterios(), reloj=lambda: AHORA
    )
    return recolector, fuente


def _servidor(error_en_listado: dict[str, Any] | None = None) -> Any:
    activas = json.loads((FIXTURES / "mercadopublico_activas_sintetico.json").read_text("utf-8"))
    detalle = json.loads((FIXTURES / "mercadopublico_detalle_sintetico.json").read_text("utf-8"))

    def manejar(request: httpx.Request) -> httpx.Response:
        if "estado" in request.url.params:
            return httpx.Response(200, json=error_en_listado or activas)
        detalle["Listado"][0]["CodigoExterno"] = request.url.params["codigo"]
        return httpx.Response(200, json=detalle)

    return manejar


def _verificar_sin_ticket(resumen: Any, caplog: pytest.LogCaptureFixture) -> None:
    assert TICKET not in caplog.text
    assert TICKET not in repr(resumen)
    assert TICKET not in json.dumps(
        [vars_de(r) for r in resumen.resultados], default=str, ensure_ascii=False
    )


def vars_de(resultado: Any) -> dict[str, Any]:
    return {c: getattr(resultado, c) for c in resultado.__dataclass_fields__}


def test_ciclo_exitoso_no_deja_el_ticket_en_ningun_log_ni_resumen(
    caplog: pytest.LogCaptureFixture,
) -> None:
    recolector, fuente = _recolector(_servidor())
    with caplog.at_level(logging.DEBUG):
        resumen = recolector.ejecutar()
    assert resumen.resultados[0].estado == "ok"
    assert resumen.total_nuevas > 0
    _verificar_sin_ticket(resumen, caplog)
    assert TICKET not in repr(fuente) + str(fuente.__dict__.get("_http"))


def test_ciclo_con_la_fuente_caida_tampoco_filtra_el_ticket(
    caplog: pytest.LogCaptureFixture,
) -> None:
    recolector, _ = _recolector(lambda _: httpx.Response(503))
    with caplog.at_level(logging.DEBUG):
        resumen = recolector.ejecutar()
    assert resumen.resultados[0].estado == "error"
    assert "503" in resumen.resultados[0].detalle
    _verificar_sin_ticket(resumen, caplog)


def test_ciclo_con_el_servidor_repitiendo_el_ticket_en_su_mensaje(
    caplog: pytest.LogCaptureFixture,
) -> None:
    error = {"Codigo": 203, "Mensaje": f"El ticket {TICKET} no es válido"}
    recolector, _ = _recolector(_servidor(error_en_listado=error))
    with caplog.at_level(logging.DEBUG):
        resumen = recolector.ejecutar()
    assert resumen.resultados[0].estado == "error"
    assert "203" in resumen.resultados[0].detalle
    _verificar_sin_ticket(resumen, caplog)


def test_ciclo_con_10500_reintentado_no_filtra_el_ticket(
    caplog: pytest.LogCaptureFixture,
) -> None:
    error = {
        "Codigo": 10500,
        "Mensaje": "Lo sentimos. Hemos detectado que existen peticiones simultáneas.",
    }
    recolector, _ = _recolector(_servidor(error_en_listado=error))
    with caplog.at_level(logging.DEBUG):
        resumen = recolector.ejecutar()
    assert resumen.resultados[0].estado == "error"
    assert "10500" in resumen.resultados[0].detalle
    assert any("Peticiones simultáneas" in r.getMessage() for r in caplog.records)
    _verificar_sin_ticket(resumen, caplog)


def test_el_ticket_de_settings_no_sale_en_repr_ni_str(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "sqlite+pysqlite:///:memory:")
    monkeypatch.setenv("MERCADOPUBLICO_TICKET", TICKET)
    settings = Settings(_env_file=None)  # type: ignore[call-arg]
    assert settings.hay_ticket_mercadopublico is True
    assert TICKET not in repr(settings)
    assert TICKET not in str(settings)
    assert TICKET not in settings.model_dump_json()
    assert settings.mercadopublico_ticket is not None
    assert settings.mercadopublico_ticket.get_secret_value() == TICKET


@pytest.mark.parametrize("valor", ["", "   "])
def test_un_ticket_vacio_en_el_entorno_cuenta_como_ausente(
    monkeypatch: pytest.MonkeyPatch, valor: str
) -> None:
    """Compose pasa la variable vacía cuando no está en `.env`: debe ser «no configurada»."""
    monkeypatch.setenv("DATABASE_URL", "sqlite+pysqlite:///:memory:")
    monkeypatch.setenv("MERCADOPUBLICO_TICKET", valor)
    assert Settings(_env_file=None).hay_ticket_mercadopublico is False  # type: ignore[call-arg]


def test_sin_la_variable_no_hay_ticket(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "sqlite+pysqlite:///:memory:")
    monkeypatch.delenv("MERCADOPUBLICO_TICKET", raising=False)
    settings = Settings(_env_file=None)  # type: ignore[call-arg]
    assert settings.mercadopublico_ticket is None
    assert settings.hay_ticket_mercadopublico is False
    assert settings.mercadopublico_max_detalles == 60
    assert settings.mercadopublico_pausa_ms == 300
    assert settings.recoleccion_oportunidades_intervalo_horas == 0
