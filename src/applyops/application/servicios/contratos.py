"""Caso de uso: contratos de mantención, MRR, horas y métricas semanales del módulo Servicios.

Registra lo que la persona pactó y trabajó (firmó una mantención, pausó, cambió de plan,
anotó horas); no factura, no cobra ni contacta a nadie (ADR 0003 y 0005). Un contrato
solo nace de una oportunidad en «ganado» y COPIA el plan del catálogo al firmar: cambiar
el catálogo después no mueve los contratos vigentes ni el MRR.

Las fechas efectivas que no se indican son «hoy» en la zona horaria de la persona, no en
UTC (a las 22:00 en Chile ya es mañana en UTC). El reloj, el generador de ids y la zona se
inyectan para que los tests sean deterministas. Cada contrato sale junto con los estados
a los que puede pasar y el resumen de horas del mes en curso (`ContratoConResumen`), para
que la API y la UI no necesiten reloj ni catálogo. La semana de las métricas la define
`domain/semanas.py`, la misma de las postulaciones; la foto de MRR y capacidad es a hoy.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-01
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from zoneinfo import ZoneInfo

from applyops.domain.errores import (
    ContratoDuplicadoError,
    ContratoInvalidoError,
    CotizacionInvalidaError,
    OportunidadNoGanadaError,
)
from applyops.domain.semanas import semana_que_contiene
from applyops.domain.servicios.contratos import (
    MESES_POR_ANIO,
    Contrato,
    EstadoContrato,
    PuntoMrr,
    ResumenHorasMes,
    resumir_horas,
    serie_mrr,
)
from applyops.domain.servicios.cotizacion import Catalogo
from applyops.domain.servicios.embudo import Etapa
from applyops.domain.servicios.metricas import MetricasSemana, medir_semana
from applyops.domain.servicios.puertos import RepoContratos, RepoEmbudo

logger = logging.getLogger(__name__)

LARGO_ID = 16
ZONA_DEFECTO = "America/Santiago"
MESES_SERIE_DEFECTO = 12
# Orden en que se ofrecen los destinos: el del enum (activo, pausado, terminado).
ORDEN_ESTADOS: tuple[EstadoContrato, ...] = tuple(EstadoContrato)


def _id_aleatorio() -> str:
    return uuid.uuid4().hex[:LARGO_ID]


@dataclass(frozen=True, slots=True)
class ContratoConResumen:
    """Lo que muestra la API: el contrato, sus destinos posibles y las horas del mes en curso."""

    contrato: Contrato
    siguientes: tuple[EstadoContrato, ...]
    resumen_horas: ResumenHorasMes


class GestionarContratos:
    """Alta de contratos desde una oportunidad ganada, cambios de estado y plan, horas, métricas."""

    def __init__(
        self,
        repo_contratos: RepoContratos,
        repo_embudo: RepoEmbudo,
        catalogo: Catalogo,
        reloj: Callable[[], datetime],
        generar_id: Callable[[], str] = _id_aleatorio,
        zona: ZoneInfo | None = None,
    ) -> None:
        self._repo = repo_contratos
        self._embudo = repo_embudo
        self._catalogo = catalogo
        self._reloj = reloj
        self._generar_id = generar_id
        self._zona = zona if zona is not None else ZoneInfo(ZONA_DEFECTO)

    def _hoy(self) -> date:
        return self._reloj().astimezone(self._zona).date()

    def _vista(self, contrato: Contrato) -> ContratoConResumen:
        hoy = self._hoy()
        return ContratoConResumen(
            contrato=contrato,
            siguientes=tuple(e for e in ORDEN_ESTADOS if e in contrato.siguientes),
            resumen_horas=resumir_horas(
                contrato, hoy.year, hoy.month, self._catalogo.tarifa_minima_usd
            ),
        )

    def abrir(
        self, oportunidad_id: str, plan_clave: str | None = None, inicio: date | None = None
    ) -> ContratoConResumen:
        """Firma la mantención de una oportunidad ganada, copiando el plan del catálogo.

        Sin `plan_clave` usa el de la cotización guardada de la oportunidad. Lanza
        `OportunidadNoGanadaError` (409) si no está en «ganado», `ContratoDuplicadoError` (409)
        si ya tiene un contrato sin terminar y `CotizacionInvalidaError` (422) si no hay plan
        que usar o no existe en el catálogo.
        """
        oportunidad = self._embudo.obtener_oportunidad(oportunidad_id)
        if oportunidad.etapa is not Etapa.GANADO:
            raise OportunidadNoGanadaError(oportunidad_id, oportunidad.etapa.value)
        if any(not c.terminado for c in self._repo.de_oportunidad(oportunidad_id)):
            raise ContratoDuplicadoError(oportunidad_id)
        clave = plan_clave or (oportunidad.seleccion.plan if oportunidad.seleccion else None)
        if not clave:
            raise CotizacionInvalidaError(
                "La oportunidad no tiene un plan de mantención en su cotización: elige uno"
            )
        plan = self._catalogo.buscar_plan(clave)
        prospecto = self._embudo.obtener_prospecto(oportunidad.prospecto_id)
        ahora = self._reloj()
        contrato = Contrato.firmar(
            id=self._generar_id(),
            oportunidad_id=oportunidad.id,
            prospecto_id=prospecto.id,
            empresa=prospecto.empresa,
            plan=plan,
            inicio=inicio if inicio is not None else self._hoy(),
            momento=ahora,
        )
        self._repo.guardar(contrato)
        logger.info(
            "Contrato abierto",
            extra={
                "contrato_id": contrato.id,
                "oportunidad_id": oportunidad.id,
                "plan": plan.clave,
                "precio_mensual_usd": plan.precio_mensual_usd,
            },
        )
        return self._vista(contrato)

    def _cambiar_estado(
        self, id: str, destino: EstadoContrato, cambio: Callable[[Contrato], Contrato]
    ) -> ContratoConResumen:
        actual = self._repo.obtener(id)
        nuevo = cambio(actual)
        self._repo.guardar(nuevo)
        logger.info(
            "Contrato cambió de estado",
            extra={"contrato_id": id, "desde": actual.estado.value, "hacia": destino.value},
        )
        return self._vista(nuevo)

    def pausar(self, id: str, fecha: date | None = None, nota: str = "") -> ContratoConResumen:
        """Lanza `TransicionInvalidaError` si no está activo y `ContratoInvalidoError` si la
        fecha es anterior al último evento."""
        return self._cambiar_estado(
            id,
            EstadoContrato.PAUSADO,
            lambda c: c.pausar(fecha or self._hoy(), self._reloj(), nota),
        )

    def reanudar(self, id: str, fecha: date | None = None, nota: str = "") -> ContratoConResumen:
        return self._cambiar_estado(
            id,
            EstadoContrato.ACTIVO,
            lambda c: c.reanudar(fecha or self._hoy(), self._reloj(), nota),
        )

    def terminar(self, id: str, motivo: str, fecha: date | None = None) -> ContratoConResumen:
        """El motivo es obligatorio: sin él no se aprende por qué se cae un cliente."""
        return self._cambiar_estado(
            id,
            EstadoContrato.TERMINADO,
            lambda c: c.terminar(fecha or self._hoy(), self._reloj(), motivo),
        )

    def mover(
        self,
        id: str,
        destino: EstadoContrato,
        fecha: date | None = None,
        motivo: str | None = None,
        nota: str = "",
    ) -> ContratoConResumen:
        """Despacha al paso que lleva a `destino` (activo = reanudar). La API usa solo este."""
        if destino is EstadoContrato.PAUSADO:
            return self.pausar(id, fecha, nota)
        if destino is EstadoContrato.TERMINADO:
            return self.terminar(id, motivo or "", fecha)
        return self.reanudar(id, fecha, nota)

    def cambiar_plan(
        self, id: str, plan_clave: str, fecha: date | None = None, nota: str = ""
    ) -> ContratoConResumen:
        """Upgrade o downgrade desde `fecha`. `CotizacionInvalidaError` si el plan no existe."""
        plan = self._catalogo.buscar_plan(plan_clave)
        actual = self._repo.obtener(id)
        nuevo = actual.cambiar_plan(plan, fecha or self._hoy(), self._reloj(), nota)
        self._repo.guardar(nuevo)
        logger.info(
            "Contrato cambió de plan",
            extra={
                "contrato_id": id,
                "desde": actual.plan_clave,
                "hacia": plan.clave,
                "precio_mensual_usd": plan.precio_mensual_usd,
            },
        )
        return self._vista(nuevo)

    def registrar_horas(
        self, id: str, horas: float, fecha: date | None = None, nota: str = ""
    ) -> ContratoConResumen:
        actual = self._repo.obtener(id)
        nuevo = actual.registrar_horas(fecha or self._hoy(), horas, nota, self._reloj())
        self._repo.guardar(nuevo)
        return self._vista(nuevo)

    def obtener(self, id: str) -> ContratoConResumen:
        return self._vista(self._repo.obtener(id))

    def listar(self, estado: EstadoContrato | None = None) -> list[ContratoConResumen]:
        return [self._vista(c) for c in self._repo.listar(estado)]

    def de_oportunidad(self, oportunidad_id: str) -> list[ContratoConResumen]:
        """Los contratos de una oportunidad (el detalle decide si ofrece abrir uno o verlo)."""
        return [self._vista(c) for c in self._repo.de_oportunidad(oportunidad_id)]

    def resumen_horas(self, id: str, anio: int, mes: int) -> ResumenHorasMes:
        """Horas de un mes cualquiera contra el plan que regía entonces."""
        if not 1 <= mes <= MESES_POR_ANIO:
            raise ContratoInvalidoError(f"El mes va de 1 a {MESES_POR_ANIO}, no {mes}")
        return resumir_horas(self._repo.obtener(id), anio, mes, self._catalogo.tarifa_minima_usd)

    def serie_mrr(self, meses: int = MESES_SERIE_DEFECTO) -> list[PuntoMrr]:
        """MRR al cierre de cada uno de los últimos `meses` meses; el último, medido hoy."""
        hoy = self._hoy()
        indice = hoy.year * MESES_POR_ANIO + hoy.month - 1 - (meses - 1)
        desde = date(indice // MESES_POR_ANIO, indice % MESES_POR_ANIO + 1, 1)
        return serie_mrr(self._repo.listar(), desde, hoy)

    def metricas_semana(self, referencia: date | None = None) -> MetricasSemana:
        """Métricas de la semana (lunes a lunes en la zona) que contiene `referencia`.

        Sin `referencia`, la de hoy. Los eventos son los de esa semana; la foto de MRR,
        clientes, capacidad y horas es siempre a HOY, no al cierre de la semana pedida.
        """
        hoy = self._hoy()
        inicio, fin = semana_que_contiene(referencia if referencia is not None else hoy, self._zona)
        return medir_semana(
            self._embudo.listar_oportunidades(),
            self._repo.listar(),
            inicio,
            fin,
            hoy,
            self._catalogo.tarifa_minima_usd,
        )
