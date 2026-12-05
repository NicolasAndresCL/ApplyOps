"""Casos de uso de las oportunidades externas: recolectar, consultar y llevar al embudo (0.10.0).

`RecolectarOportunidades` recorre las fuentes de licitaciones y encargos freelance, puntúa lo que
traen con los criterios vigentes y lo guarda en la bandeja aparte. Mismas reglas que la
recolección de ofertas, pensadas para que una fuente caída o sin configurar no ensucie nada:

- **Solo corre lo configurado.** Una fuente sin ticket se reporta `no_configurada` y no se ejecuta,
  sin error ni ruido en el log (el ticket de Mercado Público llega por `.env` cuando exista).
- **Degrada por fuente.** Si una lanza `FuenteNoDisponibleError`, queda `error` en el resumen y las
  demás siguen; cualquier otra excepción es un bug y sube.
- **Vence solo con todo completo.** Las oportunidades de una fuente ya no vistas se marcan vencidas
  únicamente si respondió completa y sin error: faltar en un resultado cortado por un tope no
  prueba que se cerró.
- **Un candado** impide dos recolecciones simultáneas (programador y botón manual): duplicarían
  las peticiones a una API con tope diario por ticket.
- **Los secretos no viajan.** El `detalle` del resumen sale de mensajes que construyen los
  adaptadores sin el ticket; el caso de uso nunca ve el secreto.

`LlevarAlEmbudo` es el clic humano del ADR 0003: crea el prospecto y la oportunidad en
«identificado» con `GestionarEmbudo` (no duplica sus reglas) y marca la externa con el id de la
oportunidad. No envía nada a nadie. La nota con el origen (fuente, código, URL, monto con su
moneda tal cual y cierre) va en las notas del PROSPECTO: la oportunidad del embudo no tiene campo
de notas. El monto estimado del embudo es USD: solo se llena con licitaciones en USD; en cualquier
otra moneda queda vacío y el dato vive en la nota, porque convertir esconde un tipo de cambio.

Desde la 0.12.0 `RecolectarOportunidades.esperar_libre()` deja que el apagado espere a un ciclo
en curso antes de cerrar los recursos.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-05
"""

from __future__ import annotations

import logging
import math
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from applyops.application.servicios.embudo import DatosProspecto, GestionarEmbudo
from applyops.domain.errores import (
    ApplyOpsError,
    FuenteNoDisponibleError,
    OportunidadExternaYaEnEmbudoError,
    OportunidadNoEncontradaError,
    RecoleccionOportunidadesEnCursoError,
)
from applyops.domain.servicios.embudo import Canal
from applyops.domain.servicios.oportunidades_externas import (
    FUENTE_MERCADO_PUBLICO,
    CriteriosOportunidades,
    OportunidadExterna,
    OportunidadPuntuada,
    dias_hasta_cierre,
    puntuar_oportunidad,
)
from applyops.domain.servicios.puertos import (
    FiltroOportunidades,
    FuenteOportunidades,
    RepoOportunidadesExternas,
)

logger = logging.getLogger(__name__)

EstadoFuente = Literal["ok", "parcial", "error", "no_configurada"]
# Largos máximos de las columnas del embudo (prospectos.empresa y oportunidades.titulo).
LARGO_EMPRESA = 200
LARGO_TITULO = 300
CANAL_POR_FUENTE = {
    FUENTE_MERCADO_PUBLICO: Canal.MERCADO_PUBLICO,
}
RUBRO_SECTOR_PUBLICO = "Sector público"


@dataclass(frozen=True, slots=True)
class ResultadoFuenteOportunidades:
    """Lo que dejó una fuente en un ciclo. `detalle` explica un estado distinto de `ok`."""

    fuente: str
    estado: EstadoFuente
    encontradas: int = 0
    nuevas: int = 0
    actualizadas: int = 0
    vencidas: int = 0
    detalle: str = ""


@dataclass(frozen=True, slots=True)
class ResumenRecoleccionOportunidades:
    """Resultado de un ciclo completo de recolección de oportunidades."""

    inicio: datetime
    fin: datetime
    resultados: tuple[ResultadoFuenteOportunidades, ...]

    @property
    def total_nuevas(self) -> int:
        return sum(r.nuevas for r in self.resultados)


@dataclass(frozen=True, slots=True)
class EstadoFuenteOportunidades:
    """Una fuente, si está lista para correr y qué pasó la última vez que corrió."""

    nombre: str
    configurada: bool
    ultima: ResultadoFuenteOportunidades | None = None
    ultima_en: datetime | None = None


