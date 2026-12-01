"""Seguimiento de postulaciones: tabla `postulaciones`.

Expand puro (tabla nueva): la versión anterior de la app la ignora. Sin clave
foránea a `ofertas` a propósito: la postulación guarda una foto de la oferta y
debe sobrevivir si la oferta se borra.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-01
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "postulaciones",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("oferta_clave", sa.String(300), nullable=False),
        sa.Column("titulo", sa.String(300), nullable=False),
        sa.Column("empresa", sa.String(200), nullable=False),
        sa.Column("url", sa.String(1000), nullable=False),
        sa.Column("estado", sa.String(20), nullable=False),
        sa.Column("postulada_en", sa.DateTime(timezone=True), nullable=True),
        sa.Column("motivo_cierre", sa.String(500), nullable=True),
        sa.Column("historial", sa.JSON(), nullable=False),
        sa.Column("creada_en", sa.DateTime(timezone=True), nullable=False),
        sa.Column("actualizada_en", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("oferta_clave", name="uq_postulaciones_oferta_clave"),
    )
    op.create_index("ix_postulaciones_estado", "postulaciones", ["estado"])
    op.create_index("ix_postulaciones_actualizada_en", "postulaciones", ["actualizada_en"])


def downgrade() -> None:
    op.drop_index("ix_postulaciones_actualizada_en", table_name="postulaciones")
    op.drop_index("ix_postulaciones_estado", table_name="postulaciones")
    op.drop_table("postulaciones")
