"""Límite de frecuencia por ventana deslizante, en memoria y con reloj inyectado.

ApplyOps tiene un solo usuario y una sola instancia: basta un contador en memoria por regla
(no por IP: detrás de Traefik todas las peticiones del mismo dueño valen lo mismo). La ventana
es deslizante —se guardan los instantes de los últimos `maximo` usos— para que no haya un
«reinicio a la hora en punto» que permita el doble de peticiones en un minuto.

Un reinicio del proceso vacía los contadores: es aceptable, porque el objetivo es frenar un bucle
o un clic repetido, no auditar el uso. Con varias réplicas habría que moverlo a Traefik o a una
base compartida (anotado en `pendientes.md`).

Refactor: Nicolás Cano Leal / Fecha: 2026-12-04
"""

from __future__ import annotations

import math
import threading
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class Decision:
    """Si la petición pasa y, si no, cuántos segundos faltan para que haya cupo."""

    permitida: bool
    reintentar_en_s: int = 0


@dataclass(slots=True)
class VentanaDeslizante:
    """Permite `maximo` usos en cualquier intervalo de `ventana_s` segundos.

    `maximo == 0` significa sin límite. `reloj` devuelve segundos monótonos (por defecto
    `time.monotonic`, inyectable en los tests). Es segura entre hilos: FastAPI atiende las rutas
    síncronas en un threadpool.
    """

    maximo: int
    ventana_s: float
    reloj: Callable[[], float]
    _usos: deque[float] = field(default_factory=deque)
    _candado: threading.Lock = field(default_factory=threading.Lock)

    def __post_init__(self) -> None:
        if self.maximo < 0 or self.ventana_s <= 0:
            raise ValueError("El límite necesita maximo >= 0 y ventana_s > 0")

    def intentar(self) -> Decision:
        """Registra un uso si hay cupo; si no, dice cuánto esperar (redondeado hacia arriba)."""
        if self.maximo == 0:
            return Decision(permitida=True)
        with self._candado:
            ahora = self.reloj()
            while self._usos and ahora - self._usos[0] >= self.ventana_s:
                self._usos.popleft()
            if len(self._usos) < self.maximo:
                self._usos.append(ahora)
                return Decision(permitida=True)
            espera = self.ventana_s - (ahora - self._usos[0])
            return Decision(permitida=False, reintentar_en_s=max(1, math.ceil(espera)))
