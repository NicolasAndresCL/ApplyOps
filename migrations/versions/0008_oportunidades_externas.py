"""Oportunidades externas (0.10.0): tabla `oportunidades_externas`.

Expand puro (tabla nueva): la versión anterior de la app la ignora. Guarda las licitaciones de
Mercado Público y los encargos freelance de Get on Board con su puntaje y desglose (JSON). Sin
claves foráneas: `oportunidad_embudo_id` solo apunta a `oportunidades` y el vínculo roto se
tolera en la aplicación (en SQLite las FK vienen apagadas). Del comprador se guardan organismo,
unidad y región; nada de las personas que publican.

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-02
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "oportunidades_externas",
        sa.Column("clave", sa.String(300), primary_key=True),
        sa.Column("fuente", sa.String(50), nullable=False),
        sa.Column("id_externo", sa.String(250), nullable=False),
        sa.Column("titulo", sa.String(500), nullable=False),
        sa.Column("descripcion", sa.Text(), nullable=False),
        sa.Column("comprador", sa.String(510), nullable=False),
        sa.Column("unidad", sa.String(510), nullable=True),
        sa.Column("region", sa.String(510), nullable=True),
        sa.Column("tipo", sa.String(20), nullable=True),
        sa.Column("monto", sa.Float(), nullable=True),
        sa.Column("moneda", sa.String(10), nullable=True),
        sa.Column("publicada_en", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cierra_en", sa.DateTime(timezone=True), nullable=True),
        sa.Column("url", sa.String(1000), nullable=False),
        sa.Column("puntaje", sa.Integer(), nullable=False),
        sa.Column("descarte", sa.String(300), nullable=True),
        sa.Column("componentes", sa.JSON(), nullable=False),
        sa.Column("vista_por_primera_vez", sa.DateTime(timezone=True), nullable=False),
        sa.Column("vista_por_ultima_vez", sa.DateTime(timezone=True), nullable=False),
        sa.Column("vencida_en", sa.DateTime(timezone=True), nullable=True),
        sa.Column("oportunidad_embudo_id", sa.String(32), nullable=True),
    )
    op.create_index("ix_oportunidades_externas_puntaje", "oportunidades_externas", ["puntaje"])
    op.create_index("ix_oportunidades_externas_fuente", "oportunidades_externas", ["fuente"])


def downgrade() -> None:
    op.drop_index("ix_oportunidades_externas_fuente", table_name="oportunidades_externas")
    op.drop_index("ix_oportunidades_externas_puntaje", table_name="oportunidades_externas")
    op.drop_table("oportunidades_externas")