class RecolectarOportunidades:
    """Recorre las fuentes configuradas, puntúa con los criterios y guarda en la bandeja."""

    def __init__(
        self,
        fuentes: Sequence[FuenteOportunidades],
        repo: RepoOportunidadesExternas,
        criterios: CriteriosOportunidades,
        reloj: Callable[[], datetime],
    ) -> None:
        self._fuentes = tuple(fuentes)
        self._repo = repo
        self._criterios = criterios
        self._reloj = reloj
        self._candado = threading.Lock()
        # Lo último de cada fuente, en memoria: se pierde al reiniciar (es solo informativo).
        self._ultimos: dict[str, tuple[ResultadoFuenteOportunidades, datetime]] = {}

    def esperar_libre(self, timeout_s: float) -> bool:
        """Espera hasta `timeout_s` a que no haya un ciclo corriendo (manual o programado).

        La usa el apagado antes de cerrar el cliente HTTP y la base: un hilo no se puede matar.
        """
        if not self._candado.acquire(timeout=timeout_s):
            return False
        self._candado.release()
        return True

    def ejecutar(self) -> ResumenRecoleccionOportunidades:
        """Corre un ciclo. Lanza `RecoleccionOportunidadesEnCursoError` si ya hay otro corriendo."""
        if not self._candado.acquire(blocking=False):
            raise RecoleccionOportunidadesEnCursoError
        try:
            inicio = self._reloj()
            resultados = tuple(self._recolectar_fuente(f) for f in self._fuentes)
            resumen = ResumenRecoleccionOportunidades(
                inicio=inicio, fin=self._reloj(), resultados=resultados
            )
            for r in resultados:
                self._ultimos[r.fuente] = (r, resumen.fin)
        finally:
            self._candado.release()
        logger.info(
            "Recolección de oportunidades terminada",
            extra={
                "nuevas": resumen.total_nuevas,
                "estados": {r.fuente: r.estado for r in resumen.resultados},
                "segundos": round((resumen.fin - resumen.inicio).total_seconds(), 2),
            },
        )
        return resumen

    def estado_fuentes(self) -> list[EstadoFuenteOportunidades]:
        """Cada fuente con su configuración y su último resultado (si ya corrió en este proceso)."""
        estados = []
        for fuente in self._fuentes:
            ultimo = self._ultimos.get(fuente.nombre)
            estados.append(
                EstadoFuenteOportunidades(
                    nombre=fuente.nombre,
                    configurada=fuente.configurada,
                    ultima=ultimo[0] if ultimo else None,
                    ultima_en=ultimo[1] if ultimo else None,
                )
            )
        return estados

    def _recolectar_fuente(self, fuente: FuenteOportunidades) -> ResultadoFuenteOportunidades:
        if not fuente.configurada:
            return ResultadoFuenteOportunidades(
                fuente.nombre, "no_configurada", detalle="Falta su configuración (ticket)"
            )
        try:
            resultado = fuente.buscar()
        except FuenteNoDisponibleError as error:
            logger.warning(
                "Fuente de oportunidades degradada",
                extra={"fuente": fuente.nombre, "motivo": error.motivo},
            )
            return ResultadoFuenteOportunidades(fuente.nombre, "error", detalle=error.motivo)
        ahora = self._reloj()
        por_clave = {o.clave: o for o in resultado.oportunidades}
        puntuadas = [
            OportunidadPuntuada(
                oportunidad=o,
                puntaje=puntuar_oportunidad(o, self._criterios, ahora),
                vista_por_primera_vez=ahora,
                vista_por_ultima_vez=ahora,
            )
            for o in por_clave.values()
        ]
        nuevas = self._repo.guardar(puntuadas)
        vencidas = 0
        if resultado.completa:
            vencidas = self._repo.marcar_vencidas(fuente.nombre, list(por_clave), ahora)
        else:
            logger.info(
                "Resultado incompleto: no se vence nada",
                extra={"fuente": fuente.nombre, "motivo": resultado.motivo},
            )
        return ResultadoFuenteOportunidades(
            fuente.nombre,
            "ok" if resultado.completa else "parcial",
            encontradas=len(puntuadas),
            nuevas=nuevas,
            actualizadas=len(puntuadas) - nuevas,
            vencidas=vencidas,
            detalle="" if resultado.completa else resultado.motivo,
        )


@dataclass(frozen=True, slots=True)
class OportunidadConPlazo:
    """La oportunidad con los días que faltan para su cierre, según el reloj del servidor.

    Así la API y la UI no necesitan reloj: `dias_al_cierre` es None sin fecha de cierre y puede
    ser negativo si ya pasó.
    """

    puntuada: OportunidadPuntuada
    dias_al_cierre: int | None


