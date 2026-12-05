"""Exposición de la API (0.12.0): token, límite de frecuencia, settings y drenaje al apagar.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-04
"""

from __future__ import annotations

import asyncio
import threading
import time
from collections.abc import Iterator

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError

from applyops.adapters.inbound.api.proteccion import token_valido
from applyops.adapters.inbound.ui.cliente import ClienteApi
from applyops.infra.limite_frecuencia import VentanaDeslizante
from applyops.infra.programador import recolectar_periodicamente
from applyops.infra.settings import Settings
from applyops.main import OpcionesApi, crear_app
from tests.fakes import RepoEnMemoria, contenedor_de_prueba

TOKEN = "t" * 40
CABECERA_OK = {"Authorization": f"Bearer {TOKEN}"}


class RelojSegundos:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t


class TestVentanaDeslizante:
    def test_permite_el_maximo_y_luego_dice_cuanto_esperar(self) -> None:
        reloj = RelojSegundos()
        ventana = VentanaDeslizante(maximo=2, ventana_s=60, reloj=reloj)

        assert ventana.intentar().permitida
        reloj.t = 10
        assert ventana.intentar().permitida
        reloj.t = 20
        negada = ventana.intentar()

        assert not negada.permitida
        assert negada.reintentar_en_s == 40  # el primer uso (t=0) sale de la ventana en t=60

    def test_la_ventana_se_desliza(self) -> None:
        reloj = RelojSegundos()
        ventana = VentanaDeslizante(maximo=1, ventana_s=60, reloj=reloj)
        ventana.intentar()
        reloj.t = 60

        assert ventana.intentar().permitida

    def test_maximo_cero_es_sin_limite(self) -> None:
        ventana = VentanaDeslizante(maximo=0, ventana_s=60, reloj=RelojSegundos())

        assert all(ventana.intentar().permitida for _ in range(100))

    def test_rechaza_una_ventana_invalida(self) -> None:
        with pytest.raises(ValueError, match="ventana_s"):
            VentanaDeslizante(maximo=1, ventana_s=0, reloj=RelojSegundos())


class TestToken:
    @pytest.fixture
    def cliente(self) -> Iterator[TestClient]:
        app = crear_app(contenedor_de_prueba(RepoEnMemoria()), OpcionesApi(token=SecretStr(TOKEN)))
        with TestClient(app) as c:
            yield c

    def test_sin_token_responde_401_con_el_contrato_y_www_authenticate(
        self, cliente: TestClient
    ) -> None:
        respuesta = cliente.get("/ofertas")

        assert respuesta.status_code == 401
        assert respuesta.json()["error"]["codigo"] == "no_autenticado"
        assert respuesta.headers["WWW-Authenticate"] == "Bearer"
        assert "X-Correlation-ID" in respuesta.headers

    def test_token_equivocado_responde_401(self, cliente: TestClient) -> None:
        respuesta = cliente.get("/ofertas", headers={"Authorization": f"Bearer {'x' * 40}"})

        assert respuesta.status_code == 401

    def test_con_token_pasa(self, cliente: TestClient) -> None:
        assert cliente.get("/ofertas", headers=CABECERA_OK).status_code == 200

    @pytest.mark.parametrize("ruta", ["/health", "/ready"])
    def test_las_sondas_son_publicas(self, cliente: TestClient, ruta: str) -> None:
        assert cliente.get(ruta).status_code == 200

    def test_metrics_exige_token(self, cliente: TestClient) -> None:
        assert cliente.get("/metrics").status_code == 401
        assert cliente.get("/metrics", headers=CABECERA_OK).status_code == 200

    @pytest.mark.parametrize(
        ("cabecera", "esperado"),
        [
            (f"Bearer {TOKEN}", True),
            (f"bearer {TOKEN}", True),  # el esquema no distingue mayúsculas (RFC 7235)
            (f"Basic {TOKEN}", False),
            (TOKEN, False),
            ("", False),
        ],
    )
    def test_token_valido(self, cabecera: str, esperado: bool) -> None:
        assert token_valido(cabecera, SecretStr(TOKEN)) is esperado

    def test_sin_token_configurado_no_pide_nada(self) -> None:
        with TestClient(crear_app(contenedor_de_prueba(RepoEnMemoria()))) as cliente:
            assert cliente.get("/ofertas").status_code == 200


