"""Idioma inferido (0.15.0): columna `ofertas.idioma_inferido` y relleno de lo ya recolectado.

853 de 949 ofertas vigentes llegaban sin idioma (2026-12-05): el filtro de la bandeja casi no
filtraba. Aquí se agrega la marca y se infiere el idioma de las guardadas que no lo traían, con la
MISMA función que usa la recolección (`applyops.domain.idioma.inferir_idioma`). El puntaje de esas
ofertas lo recalcula el arranque de la API (re-puntuar), que corre después de migrar.

Expand puro: la columna lleva `server_default` falso, así la versión anterior de la app puede seguir
insertando sin conocerla. `downgrade` borra lo inferido (vuelve a `NULL`) antes de quitar la marca:
sin ella no se distinguiría de lo publicado por la fuente.

Nota de mantenimiento: si `inferir_idioma` cambia, hace falta una migración nueva que recalcule;
esta no se reescribe.

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-05
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from applyops.domain.idioma import inferir_idioma

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Filas por lote: las descripciones pesan (mediana ~5 KB); se leen de a LOTE para acotar la memoria.
LOTE = 200


def upgrade() -> None:
    op.add_column(
        "ofertas",
        sa.Column("idioma_inferido", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    conexion = op.get_bind()
    claves = conexion.execute(sa.text("SELECT clave FROM ofertas WHERE idioma IS NULL")).scalars()
    pendientes = list(claves)
    leer = sa.text(
        "SELECT clave, titulo, descripcion FROM ofertas WHERE clave IN :claves"
    ).bindparams(sa.bindparam("claves", expanding=True))
    actualizar = sa.text(
        # `idioma IS NULL` otra vez: si algo publicó un idioma real entre la lectura y la escritura,
        # gana el publicado (revisión Sourcery, PR #28).
        "UPDATE ofertas SET idioma = :idioma, idioma_inferido = :inferido"
        " WHERE clave = :clave AND idioma IS NULL"
    )
    for inicio in range(0, len(pendientes), LOTE):
        filas = conexion.execute(leer, {"claves": pendientes[inicio : inicio + LOTE]}).all()
        cambios = [
            {"clave": f.clave, "idioma": idioma, "inferido": True}
            for f in filas
            if (idioma := inferir_idioma(f.titulo, f.descripcion)) is not None
        ]
        if cambios:
            conexion.execute(actualizar, cambios)


def downgrade() -> None:
    op.execute("UPDATE ofertas SET idioma = NULL WHERE idioma_inferido")
    op.drop_column("ofertas", "idioma_inferido")
