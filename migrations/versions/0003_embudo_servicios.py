"""Embudo comercial del módulo Servicios: tablas `prospectos` y `oportunidades`.

Expand puro (tablas nuevas): la versión anterior de la app las ignora.

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-29
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "prospectos",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("empresa", sa.String(200), nullable=False),
        sa.Column("canal", sa.String(20), nullable=False),
        sa.Column("contacto", sa.String(200), nullable=False),
        sa.Column("cargo", sa.String(200), nullable=False),
        sa.Column("rubro", sa.String(100), nullable=False),
        sa.Column("pais", sa.String(60), nullable=False),
        sa.Column("medio_contacto", sa.String(300), nullable=False),
        sa.Column("notas", sa.Text(), nullable=False),
        sa.Column("creado_en", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "oportunidades",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column(
            "prospecto_id",
            sa.String(32),
            sa.ForeignKey("prospectos.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("titulo", sa.String(300), nullable=False),
        sa.Column("etapa", sa.String(20), nullable=False),
        sa.Column("monto_estimado_usd", sa.Integer(), nullable=True),
        sa.Column("motivo_perdida", sa.String(500), nullable=True),
        sa.Column("historial", sa.JSON(), nullable=False),
        sa.Column("creada_en", sa.DateTime(timezone=True), nullable=False),
        sa.Column("actualizada_en", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_oportunidades_etapa", "oportunidades", ["etapa"])
    op.create_index("ix_oportunidades_prospecto_id", "oportunidades", ["prospecto_id"])


def downgrade() -> None:
    op.drop_index("ix_oportunidades_prospecto_id", table_name="oportunidades")
    op.drop_index("ix_oportunidades_etapa", table_name="oportunidades")
    op.drop_table("oportunidades")
    op.drop_table("prospectos")
