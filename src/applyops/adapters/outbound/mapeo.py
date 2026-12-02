"""Mapeo tolerante de elementos de una fuente: uno roto se omite, no tumba al resto.

Cada fuente trae decenas o cientos de ofertas por respuesta. Una con forma inesperada (título
nulo, fecha rara, campo faltante) se salta con un warning, y la fuente declara su resultado
`completa=False` si omitió alguna: que una oferta falte por estar mal formada no prueba que se
cerró, así que no se debe vencer nada.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-02
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable
from typing import Any

from applyops.domain.errores import OfertaInvalidaError

logger = logging.getLogger(__name__)


def mapear_seguro[T](
    items: Iterable[Any], mapear: Callable[[Any], T], fuente: str
) -> tuple[list[T], int]:
    """Aplica `mapear` a cada elemento; devuelve lo mapeado y cuántos se omitieron por forma rara.

    AttributeError cubre un título nulo (`None.strip()`) o un campo que no es objeto; el resto,
    las claves o valores que faltan o no se pueden convertir.
    """
    mapeados: list[T] = []
    omitidos = 0
    for item in items:
        try:
            mapeados.append(mapear(item))
        except (AttributeError, KeyError, TypeError, ValueError, OfertaInvalidaError) as error:
            omitidos += 1
            id_item = item.get("id") if isinstance(item, dict) else None
            logger.warning(
                "Oferta con forma inesperada, se omite",
                extra={"fuente": fuente, "id": id_item, "error": repr(error)},
            )
    return mapeados, omitidos
