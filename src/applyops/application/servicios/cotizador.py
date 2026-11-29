"""Caso de uso: cotizar, guardar la cotización en una oportunidad y redactar la propuesta.

La propuesta sale en Markdown para que la persona la revise, la ajuste y la
envíe ella (ADR 0003: ApplyOps no envía nada). Guardar una cotización fija el
monto estimado de la oportunidad en el total del desarrollo.

La oportunidad guarda la SELECCIÓN, no los montos: al verla de nuevo se
recalcula con el catálogo vigente. Si cambias precios, las cotizaciones viejas
se ven con los precios nuevos (la propuesta ya enviada es la que vale).

Refactor: Nicolás Cano Leal / Fecha: 2026-11-29
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import datetime

from applyops.application.servicios.embudo import OportunidadConProspecto
from applyops.domain.errores import CotizacionNoGuardadaError
from applyops.domain.servicios.cotizacion import Catalogo, Cotizacion, SeleccionCotizacion, cotizar
from applyops.domain.servicios.puertos import RepoEmbudo


def _miles(n: int) -> str:
    return f"{n:,}".replace(",", ".")


def redactar_propuesta(
    c: Cotizacion,
    empresa: str,
    titulo: str,
    fecha: datetime,
    tarifa_hora_usd: int,
    moneda: str = "USD",
) -> str:
    """Borrador de propuesta en Markdown, listo para revisar y enviar a mano."""
    p = c.paquete
    partes = [
        f"# Propuesta: {titulo}",
        "",
        f"**Cliente:** {empresa}  ",
        f"**Fecha:** {fecha:%Y-%m-%d}  ",
        "**Validez:** 15 días",
        "",
        "## Qué incluye",
        "",
        f"Paquete **{p.nombre}**, plazo estimado de {p.semanas} semanas:",
        "",
        *[f"- {item}" for item in p.incluye],
        *[f"- {linea.concepto.removeprefix('Extra: ')}" for linea in c.lineas[1:]],
        "- App desplegada en un VPS con dominio, HTTPS, respaldos y monitoreo",
        "",
        "## Inversión",
        "",
        f"| Concepto | {moneda} |",
        "| --- | ---: |",
        *[f"| {linea.concepto} | {_miles(linea.monto_usd)} |" for linea in c.lineas],
    ]
    if c.descuento_usd:
        partes.append(f"| Descuento ({c.seleccion.descuento_pct} %) | −{_miles(c.descuento_usd)} |")
    partes += [
        f"| **Total desarrollo** | **{_miles(c.total_desarrollo_usd)}** |",
        "",
        "## Forma de pago",
        "",
        *[f"- {h.nombre}: {h.porcentaje} % ({moneda} {_miles(h.monto_usd)})" for h in c.hitos],
        "",
        "El código específico del proyecto se entrega al completar el pago. La plantilla base y las"
        " librerías propias se licencian de forma perpetua y no exclusiva.",
    ]
    if c.plan:
        partes += [
            "",
            f"## Mantención mensual: plan {c.plan.nombre}",
            "",
            f"{moneda} {_miles(c.plan.precio_mensual_usd)} al mes, permanencia mínima de 3 meses:",
            "",
            *[f"- {item}" for item in c.plan.incluye],
        ]
    partes += [
        "",
        "## Fuera de alcance",
        "",
        "Diseño de marca, contenido y fotos, apps nativas en tiendas, soporte 24/7 y licencias de"
        f" terceros. Los cambios fuera de alcance se cotizan aparte a {moneda} {tarifa_hora_usd}"
        " por hora.",
        "",
    ]
    return "\n".join(partes)


class Cotizador:
    def __init__(self, catalogo: Catalogo, repo: RepoEmbudo, reloj: Callable[[], datetime]) -> None:
        self._catalogo = catalogo
        self._repo = repo
        self._reloj = reloj

    @property
    def catalogo(self) -> Catalogo:
        return self._catalogo

    def simular(self, seleccion: SeleccionCotizacion) -> Cotizacion:
        """Lanza `CotizacionInvalidaError` si una clave no está en el catálogo."""
        return cotizar(self._catalogo, seleccion)

    def guardar(
        self, oportunidad_id: str, seleccion: SeleccionCotizacion
    ) -> tuple[OportunidadConProspecto, Cotizacion]:
        """Guarda la selección en la oportunidad y fija su monto estimado en el total."""
        cotizacion = cotizar(self._catalogo, seleccion)
        actual = self._repo.obtener_oportunidad(oportunidad_id)
        nueva = replace(
            actual,
            seleccion=seleccion,
            monto_estimado_usd=cotizacion.total_desarrollo_usd,
            actualizada_en=self._reloj(),
        )
        self._repo.guardar_oportunidad(nueva)
        prospecto = self._repo.obtener_prospecto(nueva.prospecto_id)
        return OportunidadConProspecto(nueva, prospecto), cotizacion

    def de_oportunidad(self, oportunidad_id: str) -> Cotizacion:
        """Recalcula la cotización guardada. `CotizacionNoGuardadaError` si no hay."""
        oportunidad = self._repo.obtener_oportunidad(oportunidad_id)
        if oportunidad.seleccion is None:
            raise CotizacionNoGuardadaError(oportunidad_id)
        return cotizar(self._catalogo, oportunidad.seleccion)

    def propuesta(self, oportunidad_id: str) -> str:
        cotizacion = self.de_oportunidad(oportunidad_id)
        oportunidad = self._repo.obtener_oportunidad(oportunidad_id)
        prospecto = self._repo.obtener_prospecto(oportunidad.prospecto_id)
        return redactar_propuesta(
            cotizacion, prospecto.empresa, oportunidad.titulo, self._reloj(),
            self._catalogo.tarifa_hora_usd, self._catalogo.moneda,
        )  # fmt: skip
