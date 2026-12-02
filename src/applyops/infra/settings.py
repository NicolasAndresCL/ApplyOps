"""Configuración de ApplyOps, leída del entorno y validada al arrancar (12-factor).

Ningún módulo lee `os.environ` por su cuenta: todo pasa por `Settings`, que
falla al arrancar si falta algo obligatorio, no a la primera request.
Desde la 0.6.0 incluye la ruta del catálogo de servicios del cotizador. Desde la 0.9.0, la
ruta del perfil del CV y la configuración de Claude (clave opcional, modelo, timeout y
reintentos): sin `ANTHROPIC_API_KEY` el CV y la carta se redactan con plantilla. La clave es
`SecretStr`: no sale en `repr()` ni en logs. Desde la 0.10.0, los criterios de oportunidades, el
ticket de Mercado Público (`MERCADOPUBLICO_TICKET`, también `SecretStr`; vacío = fuente no
configurada), su tope de detalles y pausa, y el intervalo de la recolección programada de
oportunidades (0 = solo manual). Desde la 0.11.0, las fuentes nuevas de ofertas: Remotive
(habilitada, intervalo entre descargas con mínimo de 6 h por su límite de 4 consultas al día),
Himalayas (habilitada, máximo de páginas por consulta) y la ruta de las empresas objetivo cuyos
tableros de Greenhouse, Lever y Ashby se siguen directo.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-02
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
    # Oportunidades externas (0.10.0): criterios, Mercado Público y su recolección programada.
    perfil_oportunidades_path: Path = Path("perfil/oportunidades.yaml")
    # Ticket personal de api.mercadopublico.cl. Vacío o ausente = la fuente queda «no configurada».
    mercadopublico_ticket: SecretStr | None = None
    mercadopublico_url_base: str = (
        "https://api.mercadopublico.cl/servicios/v1/publico/licitaciones.json"
    )
    # Tope de detalles que se piden por ciclo (la API admite 10.000 peticiones diarias por ticket).
    mercadopublico_max_detalles: int = Field(default=60, ge=1, le=500)
    # Pausa entre detalles: las peticiones van de a una y el servidor castiga las simultáneas.
    mercadopublico_pausa_ms: int = Field(default=300, ge=0, le=5000)
    recoleccion_oportunidades_intervalo_horas: float = Field(default=0, ge=0)
    # Más fuentes de ofertas (0.11.0). Remotive pide máx. 4 consultas al día: de ahí el mínimo
    # de 6 h entre descargas.
    remotive_habilitada: bool = True
    remotive_intervalo_horas: float = Field(default=6, ge=6)
    himalayas_habilitada: bool = True
    # Sin API key los límites de Himalayas son bajos: 2 páginas (40 ofertas) por consulta.
    himalayas_max_paginas: int = Field(default=2, ge=1, le=10)
    # Tableros de empleo de las empresas objetivo (Greenhouse, Lever, Ashby). Sin el archivo real
    # se usa el ejemplo versionado.
    empresas_objetivo_path: Path = Path("perfil/empresas_objetivo.yaml")

    @property
    def hay_ticket_mercadopublico(self) -> bool:
        """¿Hay un ticket utilizable? Una variable vacía o con espacios no cuenta."""
        ticket = self.mercadopublico_ticket
        return ticket is not None and bool(ticket.get_secret_value().strip())

    @property
    def hay_clave_claude(self) -> bool:
        """¿Hay una clave utilizable? Una variable vacía o con espacios no cuenta."""
        clave = self.anthropic_api_key
        return clave is not None and bool(clave.get_secret_value().strip())
