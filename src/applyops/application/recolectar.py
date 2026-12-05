"""Caso de uso: recolectar ofertas de todas las fuentes, puntuarlas y guardarlas.

Degradación elegante: si una consulta de una fuente falla
(`FuenteNoDisponibleError`), se registra en el resumen, se guardan igual las
ofertas que trajeron las demás consultas de esa fuente y el ciclo sigue con las
otras fuentes. Cualquier otro error es un bug y sube.

Vencimiento: solo cuando una fuente respondió COMPLETA —todas sus consultas sin
error y cada una declarando `completa` (sin corte por tope de páginas ni ofertas
omitidas)— sus ofertas guardadas que ya no vinieron se marcan vencidas. Con un
resultado parcial, que una oferta falte no prueba que se cerró. Si se quita una
consulta del perfil, vencen las ofertas que solo ella traía: ya no son parte de
la búsqueda.

Un candado impide dos recolecciones simultáneas (el scheduler y un
`POST /recolecciones` manual), que duplicarían las llamadas a las fuentes sin
aportar nada.

Circuit breaker por fuente (0.11.0): si TODAS las consultas de una fuente fallan en
`BREAKER_FALLOS` ciclos seguidos, se salta `BREAKER_ENFRIAMIENTO_MIN` minutos, para no seguir
golpeando (y esperando los reintentos de) una fuente caída en cada ciclo. Un ciclo en que al menos
una consulta responde cierra el circuito. Vencido el enfriamiento la fuente vuelve a probarse
(estado «semiabierto»): si falla otra vez, el circuito se reabre de inmediato, sin esperar otros
`BREAKER_FALLOS` ciclos. El estado vive en memoria (se pierde al reiniciar: es solo un freno) y
`estado_fuentes()` lo expone junto con el último resultado de cada fuente para `GET /fuentes`.

Desde la 0.12.0 `esperar_libre()` deja que el apagado espere a un ciclo en curso (también
uno manual) antes de cerrar los recursos.

Re-puntuar (0.15.0): el perfil se lee al arrancar, así que al cambiar `busqueda.yaml` lo guardado
quedaba con puntajes del perfil anterior hasta que su fuente lo volviera a traer; una fuente caída o
parcial dejaba la bandeja mezclando dos perfiles (Sourcery, revisión del PR #8). Ahora `repuntuar()`
(lo llama el arranque de la API) y el final de cada ciclo recalculan TODAS las vigentes —sin tope,
descartadas incluidas— y escriben solo las que cambiaron (`RepoOfertas.actualizar_puntajes`). Al
final del ciclo se saltan las que el ciclo acaba de puntuar, y un fallo ahí no convierte en fallida
una recolección ya guardada. Mismo diseño que las oportunidades en la 0.14.0.

Idioma inferido (0.15.0): a la oferta que llega sin idioma se le deduce del texto
(`domain.idioma.completar_idioma`) antes de puntuarla, una vez por clave.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-05
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from applyops.domain.errores import FuenteNoDisponibleError, RecoleccionEnCursoError
from applyops.domain.idioma import completar_idioma
from applyops.domain.oferta import Oferta
from applyops.domain.perfil import PerfilBusqueda
from applyops.domain.puertos import FiltroOfertas, FuenteOfertas, RepoOfertas
from applyops.domain.scoring import OfertaPuntuada, Puntaje, puntuar

logger = logging.getLogger(__name__)

# Ciclos seguidos con TODAS las consultas caídas para abrir el circuito de una fuente.
BREAKER_FALLOS = 3
# Minutos que una fuente con el circuito abierto se salta antes de volver a probarse.
BREAKER_ENFRIAMIENTO_MIN = 30


@dataclass(frozen=True, slots=True)
class ResultadoFuente:
    """Lo que dejó una fuente en un ciclo. `error` no vacío = fuente degradada."""

    fuente: str
    encontradas: int
    nuevas: int
    error: str | None = None
    vencidas: int = 0


@dataclass(frozen=True, slots=True)
class ResumenRecoleccion:
    """Resultado de un ciclo completo de recolección."""

    inicio: datetime
    fin: datetime
    resultados: tuple[ResultadoFuente, ...]

    @property
    def total_nuevas(self) -> int:
        return sum(r.nuevas for r in self.resultados)

    @property
    def fuentes_con_error(self) -> tuple[str, ...]:
        return tuple(r.fuente for r in self.resultados if r.error is not None)


@dataclass(frozen=True, slots=True)
class EstadoFuente:
    """Una fuente de ofertas: si está habilitada, su último ciclo y su circuito.

    `circuito_abierto_hasta` solo trae valor mientras el circuito sigue abierto (la fuente se
    salta); `fallos_seguidos` cuenta los ciclos seguidos con todas las consultas caídas.
    """

    nombre: str
    habilitada: bool
    ultima: ResultadoFuente | None = None
    ultima_en: datetime | None = None
    circuito_abierto_hasta: datetime | None = None
    fallos_seguidos: int = 0


@dataclass(slots=True)
class _Circuito:
    """Estado mutable del breaker de una fuente."""

    fallos: int = 0
    abierto_hasta: datetime | None = None


@dataclass(frozen=True, slots=True)
class _Busqueda:
    ofertas: list[Oferta]
    errores: list[str]
    completa: bool
    # Todas las consultas del perfil fallaron: lo que cuenta para el circuit breaker.
    fallo_total: bool


class RecolectarOfertas:
    """Recorre las fuentes con las consultas del perfil y guarda lo encontrado ya puntuado.

    `deshabilitadas` son los nombres de fuentes que existen pero están apagadas por configuración:
    no corren, solo aparecen en `estado_fuentes()` para que se vea por qué no traen nada.
    """

    def __init__(
        self,
        fuentes: Sequence[FuenteOfertas],
        repo: RepoOfertas,
        perfil: PerfilBusqueda,
        reloj: Callable[[], datetime],
        deshabilitadas: Sequence[str] = (),
    ) -> None:
        self._fuentes = tuple(fuentes)
        self._repo = repo
        self._perfil = perfil
        self._reloj = reloj
        self._deshabilitadas = tuple(deshabilitadas)
        self._candado = threading.Lock()
        self._circuitos: dict[str, _Circuito] = {f.nombre: _Circuito() for f in self._fuentes}
        # Lo último de cada fuente, en memoria: se pierde al reiniciar (es solo informativo).
        self._ultimos: dict[str, tuple[ResultadoFuente, datetime]] = {}
        # Claves que puntuó el ciclo en curso: re-puntuarlas al final sería trabajo repetido.
        self._traidas_en_el_ciclo: set[str] = set()

    def esperar_libre(self, timeout_s: float) -> bool:
        """Espera hasta `timeout_s` a que no haya un ciclo corriendo (manual o programado).

        La usa el apagado antes de cerrar el cliente HTTP y la base: un hilo no se puede matar.
        """
        if not self._candado.acquire(timeout=timeout_s):
            return False
        self._candado.release()
        return True

    def ejecutar(self) -> ResumenRecoleccion:
        """Corre un ciclo. Lanza `RecoleccionEnCursoError` si ya hay otro corriendo."""
        if not self._candado.acquire(blocking=False):
            raise RecoleccionEnCursoError
        try:
            inicio = self._reloj()
            self._traidas_en_el_ciclo = set()
            resultados = tuple(self._recolectar_fuente(f) for f in self._fuentes)
            self._repuntuar_sin_tumbar_el_ciclo()
            resumen = ResumenRecoleccion(inicio=inicio, fin=self._reloj(), resultados=resultados)
            for r in resultados:
                self._ultimos[r.fuente] = (r, resumen.fin)
        finally:
            self._candado.release()
        logger.info(
            "Recolección terminada",
            extra={
                "nuevas": resumen.total_nuevas,
                "fuentes_con_error": list(resumen.fuentes_con_error),
                "segundos": round((resumen.fin - resumen.inicio).total_seconds(), 2),
            },
        )
        return resumen

    def repuntuar(self) -> int:
        """Vuelve a puntuar todas las vigentes con el perfil actual. Devuelve cuántas cambiaron.

        La llama el arranque de la API: cambiar `busqueda.yaml` y reiniciar re-ordena la bandeja sin
        esperar a una recolección. Lanza `RecoleccionEnCursoError` si hay un ciclo corriendo (ese
        ciclo re-puntúa al terminar).
        """
        if not self._candado.acquire(blocking=False):
            raise RecoleccionEnCursoError
        try:
            repuntuadas = self._repuntuar_vigentes(excepto=frozenset())
        finally:
            self._candado.release()
        logger.info("Ofertas re-puntuadas", extra={"repuntuadas": repuntuadas})
        return repuntuadas

    def _repuntuar_sin_tumbar_el_ciclo(self) -> int | None:
        """Re-puntúa al final del ciclo. Si falla, lo que guardó cada fuente sigue valiendo."""
        try:
            return self._repuntuar_vigentes(excepto=self._traidas_en_el_ciclo)
        except Exception:
            logger.warning("No se pudo re-puntuar al final de la recolección", exc_info=True)
            return None

    def _repuntuar_vigentes(self, excepto: frozenset[str] | set[str]) -> int:
        """Re-puntúa las vigentes (descartadas incluidas) que no están en `excepto`.

        Solo escribe las que cambiaron: con el mismo perfil, un ciclo no escribe nada.
        """
        # Sin tope: con uno, ordenado por puntaje, las de abajo no se re-puntuarían nunca.
        vigentes = self._repo.listar(FiltroOfertas(incluir_descartadas=True, limite=None))
        cambiados: dict[str, Puntaje] = {}
        for guardada in vigentes:
            clave = guardada.oferta.clave
            if clave in excepto:
                continue
            nuevo = puntuar(guardada.oferta, self._perfil)
            if nuevo != guardada.puntaje:
                cambiados[clave] = nuevo
        return self._repo.actualizar_puntajes(cambiados) if cambiados else 0

    def estado_fuentes(self) -> list[EstadoFuente]:
        """Cada fuente (primero las habilitadas) con su último ciclo y el estado de su circuito."""
        ahora = self._reloj()
        estados = []
        for fuente in self._fuentes:
            circuito = self._circuitos[fuente.nombre]
            ultimo = self._ultimos.get(fuente.nombre)
            abierto = circuito.abierto_hasta
            estados.append(
                EstadoFuente(
                    nombre=fuente.nombre,
                    habilitada=True,
                    ultima=ultimo[0] if ultimo else None,
                    ultima_en=ultimo[1] if ultimo else None,
                    circuito_abierto_hasta=abierto if abierto and abierto > ahora else None,
                    fallos_seguidos=circuito.fallos,
                )
            )
        estados.extend(EstadoFuente(nombre=n, habilitada=False) for n in self._deshabilitadas)
        return estados

    def _recolectar_fuente(self, fuente: FuenteOfertas) -> ResultadoFuente:
        circuito = self._circuitos[fuente.nombre]
        ahora = self._reloj()
        if circuito.abierto_hasta is not None and ahora < circuito.abierto_hasta:
            logger.warning(
                "Circuito abierto: se salta la fuente",
                extra={"fuente": fuente.nombre, "hasta": circuito.abierto_hasta.isoformat()},
            )
            hasta = circuito.abierto_hasta.strftime("%H:%M")
            return ResultadoFuente(fuente.nombre, 0, 0, error=f"circuito abierto hasta {hasta} UTC")
        busqueda = self._buscar_todas(fuente)
        self._registrar_ciclo(fuente.nombre, circuito, busqueda.fallo_total, ahora)
        ofertas, errores, completa = busqueda.ofertas, busqueda.errores, busqueda.completa
        error = "; ".join(errores) if errores else None
        if errores:
            logger.warning(
                "Fuente degradada: se guarda lo que respondió",
                extra={"fuente": fuente.nombre, "motivo": error, "ofertas": len(ofertas)},
            )
        ahora = self._reloj()
        puntuadas = [OfertaPuntuada(o, puntuar(o, self._perfil), ahora) for o in ofertas]
        nuevas = self._repo.guardar(puntuadas)
        self._traidas_en_el_ciclo.update(o.clave for o in ofertas)
        vencidas = 0
        if not errores and completa:
            vencidas = self._repo.marcar_vencidas(fuente.nombre, [o.clave for o in ofertas], ahora)
        elif not errores:
            logger.info(
                "Resultado incompleto (tope de páginas u ofertas omitidas): no se vence nada",
                extra={"fuente": fuente.nombre},
            )
        return ResultadoFuente(
            fuente.nombre, encontradas=len(ofertas), nuevas=nuevas, error=error, vencidas=vencidas
        )

    def _registrar_ciclo(
        self, nombre: str, circuito: _Circuito, fallo_total: bool, ahora: datetime
    ) -> None:
        """Actualiza el breaker: un ciclo con alguna consulta sana lo cierra; si todas cayeron,
        suma un fallo y, al llegar a `BREAKER_FALLOS`, abre (o reabre) el circuito."""
        if not fallo_total:
            if circuito.fallos:
                logger.info("Circuito cerrado: la fuente respondió", extra={"fuente": nombre})
            circuito.fallos = 0
            circuito.abierto_hasta = None
            return
        circuito.fallos += 1
        if circuito.fallos >= BREAKER_FALLOS:
            circuito.abierto_hasta = ahora + timedelta(minutes=BREAKER_ENFRIAMIENTO_MIN)
            logger.warning(
                "Circuito abierto: la fuente falló en todas sus consultas",
                extra={
                    "fuente": nombre,
                    "ciclos_seguidos": circuito.fallos,
                    "enfriamiento_min": BREAKER_ENFRIAMIENTO_MIN,
                },
            )

    def _buscar_todas(self, fuente: FuenteOfertas) -> _Busqueda:
        """Ofertas de todas las consultas (deduplicadas), motivos de las que fallaron, si todas
        las que respondieron lo hicieron completas y si fallaron todas.

        Varias consultas devuelven la misma oferta («python» y «backend»): se
        deduplica por clave. Una consulta caída no descarta lo que trajeron las demás.
        """
        por_clave: dict[str, Oferta] = {}
        errores: list[str] = []
        completa = True
        for consulta in self._perfil.consultas:
            try:
                resultado = fuente.buscar(consulta)
            except FuenteNoDisponibleError as error:
                errores.append(f"«{consulta}»: {error.motivo}")
                continue
            completa = completa and resultado.completa
            for oferta in resultado.ofertas:
                if oferta.clave not in por_clave:
                    por_clave[oferta.clave] = completar_idioma(oferta)
        fallo_total = len(errores) == len(self._perfil.consultas)
        return _Busqueda(list(por_clave.values()), errores, completa, fallo_total)
