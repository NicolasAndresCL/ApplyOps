"""Punto de entrada de la UI: `python -m applyops.adapters.inbound.ui.main`.

Composition root de la interfaz: lee `UiSettings`, monta los assets de los temas
si existen, crea el cliente de la API y arranca NiceGUI. Es un proceso aparte de
la API (otro servicio en Docker Compose, con la misma imagen).

Desde la 0.12.0 lee `API_TOKEN` (el mismo de la API) y se lo pasa al cliente: con la API protegida,
la UI sigue funcionando sin que la persona escriba nada. El token nunca llega al navegador: la UI
habla con la API desde el servidor.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-04
"""

from __future__ import annotations

import logging
import secrets
from pathlib import Path

from nicegui import app, ui
from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from applyops.adapters.inbound.ui.cliente import ClienteApi
from applyops.adapters.inbound.ui.temas import AssetsTema
from applyops.adapters.inbound.ui.temas.assets import RUTA_HTTP
from applyops.adapters.inbound.ui.vistas import construir_raiz
from applyops.infra.logs import configurar_logs

logger = logging.getLogger(__name__)

LARGO_MINIMO_SECRETO = 16


class UiSettings(BaseSettings):
    """Variables de entorno de la UI."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    api_url: str = "http://127.0.0.1:8000"
    # El mismo token que exige la API (vacío = la API no lo pide).
    api_token: SecretStr | None = None
    ui_host: str = "127.0.0.1"
    ui_puerto: int = Field(default=8080, ge=1, le=65535)
    # Firma la cookie de sesión donde se guarda el tema elegido. Sin valor fijo, se
    # genera uno por proceso y el tema vuelve al de por defecto al reiniciar.
    ui_storage_secret: str = Field(default_factory=lambda: secrets.token_urlsafe(32))
    temas_assets_dir: Path = Path("assets/temas")
    log_level: str = "INFO"

    @field_validator("ui_storage_secret")
    @classmethod
    def _secreto(cls, valor: str) -> str:
        # Compose pasa la variable vacía cuando no está en .env: se trata como ausente.
        if not valor:
            return secrets.token_urlsafe(32)
        if len(valor) < LARGO_MINIMO_SECRETO:
            raise ValueError(
                f"UI_STORAGE_SECRET debe tener al menos {LARGO_MINIMO_SECRETO} caracteres"
            )
        return valor


def iniciar() -> None:
    settings = UiSettings()
    configurar_logs(settings.log_level)
    assets = AssetsTema(settings.temas_assets_dir)
    if assets.disponibles:
        app.add_static_files(RUTA_HTTP, settings.temas_assets_dir)
    else:
        logger.warning(
            "Sin assets de temas: se usan solo los colores",
            extra={"carpeta": str(settings.temas_assets_dir)},
        )
    token = settings.api_token.get_secret_value().strip() if settings.api_token else None
    cliente = ClienteApi(settings.api_url, token=token or None)
    app.on_shutdown(cliente.cerrar)
    logger.info("UI iniciando", extra={"api_url": settings.api_url, "puerto": settings.ui_puerto})
    ui.run(
        construir_raiz(cliente, assets),
        host=settings.ui_host,
        port=settings.ui_puerto,
        title="ApplyOps",
        favicon="🎯",
        dark=True,
        language="es",
        storage_secret=settings.ui_storage_secret,
        reload=False,
        show=False,
    )


if __name__ in {"__main__", "__mp_main__"}:
    iniciar()
