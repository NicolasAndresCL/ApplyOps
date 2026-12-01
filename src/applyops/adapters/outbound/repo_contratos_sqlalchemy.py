"""Repositorio de contratos de mantención sobre SQLAlchemy: implementa `RepoContratos`.

El historial de eventos y los registros de horas viven como JSON en la fila del contrato
(pocos por contrato, siempre se leen juntos). Las fechas efectivas son `date` y se
serializan ISO dentro del JSON; los instantes (`creado_en`, `actualizado_en`) se
normalizan a UTC al leer porque SQLite los devuelve sin zona. Borrar los contratos de un
prospecto es un `DELETE` explícito por `prospecto_id`: no depende de claves foráneas.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-01
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session, sessionmaker

from applyops.adapters.outbound.modelos_sqlalchemy import ContratoFila
from applyops.domain.errores import ContratoNoEncontradoError
from applyops.domain.servicios.contratos import (
    Contrato,
    EstadoContrato,
    EventoContrato,
    RegistroHoras,
    TipoEvento,
)


class RepoContratosSqlAlchemy:
    def __init__(self, sesiones: sessionmaker[Session]) -> None:
        self._sesiones = sesiones

    def guardar(self, contrato: Contrato) -> None:
        with self._sesiones.begin() as sesion:
            fila = sesion.get(ContratoFila, contrato.id) or ContratoFila(id=contrato.id)
            fila.oportunidad_id = contrato.oportunidad_id
            fila.prospecto_id = contrato.prospecto_id
            fila.empresa = contrato.empresa
            fila.plan_clave = contrato.plan_clave
            fila.plan_nombre = contrato.plan_nombre
            fila.precio_mensual_usd = contrato.precio_mensual_usd
            fila.horas_mes = contrato.horas_mes
            fila.inicio = contrato.inicio
            fila.fin = contrato.fin
            fila.estado = contrato.estado.value
            fila.motivo_termino = contrato.motivo_termino
            fila.historial = [_evento_a_json(e) for e in contrato.historial]
            fila.horas = [_horas_a_json(r) for r in contrato.horas]
            fila.creado_en = contrato.creado_en
            fila.actualizado_en = contrato.actualizado_en
            sesion.add(fila)

    def obtener(self, id: str) -> Contrato:
        with self._sesiones() as sesion:
            fila = sesion.get(ContratoFila, id)
            if fila is None:
                raise ContratoNoEncontradoError(id)
            return _contrato(fila)

    def listar(self, estado: EstadoContrato | None = None) -> list[Contrato]:
        consulta = select(ContratoFila)
        if estado is not None:
            consulta = consulta.where(ContratoFila.estado == estado.value)
        consulta = consulta.order_by(ContratoFila.actualizado_en.desc(), ContratoFila.id)
        with self._sesiones() as sesion:
            return [_contrato(f) for f in sesion.scalars(consulta)]

    def de_oportunidad(self, oportunidad_id: str) -> list[Contrato]:
        consulta = (
            select(ContratoFila)
            .where(ContratoFila.oportunidad_id == oportunidad_id)
            .order_by(ContratoFila.creado_en.desc(), ContratoFila.id)
        )
        with self._sesiones() as sesion:
            return [_contrato(f) for f in sesion.scalars(consulta)]

    def borrar_de_prospecto(self, prospecto_id: str) -> int:
        with self._sesiones.begin() as sesion:
            filas = list(
                sesion.scalars(
                    select(ContratoFila).where(ContratoFila.prospecto_id == prospecto_id)
                )
            )
            sesion.execute(delete(ContratoFila).where(ContratoFila.prospecto_id == prospecto_id))
            return len(filas)


def _utc(fecha: datetime) -> datetime:
    # SQLite devuelve fechas sin zona aunque se guarden con ella; todas se guardan en UTC.
    return fecha if fecha.tzinfo else fecha.replace(tzinfo=UTC)


def _evento_a_json(e: EventoContrato) -> dict[str, Any]:
    return {
        "fecha": e.fecha.isoformat(),
        "tipo": e.tipo.value,
        "estado_resultante": e.estado_resultante.value,
        "precio_mensual_usd": e.precio_mensual_usd,
        "plan_clave": e.plan_clave,
        "plan_nombre": e.plan_nombre,
        "horas_mes": e.horas_mes,
        "nota": e.nota,
    }


def _horas_a_json(r: RegistroHoras) -> dict[str, Any]:
    return {"fecha": r.fecha.isoformat(), "horas": r.horas, "nota": r.nota}


def _contrato(f: ContratoFila) -> Contrato:
    return Contrato(
        id=f.id,
        oportunidad_id=f.oportunidad_id,
        prospecto_id=f.prospecto_id,
        empresa=f.empresa,
        plan_clave=f.plan_clave,
        plan_nombre=f.plan_nombre,
        precio_mensual_usd=f.precio_mensual_usd,
        horas_mes=f.horas_mes,
        inicio=f.inicio,
        creado_en=_utc(f.creado_en),
        actualizado_en=_utc(f.actualizado_en),
        estado=EstadoContrato(f.estado),
        fin=f.fin,
        motivo_termino=f.motivo_termino,
        historial=tuple(
            EventoContrato(
                fecha=date.fromisoformat(e["fecha"]),
                tipo=TipoEvento(e["tipo"]),
                estado_resultante=EstadoContrato(e["estado_resultante"]),
                precio_mensual_usd=e["precio_mensual_usd"],
                plan_clave=e["plan_clave"],
                plan_nombre=e["plan_nombre"],
                horas_mes=e["horas_mes"],
                nota=e.get("nota", ""),
            )
            for e in f.historial
        ),
        horas=tuple(
            RegistroHoras(
                fecha=date.fromisoformat(r["fecha"]), horas=r["horas"], nota=r.get("nota", "")
            )
            for r in f.horas
        ),
    )