class TestLimites:
    def test_recolecciones_responden_429_con_retry_after_al_agotar_el_cupo(self) -> None:
        app = crear_app(
            contenedor_de_prueba(RepoEnMemoria()),
            OpcionesApi(cupos_por_hora={"recolecciones": 2, "documentos": 0}),
        )
        with TestClient(app) as cliente:
            estados = [cliente.post("/recolecciones").status_code for _ in range(3)]
            negada = cliente.post("/recolecciones")
            # Cada ruta tiene su propia ventana: la de oportunidades sigue libre.
            oportunidades = cliente.post("/recolecciones/oportunidades")

        assert estados == [200, 200, 429]
        assert negada.json()["error"]["codigo"] == "limite_frecuencia"
        assert 0 < int(negada.headers["Retry-After"]) <= 3600
        assert oportunidades.status_code == 200

    def test_generar_documentos_tiene_su_cupo(self) -> None:
        app = crear_app(
            contenedor_de_prueba(RepoEnMemoria()),
            OpcionesApi(cupos_por_hora={"recolecciones": 0, "documentos": 1}),
        )
        with TestClient(app) as cliente:
            primera = cliente.post("/postulaciones/no-existe/documentos", json={})
            segunda = cliente.post("/postulaciones/no-existe/documentos", json={})

        assert primera.status_code != 429  # 404/422: cuenta igual, el cupo frena intentos
        assert segunda.status_code == 429

    def test_un_anonimo_no_gasta_el_cupo(self) -> None:
        app = crear_app(
            contenedor_de_prueba(RepoEnMemoria()),
            OpcionesApi(
                token=SecretStr(TOKEN), cupos_por_hora={"recolecciones": 1, "documentos": 0}
            ),
        )
        with TestClient(app) as cliente:
            assert cliente.post("/recolecciones").status_code == 401
            assert cliente.post("/recolecciones", headers=CABECERA_OK).status_code == 200


class TestSettings:
    def _settings(self, monkeypatch: pytest.MonkeyPatch, **variables: str) -> Settings:
        monkeypatch.setenv("DATABASE_URL", "sqlite+pysqlite:///:memory:")
        for nombre, valor in variables.items():
            monkeypatch.setenv(nombre, valor)
        return Settings(_env_file=None)  # type: ignore[call-arg]

    def test_token_vacio_es_sin_token(self, monkeypatch: pytest.MonkeyPatch) -> None:
        assert self._settings(monkeypatch, API_TOKEN="  ").api_token is None

    def test_token_corto_no_arranca(self, monkeypatch: pytest.MonkeyPatch) -> None:
        with pytest.raises(ValidationError, match="32 caracteres"):
            self._settings(monkeypatch, API_TOKEN="corto")

    def test_exigir_token_sin_token_no_arranca(self, monkeypatch: pytest.MonkeyPatch) -> None:
        with pytest.raises(ValidationError, match="API_EXIGIR_TOKEN"):
            self._settings(monkeypatch, API_EXIGIR_TOKEN="true")

    def test_el_token_no_sale_en_el_repr(self, monkeypatch: pytest.MonkeyPatch) -> None:
        settings = self._settings(monkeypatch, API_TOKEN=TOKEN, API_EXIGIR_TOKEN="true")

        assert TOKEN not in repr(settings)

    def test_opciones_desde_settings(self, monkeypatch: pytest.MonkeyPatch) -> None:
        opciones = OpcionesApi.desde_settings(
            self._settings(
                monkeypatch, LIMITE_RECOLECCIONES_POR_HORA="3", APAGADO_DRENAJE_SEGUNDOS="5"
            )
        )

        assert opciones.cupos_por_hora == {"recolecciones": 3, "documentos": 20}
        assert opciones.drenaje_s == 5


class RecolectorLento:
    """Recolector que tarda `segundos` en un hilo y avisa al terminar."""

    def __init__(self, segundos: float) -> None:
        self.segundos = segundos
        self.empezo = threading.Event()
        self.termino = threading.Event()

    def ejecutar(self) -> object:
        self.empezo.set()
        time.sleep(self.segundos)
        self.termino.set()
        return None


