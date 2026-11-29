"""Repositorio del embudo comercial sobre SQLAlchemy: implementa `RepoEmbudo`.

El historial de etapas vive como JSON en la fila de la oportunidad (pocas filas
por oportunidad, siempre se leen juntas). Borrar un prospecto borra primero sus
oportunidades de forma explícita: no depende de que SQLite tenga activadas las
claves foráneas para que la supresión sea real (ADR 0003). La selección de la
última cotización (0.6.0) también va en JSON.

Refactor: Nicolás Cano Leal / Fecha: 2026-11-29
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session, sessionmaker

from applyops.adapters.outbound.modelos_sqlalchemy import OportunidadFila, ProspectoFila
from applyops.domain.errores import OportunidadNoEncontradaError, ProspectoNoEncontradoError
from applyops.domain.servicios.cotizacion import SeleccionCotizacion
from applyops.domain.servicios.embudo import CambioEtapa, Canal, Etapa, Oportunidad, Prospecto


class RepoEmbudoSqlAlchemy:
    def __init__(self, sesiones: sessionmaker[Session]) -> None:
        self._sesiones = sesiones

    def guardar_prospecto(self, prospecto: Prospecto) -> None:
        with self._sesiones.begin() as sesion:
            fila = sesion.get(ProspectoFila, prospecto.id) or ProspectoFila(id=prospecto.id)
            fila.empresa = prospecto.empresa
            fila.canal = prospecto.canal.value
            fila.contacto = prospecto.contacto
            fila.cargo = prospecto.cargo
            fila.rubro = prospecto.rubro
            fila.pais = prospecto.pais
            fila.medio_contacto = prospecto.medio_contacto
            fila.notas = prospecto.notas
            fila.creado_en = prospecto.creado_en
            sesion.add(fila)

    def obtener_prospecto(self, id: str) -> Prospecto:
        with self._sesiones() as sesion:
            fila = sesion.get(ProspectoFila, id)
            if fila is None:
                raise ProspectoNoEncontradoError(id)
            return _prospecto(fila)

    def listar_prospectos(self) -> list[Prospecto]:
        consulta = select(ProspectoFila).order_by(ProspectoFila.creado_en.desc(), ProspectoFila.id)
        with self._sesiones() as sesion:
            return [_prospecto(f) for f in sesion.scalars(consulta)]

    def borrar_prospecto(self, id: str) -> None:
        with self._sesiones.begin() as sesion:
            if sesion.get(ProspectoFila, id) is None:
                raise ProspectoNoEncontradoError(id)
            sesion.execute(delete(OportunidadFila).where(OportunidadFila.prospecto_id == id))
            sesion.execute(delete(ProspectoFila).where(ProspectoFila.id == id))

    def guardar_oportunidad(self, oportunidad: Oportunidad) -> None:
        with self._sesiones.begin() as sesion:
            fila = sesion.get(OportunidadFila, oportunidad.id) or OportunidadFila(id=oportunidad.id)
            fila.prospecto_id = oportunidad.prospecto_id
            fila.titulo = oportunidad.titulo
            fila.etapa = oportunidad.etapa.value
            fila.monto_estimado_usd = oportunidad.monto_estimado_usd
            fila.motivo_perdida = oportunidad.motivo_perdida
            fila.historial = [_cambio_a_json(c) for c in oportunidad.historial]
            s = oportunidad.seleccion
            fila.cotizacion = (
                None
                if s is None
                else {"paquete": s.paquete, "extras": list(s.extras), "plan": s.plan,
                      "descuento_pct": s.descuento_pct}
            )  # fmt: skip
            fila.creada_en = oportunidad.creada_en
            fila.actualizada_en = oportunidad.actualizada_en
            sesion.add(fila)

    def obtener_oportunidad(self, id: str) -> Oportunidad:
        with self._sesiones() as sesion:
            fila = sesion.get(OportunidadFila, id)
            if fila is None:
                raise OportunidadNoEncontradaError(id)
            return _oportunidad(fila)

    def listar_oportunidades(self, etapa: Etapa | None = None) -> list[Oportunidad]:
        consulta = select(OportunidadFila)
        if etapa is not None:
            consulta = consulta.where(OportunidadFila.etapa == etapa.value)
        consulta = consulta.order_by(OportunidadFila.actualizada_en.desc(), OportunidadFila.id)
        with self._sesiones() as sesion:
            return [_oportunidad(f) for f in sesion.scalars(consulta)]


def _utc(fecha: datetime) -> datetime:
    # SQLite devuelve fechas sin zona aunque se guarden con ella; todas se guardan en UTC.
    return fecha if fecha.tzinfo else fecha.replace(tzinfo=UTC)


def _cambio_a_json(c: CambioEtapa) -> dict[str, Any]:
    return {
        "desde": c.desde.value,
        "hacia": c.hacia.value,
        "momento": c.momento.isoformat(),
        "nota": c.nota,
    }


def _prospecto(f: ProspectoFila) -> Prospecto:
    return Prospecto(
        id=f.id,
        empresa=f.empresa,
        canal=Canal(f.canal),
        creado_en=_utc(f.creado_en),
        contacto=f.contacto,
        cargo=f.cargo,
        rubro=f.rubro,
        pais=f.pais,
        medio_contacto=f.medio_contacto,
        notas=f.notas,
    )


def _oportunidad(f: OportunidadFila) -> Oportunidad:
    return Oportunidad(
        id=f.id,
        prospecto_id=f.prospecto_id,
        titulo=f.titulo,
        creada_en=_utc(f.creada_en),
        actualizada_en=_utc(f.actualizada_en),
        etapa=Etapa(f.etapa),
        monto_estimado_usd=f.monto_estimado_usd,
        motivo_perdida=f.motivo_perdida,
        historial=tuple(
            CambioEtapa(
                desde=Etapa(c["desde"]),
                hacia=Etapa(c["hacia"]),
                momento=_utc(datetime.fromisoformat(c["momento"])),
                nota=c.get("nota", ""),
            )
            for c in f.historial
        ),
        seleccion=None
        if f.cotizacion is None
        else SeleccionCotizacion(
            paquete=f.cotizacion["paquete"],
            extras=tuple(f.cotizacion.get("extras", ())),
            plan=f.cotizacion.get("plan"),
            descuento_pct=f.cotizacion.get("descuento_pct", 0),
        ),
    )
