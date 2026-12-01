"""Métricas semanales del módulo Servicios: esfuerzo comercial, ventas y mantención.

`medir_semana` es pura y cuenta por EVENTOS del historial dentro de [inicio, fin), no
por el estado actual (igual que el resumen de postulaciones): un contacto hecho el
martes cuenta en esa semana aunque hoy la oportunidad ya esté ganada. Mide los contactos
contra la meta de 25 por semana (ADR 0003), más reuniones, propuestas, ganadas,
perdidas, desarrollo facturado, altas y bajas de contratos.

Las altas y bajas de contrato tienen fecha (`date`), no instante. `inicio` y `fin` traen
zona horaria (la de la persona, ver `domain/semanas.py`), así que `inicio.date()` y
`fin.date()` son los días LOCALES del lunes de apertura y del lunes siguiente, y el
evento cuenta si `inicio.date() <= fecha < fin.date()`: la misma regla de intervalo
semiabierto que los eventos con hora. Por eso `inicio` y `fin` deben llevar zona.

Además da una foto a `hoy`: MRR, clientes en mantención, metas, avisos de capacidad y los
contratos con horas excedidas o con tarifa efectiva bajo el mínimo.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-01
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime

from applyops.domain.servicios.contratos import (
    META_CLIENTES_MANTENCION,
    META_CONTACTOS_SEMANA,
    META_MRR_USD,
    Contrato,
    EstadoContrato,
    TipoEvento,
    avisos_capacidad,
    estado_en,
    mrr_en,
    resumir_horas,
)
from applyops.domain.servicios.embudo import Etapa, Oportunidad


@dataclass(frozen=True, slots=True)
class ContratoSenalado:
    """Un contrato que merece atención en el panel (horas excedidas o bajo el mínimo)."""

    contrato_id: str
    empresa: str


@dataclass(frozen=True, slots=True)
class MetricasSemana:
    """Lo ocurrido en [inicio, fin) y la foto a `hoy`, contra las metas del plan de negocio."""

    inicio: datetime
    fin: datetime
    contactos: int
    reuniones: int
    propuestas: int
    ganadas: int
    perdidas: int
    facturado_desarrollo_usd: int
    altas: int
    bajas: int
    mrr_usd: int
    clientes_mantencion: int
    meta_mrr_usd: int
    meta_clientes_mantencion: int
    meta_contactos_semana: int
    en_meta_contactos: bool
    avisos_capacidad: tuple[str, ...]
    contratos_horas_excedidas: tuple[ContratoSenalado, ...]
    contratos_bajo_minimo: tuple[ContratoSenalado, ...]


def _llegadas(
    oportunidades: Iterable[Oportunidad], inicio: datetime, fin: datetime
) -> list[tuple[Oportunidad, Etapa]]:
    """(oportunidad, etapa a la que llegó) por cada cambio de etapa dentro de [inicio, fin)."""
    return [(o, c.hacia) for o in oportunidades for c in o.historial if inicio <= c.momento < fin]


def _eventos_de_contrato(
    contratos: Iterable[Contrato], tipo: TipoEvento, desde: date, hasta: date
) -> int:
    return sum(
        1 for c in contratos for e in c.historial if e.tipo is tipo and desde <= e.fecha < hasta
    )


def medir_semana(
    oportunidades: Iterable[Oportunidad],
    contratos: Iterable[Contrato],
    inicio: datetime,
    fin: datetime,
    hoy: date,
    tarifa_minima_usd: float,
) -> MetricasSemana:
    """Cuenta por eventos en [inicio, fin) y fotografía el estado de los contratos a `hoy`."""
    lista_contratos = list(contratos)
    llegadas = _llegadas(oportunidades, inicio, fin)

    def contar(etapa: Etapa) -> int:
        return sum(1 for _, hacia in llegadas if hacia is etapa)

    contactos = contar(Etapa.CONTACTADO)
    # Una oportunidad sin monto cuenta 0: ganar sin cotizar no inventa facturación.
    facturado = sum(o.monto_estimado_usd or 0 for o, hacia in llegadas if hacia is Etapa.GANADO)

    activos = [
        c
        for c in lista_contratos
        if (m := estado_en(c, hoy)) is not None and m[0] is EstadoContrato.ACTIVO
    ]
    vigentes = [
        c
        for c in lista_contratos
        if (m := estado_en(c, hoy)) is not None and m[0] is not EstadoContrato.TERMINADO
    ]
    resumenes = [(c, resumir_horas(c, hoy.year, hoy.month, tarifa_minima_usd)) for c in vigentes]
    return MetricasSemana(
        inicio=inicio,
        fin=fin,
        contactos=contactos,
        reuniones=contar(Etapa.REUNION),
        propuestas=contar(Etapa.PROPUESTA),
        ganadas=contar(Etapa.GANADO),
        perdidas=contar(Etapa.PERDIDO),
        facturado_desarrollo_usd=facturado,
        altas=_eventos_de_contrato(lista_contratos, TipoEvento.ALTA, inicio.date(), fin.date()),
        bajas=_eventos_de_contrato(lista_contratos, TipoEvento.TERMINO, inicio.date(), fin.date()),
        mrr_usd=mrr_en(lista_contratos, hoy),
        clientes_mantencion=len(activos),
        meta_mrr_usd=META_MRR_USD,
        meta_clientes_mantencion=META_CLIENTES_MANTENCION,
        meta_contactos_semana=META_CONTACTOS_SEMANA,
        en_meta_contactos=contactos >= META_CONTACTOS_SEMANA,
        avisos_capacidad=tuple(avisos_capacidad(lista_contratos, hoy)),
        contratos_horas_excedidas=tuple(
            ContratoSenalado(c.id, c.empresa) for c, r in resumenes if r.excedidas
        ),
        contratos_bajo_minimo=tuple(
            ContratoSenalado(c.id, c.empresa) for c, r in resumenes if r.bajo_minimo
        ),
    )