class TestDrenaje:
    def test_al_cancelar_espera_que_termine_el_ciclo_en_curso(self) -> None:
        """Regresión: el lifespan cerraba cliente y motor con la recolección todavía en marcha."""
        recolector = RecolectorLento(0.3)

        async def correr() -> None:
            tarea = asyncio.create_task(recolectar_periodicamente(recolector, 3600, drenaje_s=5))
            await asyncio.to_thread(recolector.empezo.wait, 2)
            tarea.cancel()
            with pytest.raises(asyncio.CancelledError):
                await tarea

        asyncio.run(correr())
        assert recolector.termino.is_set(), "la cancelación volvió antes de que terminara el ciclo"

    def test_si_no_alcanza_el_drenaje_se_apaga_igual(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        recolector = RecolectorLento(1.0)

        async def correr() -> None:
            tarea = asyncio.create_task(recolectar_periodicamente(recolector, 3600, drenaje_s=0.05))
            await asyncio.to_thread(recolector.empezo.wait, 2)
            tarea.cancel()
            with pytest.raises(asyncio.CancelledError):
                await tarea
            # Se mira aquí: al salir, asyncio.run espera a los hilos del executor.
            assert not recolector.termino.is_set()

        asyncio.run(correr())
        assert "no terminó a tiempo" in caplog.text


async def test_el_cliente_de_la_ui_manda_el_token() -> None:
    recibidas: list[str | None] = []

    def responder(request: httpx.Request) -> httpx.Response:
        recibidas.append(request.headers.get("authorization"))
        return httpx.Response(200, json=[])

    cliente = ClienteApi("http://api", transporte=httpx.MockTransport(responder), token=TOKEN)
    await cliente.listar_ofertas()
    await cliente.cerrar()

    assert recibidas == [f"Bearer {TOKEN}"]


class TestRevisionSourcery:
    """Hallazgos de la revisión del PR #16, con su regresión."""

    def test_un_solo_cupo_no_tumba_el_arranque(self) -> None:
        app = crear_app(
            contenedor_de_prueba(RepoEnMemoria()), OpcionesApi(cupos_por_hora={"documentos": 1})
        )
        with TestClient(app) as cliente:
            # Sin clave «recolecciones» = sin límite, no KeyError.
            assert {cliente.post("/recolecciones").status_code for _ in range(3)} == {200}

    def test_la_documentacion_es_publica_y_declara_bearer(self) -> None:
        app = crear_app(contenedor_de_prueba(RepoEnMemoria()), OpcionesApi(token=SecretStr(TOKEN)))
        with TestClient(app) as cliente:
            assert cliente.get("/docs").status_code == 200
            esquema = cliente.get("/openapi.json").json()

        assert esquema["components"]["securitySchemes"]["token"] == {
            "type": "http",
            "scheme": "bearer",
        }
        assert esquema["security"] == [{"token": []}]
        assert esquema["paths"]["/health"]["get"]["security"] == []
        assert "security" not in esquema["paths"]["/ofertas"]["get"]  # hereda el global

    def test_sin_token_el_openapi_no_declara_seguridad(self) -> None:
        with TestClient(crear_app(contenedor_de_prueba(RepoEnMemoria()))) as cliente:
            assert "security" not in cliente.get("/openapi.json").json()


class CandadoOcupado:
    """Un recolector con un ciclo (p. ej. manual) que dura `segundos` en otro hilo."""

    def __init__(self, segundos: float) -> None:
        self._candado = threading.Lock()
        self._candado.acquire()
        threading.Timer(segundos, self._candado.release).start()

    def esperar_libre(self, timeout_s: float) -> bool:
        if not self._candado.acquire(timeout=timeout_s):
            return False
        self._candado.release()
        return True


class TestDrenarAlApagar:
    def test_espera_a_una_recoleccion_manual_en_curso(self) -> None:
        """Revisión Sourcery (PR #16): solo se drenaban las programadas; una manual seguía
        usando la base después de `liberar()`."""
        from applyops.main import _drenar

        inicio = time.perf_counter()
        libre = asyncio.run(_drenar([], [CandadoOcupado(0.3)], drenaje_s=5))

        assert libre
        assert time.perf_counter() - inicio >= 0.25

    def test_si_no_termina_a_tiempo_avisa_para_no_cerrar_los_recursos(self) -> None:
        from applyops.main import _drenar

        ocupado = CandadoOcupado(0.5)
        assert not asyncio.run(_drenar([], [ocupado], drenaje_s=0.05))
        assert ocupado.esperar_libre(2)  # que el Timer no quede vivo para el resto de la suite

    def test_los_recolectores_reales_exponen_esperar_libre(self) -> None:
        contenedor = contenedor_de_prueba(RepoEnMemoria())

        assert contenedor.recolectar.esperar_libre(0.1)
        assert contenedor.recolectar_oportunidades.esperar_libre(0.1)
