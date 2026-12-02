"""Caché en memoria con vencimiento (TTL) y reloj inyectable, para fuentes que descargan todo.

Remotive pide no consultar su API más de 4 veces al día y los tableros de los ATS entregan la
empresa entera: ambos descargan UNA vez y filtran por cada consulta del perfil en el cliente. Sin
caché, las 6 consultas de un ciclo serían 6 descargas idénticas. Reglas:

- Una descarga que falla (`FuenteNoDisponibleError`) NO se guarda como valor, pero se recuerda
  `ttl_error_segundos` para que las demás consultas del MISMO ciclo no repitan la descarga (con
  sus reintentos y esperas) contra una fuente que acaba de caerse: vuelven a recibir el mismo
  error. Pasado ese lapso se vuelve a intentar. Con `ttl_error_segundos=0` no se recuerda nada.
- Un candado serializa las cargas: si dos hilos piden lo mismo a la vez, solo uno descarga.
- El reloj es monótono por defecto (no le afectan los cambios de hora del sistema); los tests
  inyectan uno falso para avanzar el tiempo sin esperar.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-02
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable

from applyops.domain.errores import FuenteNoDisponibleError


class CacheTtl[T]:
    """Valores por clave que vencen `ttl_segundos` después de cargarse."""

    def __init__(
        self,
        ttl_segundos: float,
        reloj: Callable[[], float] = time.monotonic,
        ttl_error_segundos: float = 0,
    ) -> None:
        if ttl_segundos <= 0:
            raise ValueError("ttl_segundos debe ser > 0")
        self._ttl = ttl_segundos
        self._ttl_error = ttl_error_segundos
        self._reloj = reloj
        self._valores: dict[str, tuple[float, T]] = {}
        self._errores: dict[str, tuple[float, str, str]] = {}
        self._candado = threading.Lock()

    def obtener(self, clave: str, cargar: Callable[[], T]) -> T:
        """El valor vigente de `clave`, o el que devuelva `cargar()` (que se cachea al volver).

        Lanza `FuenteNoDisponibleError` si la carga falló (ahora o hace menos de `ttl_error`).
        """
        with self._candado:
            ahora = self._reloj()
            valor = self._valores.get(clave)
            if valor is not None and ahora - valor[0] < self._ttl:
                return valor[1]
            error = self._errores.get(clave)
            if error is not None and ahora - error[0] < self._ttl_error:
                raise FuenteNoDisponibleError(error[1], error[2])
            try:
                nuevo = cargar()
            except FuenteNoDisponibleError as fallo:
                if self._ttl_error > 0:
                    self._errores[clave] = (self._reloj(), fallo.fuente, fallo.motivo)
                raise
            self._errores.pop(clave, None)
            self._valores[clave] = (self._reloj(), nuevo)
            return nuevo
