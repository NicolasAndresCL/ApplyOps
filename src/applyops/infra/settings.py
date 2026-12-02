"""Configuración de ApplyOps, leída del entorno y validada al arrancar (12-factor).

Ningún módulo lee `os.environ` por su cuenta: todo pasa por `Settings`, que
falla al arrancar si falta algo obligatorio, no a la primera request.
Desde la 0.6.0 incluye la ruta del catálogo de servicios del cotizador. Desde la 0.9.0, la
ruta del perfil del CV y la configuración de Claude (clave opcional, modelo, timeout y
reintentos): sin `ANTHROPIC_API_KEY` el CV y la carta se redactan con plantilla. La clave es
`SecretStr`: no sale en `repr()` ni en logs.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-01
"""

from __future__ import annotations

from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Variables de entorno (o `.env`). Los nombres van en mayúsculas en el entorno."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = Field(description="URL SQLAlchemy, p. ej. postgresql+psycopg://…")
    perfil_busqueda_path: Path = Path("perfil/busqueda.yaml")
    catalogo_servicios_path: Path = Path("perfil/catalogo_servicios.yaml")
    recoleccion_intervalo_horas: float = Field(default=0, ge=0)
    http_timeout_segundos: float = Field(default=15, gt=0)
    http_reintentos: int = Field(default=3, ge=1, le=6)
    getonboard_url_base: str = "https://www.getonbrd.com/api/v0"
    getonboard_max_paginas: int = Field(default=4, ge=1, le=20)
    log_level: str = "INFO"
    # CV y carta adaptados (0.9.0). El archivo puede no existir: el error sale al generar.
    perfil_cv_path: Path = Path("perfil/perfil.yaml")
    # Sin clave, la redacción usa la plantilla. Vacía en el .env = sin clave.
    anthropic_api_key: SecretStr | None = None
    claude_modelo: str = "claude-opus-5-5"
    claude_timeout_segundos: float = Field(default=60, gt=0)
    claude_reintentos: int = Field(default=2, ge=0, le=5)

    @property
    def hay_clave_claude(self) -> bool:
        """¿Hay una clave utilizable? Una variable vacía o con espacios no cuenta."""
        clave = self.anthropic_api_key
        return clave is not None and bool(clave.get_secret_value().strip())
