"""Tests del arranque de cada recolector: re-puntuar primero y después la recolección periódica.

Revisión de Sourcery en el PR #27: con las dos cosas como tareas paralelas, el primer ciclo
programado podía encontrar el candado tomado por el re-puntaje y omitirse (la bandeja quedaba sin
recolectar hasta el intervalo siguiente), y si el candado lo tenía una recolección manual que
fallaba antes de su re-puntaje final, nadie re-puntuaba.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-05
"""

from __future__ import annotations

import asyncio
import threading

from applyops.domain.errores import RecoleccionEnCursoError
from applyops.main import OpcionesApi, _arrancar_recolector, _repuntuar_al_arrancar


class _RecolectorFalso:
    """Candado real como el de `RecolectarOfertas`; anota en orden lo que se le pidió."""

    def __init__(self) -> None:
        self.candado = threading.Lock()
        self.llamadas: list[str] = []

    def repuntuar(self) -> int:
        if not self.candado.acquire(blocking=False):
            self.llamadas.append("repuntuar ocupado")
            raise RecoleccionEnCursoError
        try:
            self.llamadas.append("repuntuar")
            return 0
        finally:
            self.candado.release()

    def ejecutar(self) -> object:
        if not self.candado.acquire(blocking=False):
            self.llamadas.append("ejecutar omitido")
            raise RecoleccionEnCursoError
        try:
            self.llamadas.append("ejecutar")
            return None
        finally:
            self.candado.release()

    def esperar_libre(self, timeout_s: float) -> bool:
        if not self.candado.acquire(timeout=timeout_s):
            return False
        self.candado.release()
        return True


def test_re_puntua_antes_del_primer_ciclo_y_el_ciclo_no_se_omite() -> None:
    recolector = _RecolectorFalso()

    async def correr() -> None:
        tarea = asyncio.create_task(
            _arrancar_recolector(recolector, 1, "ofertas", OpcionesApi(esperas_repuntuar_s=(0,)))
        )
        while "ejecutar" not in recolector.llamadas and len(recolector.llamadas) < 5:
            await asyncio.sleep(0.01)
        tarea.cancel()
        await asyncio.gather(tarea, return_exceptions=True)

    asyncio.run(correr())

    assert recolector.llamadas == ["repuntuar", "ejecutar"]


def test_sin_intervalo_solo_re_puntua() -> None:
    recolector = _RecolectorFalso()

    asyncio.run(
        _arrancar_recolector(recolector, 0, "ofertas", OpcionesApi(esperas_repuntuar_s=(0,)))
    )

    assert recolector.llamadas == ["repuntuar"]


def test_con_una_recoleccion_manual_en_curso_espera_y_re_puntua_despues() -> None:
    # La recolección manual puede fallar antes de su re-puntaje final: el del arranque no se rinde.
    recolector = _RecolectorFalso()
    recolector.candado.acquire()
    soltar = threading.Timer(0.2, recolector.candado.release)
    soltar.start()

    asyncio.run(_repuntuar_al_arrancar(recolector, (0,), "ofertas"))

    assert recolector.llamadas == ["repuntuar ocupado", "repuntuar"]
