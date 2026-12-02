"""CV y carta adaptados (0.9.0): tabla `documentos_postulacion`.

Expand puro (tabla nueva): la versión anterior de la app la ignora. Sin claves foráneas a
propósito: la aplicación borra los documentos antes que su postulación (en SQLite las FK
vienen apagadas). Guarda el contenido pintado (JSON) y los bytes de ambos PDF para poder
bajar exactamente lo que se envió.

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-01
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "documentos_postulacion",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("postulacion_id", sa.String(32), nullable=False),
        sa.Column("creado_en", sa.DateTime(timezone=True), nullable=False),
        sa.Column("idioma", sa.String(5), nullable=False),
        sa.Column("origen", sa.String(20), nullable=False),
        sa.Column("modelo", sa.String(100), nullable=True),
        sa.Column("motivo_respaldo", sa.String(500), nullable=True),
        sa.Column("contenido", sa.JSON(), nullable=False),
        sa.Column("hechos_citados", sa.JSON(), nullable=False),
        sa.Column("cv_pdf", sa.LargeBinary(), nullable=False),
        sa.Column("carta_pdf", sa.LargeBinary(), nullable=False),
    )
    op.create_index(
        "ix_documentos_postulacion_postulacion_id", "documentos_postulacion", ["postulacion_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_documentos_postulacion_postulacion_id", table_name="documentos_postulacion")
    op.drop_table("documentos_postulacion")
