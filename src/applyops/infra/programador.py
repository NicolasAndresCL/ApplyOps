"""Recolección periódica gestionada por el ciclo de vida de la app.

No es un `while True` suelto: es una tarea asyncio que arranca en el `lifespan`
de FastAPI y se cancela limpio al apagar. La recolección (bloqueante: httpx y
SQLAlchemy síncronos) corre en un hilo con `asyncio.to_thread` para no frenar
el event loop que atiende la API.

Desde la 0.10.0 sirve a cualquier recolector con `ejecutar()`: la de ofertas y la de
oportunidades externas corren como tareas aparte, cada una con su intervalo, y un ciclo ocupado
(una recolección manual en curso) se omite sin ruido en ambas.

Desde la 0.12.0 **drena al apagar**: cancelar la tarea no detiene el hilo (Python no mata hilos),
y el `lifespan` cerraba el cliente HTTP y el motor de la base con la recolección todavía usándolos.
Ahora el hilo corre protegido (`asyncio.shield`); al llegar la cancelación se le espera hasta
`drenaje_s` segundos y recién entonces se propaga. Si no alcanza, queda registrado en el log y se
sigue apagando (lo guardado hasta ese punto se conserva; nada se vence en un ciclo incompleto).

Refactor: Nicolás Cano Leal / Fecha: 2026-12-04
"""

from __future__ import annotations

import asyncio
import logging
from typing import Protocol

from applyops.domain.errores import RecoleccionEnCursoError, RecoleccionOportunidadesEnCursoError
from applyops.infra.logs import correlation_id, nuevo_correlation_id

logger = logging.getLogger(__name__)

DRENAJE_POR_DEFECTO_S = 30.0


class Recolector(Protocol):
    """Cualquier caso de uso de recolección: se dispara con `ejecutar()`."""

    def ejecutar(self) -> object: ...


async def _esperar_drenaje(hilo: asyncio.Future[object], drenaje_s: float, nombre: str) -> None:
    """Espera a que termine el ciclo en curso, con tope; el resultado o error ya no importa."""
    logger.info(
        "Apagando: se espera a la recolección en curso",
        extra={"recolector": nombre, "drenaje_s": drenaje_s},
    )
    try:
        await asyncio.wait_for(asyncio.shield(hilo), timeout=drenaje_s)
    except TimeoutError:
        logger.warning(
            "La recolección no terminó a tiempo; se apaga igual", extra={"recolector": nombre}
        )
    except Exception:
        # Frontera declarada: el fallo del ciclo ya no cambia nada, se está apagando.
        logger.exception("La recolección en curso falló mientras se apagaba")


async def recolectar_periodicamente(
    recolectar: Recolector,
    intervalo_s: float,
    nombre: str = "ofertas",
    drenaje_s: float = DRENAJE_POR_DEFECTO_S,
) -> None:
    """Corre un ciclo al arrancar y luego uno cada `intervalo_s`, hasta ser cancelada.

    Si la cancelan con un ciclo en curso, espera hasta `drenaje_s` a que termine.
    """
    while True:
        correlation_id.set(nuevo_correlation_id())
        hilo: asyncio.Future[object] = asyncio.ensure_future(asyncio.to_thread(recolectar.ejecutar))
        try:
            await asyncio.shield(hilo)
        except asyncio.CancelledError:
            if not hilo.done():
                await _esperar_drenaje(hilo, drenaje_s, nombre)
            raise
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
