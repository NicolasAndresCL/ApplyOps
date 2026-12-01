"""Contratos de mantención del módulo Servicios: estados, historial, MRR, horas y capacidad.

Un `Contrato` nace de una oportunidad ganada y COPIA el plan del catálogo al firmar
(clave, nombre, precio mensual y horas del mes): subir los precios del catálogo no
mueve los contratos vigentes ni el MRR, al revés que la cotización, que se recalcula.

Estados `activo`, `pausado` y `terminado` según `TRANSICIONES`. Cada cambio queda en
el historial como un `EventoContrato` con su FECHA EFECTIVA (la que manda para el MRR),
el estado resultante y el precio vigente desde ese día. Las fechas efectivas nunca van
hacia atrás, así el historial siempre se puede reproducir y el MRR de un mes pasado no
cambia al editar el contrato de hoy. Corregir un evento mal anotado exige un evento
nuevo, no editar el viejo.

Todo es inmutable y puro (sin reloj ni I/O): las transiciones devuelven copias y las
funciones `estado_en`, `mrr_en`, `serie_mrr`, `resumir_horas` y `avisos_capacidad`
calculan a partir del historial. Convención del borde: un evento rige el día de su
fecha completo, así que un contrato terminado el 31 no cuenta en el MRR del 31.

Las metas y topes salen del plan de negocio y de las ADR 0003 y 0005. Nada de esto
factura, cobra ni contacta a nadie: registra lo que la persona pactó y trabajó.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-01
"""

from __future__ import annotations

import calendar
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import date, datetime
from enum import StrEnum

from applyops.domain.errores import ContratoInvalidoError, TransicionInvalidaError
from applyops.domain.servicios.cotizacion import PlanMantencion


class EstadoContrato(StrEnum):
    ACTIVO = "activo"
    PAUSADO = "pausado"
    TERMINADO = "terminado"


# A dónde puede ir cada estado. Pausar saca al contrato del MRR sin perder al cliente;
# terminar es definitivo y cuenta como baja (churn).
TRANSICIONES: dict[EstadoContrato, frozenset[EstadoContrato]] = {
    EstadoContrato.ACTIVO: frozenset({EstadoContrato.PAUSADO, EstadoContrato.TERMINADO}),
    EstadoContrato.PAUSADO: frozenset({EstadoContrato.ACTIVO, EstadoContrato.TERMINADO}),
    EstadoContrato.TERMINADO: frozenset(),
}

# Estados en que el cliente sigue siendo tuyo: ocupan capacidad aunque el pausado no facture.
ESTADOS_QUE_OCUPAN_CAPACIDAD: frozenset[EstadoContrato] = frozenset(
    {EstadoContrato.ACTIVO, EstadoContrato.PAUSADO}
)

# Un cambio de plan solo tiene sentido mientras el cliente sigue (activo o pausado).
ESTADOS_CON_CAMBIO_DE_PLAN: frozenset[EstadoContrato] = ESTADOS_QUE_OCUPAN_CAPACIDAD

# Nadie trabaja más de 24 h en un día: un registro mayor es un error de tipeo.
HORAS_MAX_REGISTRO = 24
DECIMALES_HORAS = 2
DECIMALES_TARIFA = 1
MESES_POR_ANIO = 12

# Capacidad (plan de negocio): unas 12 h por semana disponibles alcanzan para 4 mantenciones,
# de las cuales a lo más 2 Pro, que son las que más horas consumen y exigen respuesta en 4 h.
# Superarlo es un aviso, no un bloqueo: aceptar más carga es decisión de la persona.
TOPE_MANTENCIONES = 4
TOPE_PRO = 2
PLAN_PRO = "pro"

# Metas del plan de negocio. MRR y clientes: umbral para decidir si el negocio escala.
# Contactos por semana: ADR 0003 (el embudo mide esfuerzo, no resultados prometidos).
META_MRR_USD = 1500
META_CLIENTES_MANTENCION = 3
META_CONTACTOS_SEMANA = 25


class TipoEvento(StrEnum):
    ALTA = "alta"
    PAUSA = "pausa"
    REANUDACION = "reanudacion"
    TERMINO = "termino"
    CAMBIO_PLAN = "cambio_plan"


