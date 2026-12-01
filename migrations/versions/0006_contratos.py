"""Contratos de mantención del módulo Servicios: tabla `contratos`.

Expand puro (tabla nueva): la versión anterior de la app la ignora. Sin claves foráneas
a propósito: el contrato guarda la foto del plan y de la empresa, y el borrado del
prospecto lo hace la aplicación (en SQLite las FK vienen apagadas).

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-01
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "contratos",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("oportunidad_id", sa.String(32), nullable=False),
        sa.Column("prospecto_id", sa.String(32), nullable=False),
        sa.Column("empresa", sa.String(200), nullable=False),
        sa.Column("plan_clave", sa.String(30), nullable=False),
        sa.Column("plan_nombre", sa.String(100), nullable=False),
        sa.Column("precio_mensual_usd", sa.Integer(), nullable=False),
        sa.Column("horas_mes", sa.Float(), nullable=False),
        sa.Column("inicio", sa.Date(), nullable=False),
        sa.Column("fin", sa.Date(), nullable=True),
        sa.Column("estado", sa.String(20), nullable=False),
        sa.Column("motivo_termino", sa.String(500), nullable=True),
        sa.Column("historial", sa.JSON(), nullable=False),
        sa.Column("horas", sa.JSON(), nullable=False),
        sa.Column("creado_en", sa.DateTime(timezone=True), nullable=False),
        sa.Column("actualizado_en", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_contratos_oportunidad_id", "contratos", ["oportunidad_id"])
    op.create_index("ix_contratos_prospecto_id", "contratos", ["prospecto_id"])
    op.create_index("ix_contratos_estado", "contratos", ["estado"])


def downgrade() -> None:
    op.drop_index("ix_contratos_estado", table_name="contratos")
    op.drop_index("ix_contratos_prospecto_id", table_name="contratos")
    op.drop_index("ix_contratos_oportunidad_id", table_name="contratos")
    op.drop_table("contratos")
