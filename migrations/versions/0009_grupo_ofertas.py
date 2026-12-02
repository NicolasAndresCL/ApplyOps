"""Deduplicación entre fuentes (0.11.0): columna `grupo` en `ofertas`, rellenada, e índice.

Además agrega `vence_en` (nullable): la expiración que declara la fuente (Himalayas `expiryDate`).

Expand puro: la columna lleva `server_default=""`, así la versión anterior de la app puede seguir
insertando ofertas sin conocerla (quedan con grupo vacío hasta que la versión nueva las
vuelva a guardar). Las filas existentes se rellenan aquí con la MISMA normalización del dominio
(`applyops.domain.dedupe.grupo_de`), para que la bandeja agrupe también lo ya recolectado.

Nota de mantenimiento: la migración importa `grupo_de` del dominio a propósito (una sola
normalización). Si esa función cambia en el futuro, hace falta una migración nueva que recalcule
la columna; esta no se reescribe.

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-02
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from applyops.domain.dedupe import LARGO_MAXIMO_GRUPO, grupo_de

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Filas por UPDATE en lote: acota la memoria con una tabla grande.
LOTE = 500


def upgrade() -> None:
    op.add_column(
        "ofertas",
        sa.Column("grupo", sa.String(LARGO_MAXIMO_GRUPO), nullable=False, server_default=""),
    )
    op.add_column("ofertas", sa.Column("vence_en", sa.DateTime(timezone=True), nullable=True))
    conexion = op.get_bind()
    filas = conexion.execute(sa.text("SELECT clave, empresa, titulo FROM ofertas")).all()
    actualizar = sa.text("UPDATE ofertas SET grupo = :grupo WHERE clave = :clave")
    for inicio in range(0, len(filas), LOTE):
        conexion.execute(
            actualizar,
            [
                {"clave": f.clave, "grupo": grupo_de(f.empresa, f.titulo)}
                for f in filas[inicio : inicio + LOTE]
            ],
        )
    op.create_index("ix_ofertas_grupo", "ofertas", ["grupo"])


def downgrade() -> None:
    op.drop_index("ix_ofertas_grupo", table_name="ofertas")
    op.drop_column("ofertas", "vence_en")
    op.drop_column("ofertas", "grupo")