@dataclass(frozen=True, slots=True)
class EventoContrato:
    """Un cambio del contrato. `fecha` es la EFECTIVA; el precio y las horas rigen desde ese día."""

    fecha: date
    tipo: TipoEvento
    estado_resultante: EstadoContrato
    precio_mensual_usd: int
    plan_clave: str
    plan_nombre: str
    # Horas del plan vigentes tras el evento: el aviso de horas excedidas de un mes pasado
    # se mide contra las horas que regían entonces, no contra las del plan actual.
    horas_mes: float
    nota: str = ""


@dataclass(frozen=True, slots=True)
class RegistroHoras:
    """Horas trabajadas en un día para el contrato."""

    fecha: date
    horas: float
    nota: str = ""


@dataclass(frozen=True, slots=True)
class Contrato:
    """Mantención pactada con un cliente, con la foto del plan y su historial."""

    id: str
    oportunidad_id: str
    prospecto_id: str
    # Foto del nombre del cliente: el contrato sigue legible aunque el prospecto cambie.
    empresa: str
    plan_clave: str
    plan_nombre: str
    # Precio y horas VIGENTES (tras el último cambio de plan).
    precio_mensual_usd: int
    horas_mes: float
    inicio: date
    creado_en: datetime
    actualizado_en: datetime
    # El primero es siempre el alta en `inicio`; las fechas no decrecen.
    historial: tuple[EventoContrato, ...]
    estado: EstadoContrato = EstadoContrato.ACTIVO
    fin: date | None = None
    motivo_termino: str | None = None
    horas: tuple[RegistroHoras, ...] = ()

    def __post_init__(self) -> None:
        if not self.empresa.strip():
            raise ContratoInvalidoError("El contrato necesita el nombre de la empresa")
        if self.precio_mensual_usd <= 0:
            raise ContratoInvalidoError("El precio mensual debe ser mayor que cero")
        if self.horas_mes < 0:
            raise ContratoInvalidoError("Las horas del mes no pueden ser negativas")
        if not self.historial or self.historial[0].tipo is not TipoEvento.ALTA:
            raise ContratoInvalidoError("El historial del contrato debe empezar con el alta")
        if self.historial[0].fecha != self.inicio:
            raise ContratoInvalidoError("El alta debe tener la fecha de inicio del contrato")

    @classmethod
    def firmar(
        cls,
        id: str,
        oportunidad_id: str,
        prospecto_id: str,
        empresa: str,
        plan: PlanMantencion,
        inicio: date,
        momento: datetime,
    ) -> Contrato:
        """Contrato nuevo, activo desde `inicio`, con el plan copiado del catálogo."""
        alta = EventoContrato(
            fecha=inicio,
            tipo=TipoEvento.ALTA,
            estado_resultante=EstadoContrato.ACTIVO,
            precio_mensual_usd=plan.precio_mensual_usd,
            plan_clave=plan.clave,
            plan_nombre=plan.nombre,
            horas_mes=plan.horas_mes,
        )
        return cls(
            id=id,
            oportunidad_id=oportunidad_id,
            prospecto_id=prospecto_id,
            empresa=empresa.strip(),
            plan_clave=plan.clave,
            plan_nombre=plan.nombre,
            precio_mensual_usd=plan.precio_mensual_usd,
            horas_mes=plan.horas_mes,
            inicio=inicio,
            creado_en=momento,
            actualizado_en=momento,
            historial=(alta,),
        )

    @property
    def siguientes(self) -> frozenset[EstadoContrato]:
        """Estados a los que puede pasar ahora."""
        return TRANSICIONES[self.estado]

    @property
    def terminado(self) -> bool:
        return self.estado is EstadoContrato.TERMINADO

    def _validar_fecha(self, fecha: date) -> None:
        ultimo = self.historial[-1].fecha
        if fecha < ultimo:
            raise ContratoInvalidoError(
                f"La fecha efectiva {fecha:%Y-%m-%d} es anterior al último evento "
                f"({ultimo:%Y-%m-%d})"
            )

    def _con_evento(
        self, destino: EstadoContrato, tipo: TipoEvento, fecha: date, momento: datetime, nota: str
    ) -> Contrato:
        if destino not in self.siguientes:
            raise TransicionInvalidaError(self.estado, destino)
        self._validar_fecha(fecha)
        evento = EventoContrato(
            fecha=fecha,
            tipo=tipo,
            estado_resultante=destino,
            precio_mensual_usd=self.precio_mensual_usd,
            plan_clave=self.plan_clave,
            plan_nombre=self.plan_nombre,
            horas_mes=self.horas_mes,
            nota=nota.strip(),
        )
        return replace(
            self,
            estado=destino,
            historial=(*self.historial, evento),
            actualizado_en=momento,
            fin=fecha if destino is EstadoContrato.TERMINADO else None,
        )

    def pausar(self, fecha: date, momento: datetime, nota: str = "") -> Contrato:
        """Copia pausada desde `fecha`: sale del MRR pero el cliente sigue contando."""
        return self._con_evento(EstadoContrato.PAUSADO, TipoEvento.PAUSA, fecha, momento, nota)

    def reanudar(self, fecha: date, momento: datetime, nota: str = "") -> Contrato:
        """Copia activa de nuevo desde `fecha` (solo desde pausado)."""
        return self._con_evento(EstadoContrato.ACTIVO, TipoEvento.REANUDACION, fecha, momento, nota)

    def terminar(self, fecha: date, momento: datetime, motivo: str) -> Contrato:
        """Copia terminada en `fecha`. El motivo es obligatorio: sin él no se aprende del churn."""
        motivo = (motivo or "").strip()
        if EstadoContrato.TERMINADO not in self.siguientes:
            raise TransicionInvalidaError(self.estado, EstadoContrato.TERMINADO)
        if not motivo:
            raise ContratoInvalidoError("Terminar un contrato exige un motivo")
        terminado = self._con_evento(
            EstadoContrato.TERMINADO, TipoEvento.TERMINO, fecha, momento, motivo
        )
        return replace(terminado, motivo_termino=motivo)

    def cambiar_plan(
        self, plan: PlanMantencion, fecha: date, momento: datetime, nota: str = ""
    ) -> Contrato:
        """Copia con otro plan desde `fecha` (upgrade o downgrade); su precio rige desde ahí."""
        if self.estado not in ESTADOS_CON_CAMBIO_DE_PLAN:
            raise TransicionInvalidaError(self.estado, "cambio de plan", "el contrato terminó")
        if plan.clave == self.plan_clave:
            raise ContratoInvalidoError(f"El contrato ya está en el plan {plan.nombre!r}")
        self._validar_fecha(fecha)
        evento = EventoContrato(
            fecha=fecha,
            tipo=TipoEvento.CAMBIO_PLAN,
            estado_resultante=self.estado,
            precio_mensual_usd=plan.precio_mensual_usd,
            plan_clave=plan.clave,
            plan_nombre=plan.nombre,
            horas_mes=plan.horas_mes,
            nota=nota.strip(),
        )
        return replace(
            self,
            plan_clave=plan.clave,
            plan_nombre=plan.nombre,
            precio_mensual_usd=plan.precio_mensual_usd,
            horas_mes=plan.horas_mes,
            historial=(*self.historial, evento),
            actualizado_en=momento,
        )

    def registrar_horas(self, fecha: date, horas: float, nota: str, momento: datetime) -> Contrato:
        """Copia con las horas de un día sumadas. Vale en cualquier estado salvo tras el término."""
        if not 0 < horas <= HORAS_MAX_REGISTRO:
            raise ContratoInvalidoError(
                f"Las horas de un registro van de 0 (sin incluir) a {HORAS_MAX_REGISTRO}"
            )
        if fecha < self.inicio:
            raise ContratoInvalidoError(
                f"No se pueden registrar horas antes del inicio ({self.inicio:%Y-%m-%d})"
            )
        if self.fin is not None and fecha > self.fin:
            raise ContratoInvalidoError(
                f"No se pueden registrar horas después del término ({self.fin:%Y-%m-%d})"
            )
        registro = RegistroHoras(fecha=fecha, horas=horas, nota=nota.strip())
        return replace(self, horas=(*self.horas, registro), actualizado_en=momento)


