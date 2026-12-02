"""Recolección periódica gestionada por el ciclo de vida de la app.

No es un `while True` suelto: es una tarea asyncio que arranca en el `lifespan`
de FastAPI y se cancela limpio al apagar. La recolección (bloqueante: httpx y
SQLAlchemy síncronos) corre en un hilo con `asyncio.to_thread` para no frenar
el event loop que atiende la API.

Desde la 0.10.0 sirve a cualquier recolector con `ejecutar()`: la de ofertas y la de
oportunidades externas corren como tareas aparte, cada una con su intervalo, y un ciclo ocupado
(una recolección manual en curso) se omite sin ruido en ambas.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-02
"""

from __future__ import annotations

import asyncio
import logging
from typing import Protocol

from applyops.domain.errores import RecoleccionEnCursoError, RecoleccionOportunidadesEnCursoError
from applyops.infra.logs import correlation_id, nuevo_correlation_id

logger = logging.getLogger(__name__)


class Recolector(Protocol):
    """Cualquier caso de uso de recolección: se dispara con `ejecutar()`."""

    def ejecutar(self) -> object: ...


async def recolectar_periodicamente(
    recolectar: Recolector, intervalo_s: float, nombre: str = "ofertas"
) -> None:
    """Corre un ciclo al arrancar y luego uno cada `intervalo_s`, hasta ser cancelada."""
    while True:
        correlation_id.set(nuevo_correlation_id())
        try:
            await asyncio.to_thread(recolectar.ejecutar)
        except RecoleccionEnCursoError, RecoleccionOportunidadesEnCursoError:
            logger.info(
                "Ciclo programado omitido: ya hay una recolección manual en curso",
                extra={"recolector": nombre},
            )
        except Exception:
            # Frontera declarada: un ciclo fallido se registra y el siguiente se
            # intenta igual; dejar morir la tarea apagaría la recolección en silencio.
            logger.exception("Ciclo de recolección falló", extra={"recolector": nombre})
        await asyncio.sleep(intervalo_s)