class ConsultarOportunidades:
    """Lectura de la bandeja de oportunidades externas."""

    def __init__(self, repo: RepoOportunidadesExternas, reloj: Callable[[], datetime]) -> None:
        self._repo = repo
        self._reloj = reloj

    def listar(self, filtro: FiltroOportunidades) -> list[OportunidadConPlazo]:
        return [self._con_plazo(p) for p in self._repo.listar(filtro)]

    def obtener(self, clave: str) -> OportunidadConPlazo:
        """Lanza `OportunidadExternaNoEncontradaError` si no existe."""
        return self._con_plazo(self._repo.obtener(clave))

    def _con_plazo(self, puntuada: OportunidadPuntuada) -> OportunidadConPlazo:
        dias = dias_hasta_cierre(puntuada.oportunidad, self._reloj())
        return OportunidadConPlazo(puntuada, None if dias is None else math.floor(dias))


@dataclass(frozen=True, slots=True)
class OportunidadLlevada:
    """Los ids que quedaron en el embudo."""

    prospecto_id: str
    oportunidad_id: str


class LlevarAlEmbudo:
    """Crea prospecto y oportunidad «identificado» desde una externa: el clic humano (ADR 0003)."""

    def __init__(self, repo: RepoOportunidadesExternas, embudo: GestionarEmbudo) -> None:
        self._repo = repo
        self._embudo = embudo
        # Dos clics seguidos no deben crear dos prospectos: la revisión y la marca van juntas.
        self._candado = threading.Lock()

    def ejecutar(self, clave: str) -> OportunidadLlevada:
        """Lanza `OportunidadExternaNoEncontradaError` (404) o `...YaEnEmbudoError` (409)."""
        with self._candado:
            puntuada = self._repo.obtener(clave)
            self._verificar_que_no_este(puntuada)
            externa = puntuada.oportunidad
            prospecto = self._embudo.registrar_prospecto(
                DatosProspecto(
                    empresa=externa.comprador[:LARGO_EMPRESA],
                    canal=CANAL_POR_FUENTE.get(externa.fuente, Canal.GETONBOARD),
                    rubro=RUBRO_SECTOR_PUBLICO if externa.fuente == FUENTE_MERCADO_PUBLICO else "",
                    pais="Chile" if externa.fuente == FUENTE_MERCADO_PUBLICO else "",
                    notas=_nota_de_origen(externa),
                )
            )
            try:
                abierta = self._embudo.abrir_oportunidad(
                    prospecto.id, externa.titulo[:LARGO_TITULO], _monto_usd(externa)
                )
            except ApplyOpsError:
                # Sin esto quedaría un prospecto huérfano que la persona nunca pidió.
                self._embudo.borrar_prospecto(prospecto.id)
                raise
            self._repo.marcar_en_embudo(clave, abierta.oportunidad.id)
        logger.info(
            "Oportunidad externa llevada al embudo",
            extra={"clave": clave, "oportunidad_id": abierta.oportunidad.id},
        )
        return OportunidadLlevada(prospecto.id, abierta.oportunidad.id)

    def _verificar_que_no_este(self, puntuada: OportunidadPuntuada) -> None:
        """409 si ya está. Un vínculo roto (la oportunidad del embudo se borró) no bloquea."""
        id_previo = puntuada.oportunidad_embudo_id
        if id_previo is None:
            return
        try:
            self._embudo.obtener(id_previo)
        except OportunidadNoEncontradaError:
            self._repo.marcar_en_embudo(puntuada.oportunidad.clave, None)
            return
        raise OportunidadExternaYaEnEmbudoError(puntuada.oportunidad.clave, id_previo)


def _monto_usd(externa: OportunidadExterna) -> int | None:
    """Monto estimado del embudo (USD): solo de una licitación en USD; nada se convierte."""
    if externa.fuente != FUENTE_MERCADO_PUBLICO or externa.monto is None:
        return None
    return round(externa.monto) if (externa.moneda or "").upper() == "USD" else None


def _nota_de_origen(externa: OportunidadExterna) -> str:
    """Nota del prospecto: de dónde salió y los datos tal cual, para no volver a la fuente."""
    lineas = [
        f"Origen: {externa.fuente}, código {externa.id_externo}",
        f"URL: {externa.url}",
    ]
    if externa.unidad:
        lineas.append(f"Unidad compradora: {externa.unidad}")
    if externa.monto is not None:
        # `:g` pasaría a notación científica desde el millón: se corta el cero final a mano.
        monto = f"{externa.monto:.2f}".rstrip("0").rstrip(".")
        lineas.append(f"Monto estimado: {externa.moneda or '?'} {monto} (sin convertir)")
    if externa.cierra_en is not None:
        lineas.append(f"Cierre: {externa.cierra_en.isoformat(timespec='minutes')}")
    return "\n".join(lineas)