def _evento_vigente(contrato: Contrato, dia: date) -> EventoContrato | None:
    """El último evento con fecha efectiva <= `dia`; None si el contrato aún no empezaba."""
    vigente: EventoContrato | None = None
    for evento in contrato.historial:
        if evento.fecha <= dia:
            vigente = evento
    return vigente


def estado_en(contrato: Contrato, dia: date) -> tuple[EstadoContrato, int] | None:
    """(estado, precio mensual) del contrato en `dia` inclusive; None si `dia` < inicio."""
    evento = _evento_vigente(contrato, dia)
    return None if evento is None else (evento.estado_resultante, evento.precio_mensual_usd)


def mrr_en(contratos: Iterable[Contrato], dia: date) -> int:
    """MRR del día: suma del precio de los contratos ACTIVOS ese día (pausados y terminados no)."""
    total = 0
    for contrato in contratos:
        medido = estado_en(contrato, dia)
        if medido is not None and medido[0] is EstadoContrato.ACTIVO:
            total += medido[1]
    return total


@dataclass(frozen=True, slots=True)
class PuntoMrr:
    mes: str
    mrr_usd: int


def serie_mrr(contratos: Iterable[Contrato], desde: date, hasta: date) -> list[PuntoMrr]:
    """Un punto por mes calendario de `desde` a `hasta`, medido el último día del mes.

    El mes de `hasta` se mide en `hasta` (el mes en curso aún no cerró). Vacía si `desde` > `hasta`.
    """
    lista = list(contratos)
    puntos: list[PuntoMrr] = []
    anio, mes = desde.year, desde.month
    while (anio, mes) <= (hasta.year, hasta.month):
        ultimo = date(anio, mes, calendar.monthrange(anio, mes)[1])
        medido = min(ultimo, hasta)
        puntos.append(PuntoMrr(mes=f"{anio:04d}-{mes:02d}", mrr_usd=mrr_en(lista, medido)))
        anio, mes = (anio + 1, 1) if mes == MESES_POR_ANIO else (anio, mes + 1)
    return puntos


