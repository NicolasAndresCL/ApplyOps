"""Cotizador: catálogo de paquetes, extras y planes de mantención, y `cotizar()` puro.

`cotizar(catalogo, seleccion)` es determinista, como el scoring (ADR 0002): la
misma selección con el mismo catálogo da siempre la misma cotización, con cada
línea explicada. Además de los montos calcula las horas estimadas y la tarifa
efectiva en el peor caso (total / horas máximas), y avisa si queda bajo la
tarifa mínima: un proyecto que paga menos que eso no conviene tomarlo.

Refactor: Nicolás Cano Leal / Fecha: 2026-11-29
"""

from __future__ import annotations

from dataclasses import dataclass

from applyops.domain.errores import CotizacionInvalidaError

MESES_ANIO = 12
DESCUENTO_MAXIMO_PCT = 30


@dataclass(frozen=True, slots=True)
class Paquete:
    clave: str
    nombre: str
    precio_usd: int
    horas_min: int
    horas_max: int
    semanas: str
    incluye: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.precio_usd <= 0 or not 0 < self.horas_min <= self.horas_max:
            raise CotizacionInvalidaError(f"Paquete {self.clave!r}: precio u horas inválidos")


@dataclass(frozen=True, slots=True)
class Extra:
    clave: str
    nombre: str
    precio_usd: int
    horas: int


@dataclass(frozen=True, slots=True)
class PlanMantencion:
    clave: str
    nombre: str
    precio_mensual_usd: int
    horas_mes: float
    incluye: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Hito:
    nombre: str
    porcentaje: int


@dataclass(frozen=True, slots=True)
class Catalogo:
    paquetes: tuple[Paquete, ...]
    extras: tuple[Extra, ...]
    planes: tuple[PlanMantencion, ...]
    hitos: tuple[Hito, ...]
    tarifa_hora_usd: int
    tarifa_minima_usd: int
    moneda: str = "USD"

    def __post_init__(self) -> None:
        if not self.paquetes:
            raise CotizacionInvalidaError("El catálogo necesita al menos un paquete")
        if sum(h.porcentaje for h in self.hitos) != 100:
            raise CotizacionInvalidaError("Los hitos de pago deben sumar 100 %")
        for grupo in (self.paquetes, self.extras, self.planes):
            claves = [x.clave for x in grupo]
            if len(claves) != len(set(claves)):
                raise CotizacionInvalidaError(f"Claves repetidas en el catálogo: {claves}")

    def buscar_paquete(self, clave: str) -> Paquete:
        return _buscar(self.paquetes, clave, "paquete")

    def buscar_extra(self, clave: str) -> Extra:
        return _buscar(self.extras, clave, "extra")

    def buscar_plan(self, clave: str) -> PlanMantencion:
        return _buscar(self.planes, clave, "plan de mantención")


@dataclass(frozen=True, slots=True)
class SeleccionCotizacion:
    """Lo que se elige para un cliente. Los extras pueden repetirse (dos integraciones)."""

    paquete: str
    extras: tuple[str, ...] = ()
    plan: str | None = None
    descuento_pct: int = 0

    def __post_init__(self) -> None:
        if not 0 <= self.descuento_pct <= DESCUENTO_MAXIMO_PCT:
            raise CotizacionInvalidaError(
                f"El descuento va de 0 a {DESCUENTO_MAXIMO_PCT} %, no {self.descuento_pct} %"
            )


@dataclass(frozen=True, slots=True)
class Linea:
    concepto: str
    monto_usd: int
    horas: int


@dataclass(frozen=True, slots=True)
class CuotaHito:
    nombre: str
    porcentaje: int
    monto_usd: int


@dataclass(frozen=True, slots=True)
class Cotizacion:
    seleccion: SeleccionCotizacion
    paquete: Paquete
    lineas: tuple[Linea, ...]
    subtotal_usd: int
    descuento_usd: int
    total_desarrollo_usd: int
    hitos: tuple[CuotaHito, ...]
    horas_min: int
    horas_max: int
    tarifa_efectiva_usd: float
    plan: PlanMantencion | None
    advertencias: tuple[str, ...]

    @property
    def mensual_usd(self) -> int:
        return self.plan.precio_mensual_usd if self.plan else 0

    @property
    def primer_anio_usd(self) -> int:
        """Desarrollo más 12 meses de mantención: lo que vale el cliente el primer año."""
        return self.total_desarrollo_usd + MESES_ANIO * self.mensual_usd


def cotizar(catalogo: Catalogo, seleccion: SeleccionCotizacion) -> Cotizacion:
    """Cotización explicada. Lanza `CotizacionInvalidaError` si una clave no existe."""
    paquete = catalogo.buscar_paquete(seleccion.paquete)
    extras = [catalogo.buscar_extra(c) for c in seleccion.extras]
    plan = catalogo.buscar_plan(seleccion.plan) if seleccion.plan else None

    lineas = [Linea(f"Paquete {paquete.nombre}", paquete.precio_usd, paquete.horas_max)]
    lineas += [Linea(f"Extra: {e.nombre}", e.precio_usd, e.horas) for e in extras]
    subtotal = sum(linea.monto_usd for linea in lineas)
    descuento = round(subtotal * seleccion.descuento_pct / 100)
    total = subtotal - descuento
    horas_extras = sum(e.horas for e in extras)
    horas_min = paquete.horas_min + horas_extras
    horas_max = paquete.horas_max + horas_extras
    tarifa = round(total / horas_max, 1)

    advertencias: list[str] = []
    minima = catalogo.tarifa_minima_usd
    if tarifa < minima:
        advertencias.append(
            f"Tarifa efectiva USD {tarifa:g}/h bajo el mínimo de USD {minima}/h:"
            " baja el descuento, quita alcance o sube el precio."
        )
    if plan is None:
        advertencias.append("Sin plan de mantención: el cliente queda sin respaldos ni monitoreo.")

    return Cotizacion(
        seleccion=seleccion,
        paquete=paquete,
        lineas=tuple(lineas),
        subtotal_usd=subtotal,
        descuento_usd=descuento,
        total_desarrollo_usd=total,
        hitos=_repartir(total, catalogo.hitos),
        horas_min=horas_min,
        horas_max=horas_max,
        tarifa_efectiva_usd=tarifa,
        plan=plan,
        advertencias=tuple(advertencias),
    )


def _repartir(total: int, hitos: tuple[Hito, ...]) -> tuple[CuotaHito, ...]:
    """Cuotas por hito; la última absorbe el redondeo para que sumen exactamente el total."""
    cuotas: list[CuotaHito] = []
    acumulado = 0
    for i, hito in enumerate(hitos):
        monto = total - acumulado if i == len(hitos) - 1 else round(total * hito.porcentaje / 100)
        acumulado += monto
        cuotas.append(CuotaHito(hito.nombre, hito.porcentaje, monto))
    return tuple(cuotas)


def _buscar[T: (Paquete, Extra, PlanMantencion)](grupo: tuple[T, ...], clave: str, tipo: str) -> T:
    for item in grupo:
        if item.clave == clave:
            return item
    disponibles = ", ".join(x.clave for x in grupo)
    raise CotizacionInvalidaError(f"No existe el {tipo} {clave!r} (hay: {disponibles})")
