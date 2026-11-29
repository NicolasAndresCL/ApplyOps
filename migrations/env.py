"""Entorno de Alembic.

La URL sale de DATABASE_URL (la misma variable que usa la app), nunca de
alembic.ini, para no versionar credenciales. Los metadatos de las tablas se
toman de los modelos del adaptador SQLAlchemy (sirven a `--autogenerate`).
Si `config.attributes["connection"]` trae una conexión (tests), se usa esa y
no hace falta DATABASE_URL. Online usa `crear_motor` de la app: hereda el
`connect_timeout` y no pone tope a las consultas de migración.

Refactor: Nicolás Cano Leal / Fecha: 2026-11-29
"""

from __future__ import annotations

import os

from alembic import context

from applyops.adapters.outbound.modelos_sqlalchemy import Base
from applyops.infra.db import crear_motor

config = context.config
target_metadata = Base.metadata


def _url() -> str:
    url = os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError("Falta DATABASE_URL para correr las migraciones")
    return url


def correr_offline() -> None:
    """Genera el SQL sin conectarse (alembic upgrade --sql)."""
    context.configure(url=_url(), target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


def correr_online() -> None:
    """Aplica las migraciones contra la base de datos."""
    externa = config.attributes.get("connection")
    if externa is not None:
        context.configure(connection=externa, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()
        return
    # Mismo motor que la app (con connect_timeout): sin él, `alembic upgrade` al
    # arrancar el contenedor se colgaba con la base inalcanzable. Sin tope de consulta.
    motor = crear_motor(_url(), timeout_consulta_ms=None)
    try:
        with motor.connect() as conexion:
            context.configure(connection=conexion, target_metadata=target_metadata)
            with context.begin_transaction():
                context.run_migrations()
    finally:
        motor.dispose()


if context.is_offline_mode():
    correr_offline()
else:
    correr_online()