def horas_del_mes(contrato: Contrato, anio: int, mes: int) -> float:
    """Horas registradas en el mes calendario (sin redondeos binarios: 2 decimales)."""
    total = sum(r.horas for r in contrato.horas if r.fecha.year == anio and r.fecha.month == mes)
    return round(total, DECIMALES_HORAS)


@dataclass(frozen=True, slots=True)
class ResumenHorasMes:
    """Horas del mes contra el plan y lo que rindió la hora (tarifa None = sin horas)."""

    horas_usadas: float
    horas_plan: float
    excedidas: bool
    tarifa_efectiva_usd: float | None
    bajo_minimo: bool


def resumir_horas(
    contrato: Contrato, anio: int, mes: int, tarifa_minima_usd: float
) -> ResumenHorasMes:
    """Horas del mes contra las del plan y tarifa efectiva (precio / horas usadas).

    Usa el precio y las horas del plan vigentes al último día de ese mes (o, si el mes es
    anterior al inicio, los del alta). Sin horas la tarifa es None, no infinita.
    """
    ultimo = date(anio, mes, calendar.monthrange(anio, mes)[1])
    evento = _evento_vigente(contrato, ultimo) or contrato.historial[0]
    usadas = horas_del_mes(contrato, anio, mes)
    tarifa = round(evento.precio_mensual_usd / usadas, DECIMALES_TARIFA) if usadas > 0 else None
    return ResumenHorasMes(
        horas_usadas=usadas,
        horas_plan=evento.horas_mes,
        excedidas=usadas > evento.horas_mes,
        tarifa_efectiva_usd=tarifa,
        bajo_minimo=tarifa is not None and tarifa < tarifa_minima_usd,
    )


def avisos_capacidad(contratos: Iterable[Contrato], dia: date) -> list[str]:
    """Avisos si el 5.º contrato o el 3.er Pro superan la capacidad. No bloquea nada.

    Cuentan los contratos activos y pausados en `dia`: el cliente pausado sigue siendo tuyo.
    """
    vigentes = [
        (contrato, medido)
        for contrato in contratos
        if (medido := estado_en(contrato, dia)) is not None
        and medido[0] in ESTADOS_QUE_OCUPAN_CAPACIDAD
    ]
    avisos: list[str] = []
    if len(vigentes) > TOPE_MANTENCIONES:
        avisos.append(
            f"Hay {len(vigentes)} mantenciones y la capacidad es de {TOPE_MANTENCIONES}: "
            "con más carga las horas no alcanzan."
        )
    pro = sum(1 for contrato, _ in vigentes if _plan_en(contrato, dia) == PLAN_PRO)
    if pro > TOPE_PRO:
        avisos.append(
            f"Hay {pro} planes Pro y el tope es {TOPE_PRO}: exigen respuesta en 4 h y más horas."
        )
    return avisos


def _plan_en(contrato: Contrato, dia: date) -> str:
    evento = _evento_vigente(contrato, dia)
    return contrato.plan_clave if evento is None else evento.plan_clave
