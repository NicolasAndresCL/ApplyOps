"""Repositorio de postulaciones sobre SQLAlchemy: implementa `RepoPostulaciones`.

El historial de eventos vive como JSON en la fila de la postulación (pocos
eventos por postulación, siempre se leen juntos). Las fechas se normalizan a
UTC al leer: SQLite las devuelve sin zona. La unicidad por oferta la garantiza
la base (UNIQUE sobre `oferta_clave`): si dos altas compiten por la misma
oferta, la perdedora recibe `PostulacionDuplicadaError` en vez de un 500.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-01
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from applyops.adapters.outbound.modelos_sqlalchemy import PostulacionFila
from applyops.domain.errores import PostulacionDuplicadaError, PostulacionNoEncontradaError
from applyops.domain.postulaciones import EstadoPostulacion, Evento, Postulacion


class RepoPostulacionesSqlAlchemy:
    def __init__(self, sesiones: sessionmaker[Session]) -> None:
        self._sesiones = sesiones

    def guardar(self, postulacion: Postulacion) -> None:
        try:
            with self._sesiones.begin() as sesion:
                fila = sesion.get(PostulacionFila, postulacion.id) or PostulacionFila(
                    id=postulacion.id
                )
                fila.oferta_clave = postulacion.oferta_clave
                fila.titulo = postulacion.titulo
                fila.empresa = postulacion.empresa
                fila.url = postulacion.url
                fila.estado = postulacion.estado.value
                fila.postulada_en = postulacion.postulada_en
                fila.motivo_cierre = postulacion.motivo_cierre
                fila.historial = [_evento_a_json(e) for e in postulacion.historial]
                fila.creada_en = postulacion.creada_en
                fila.actualizada_en = postulacion.actualizada_en
                sesion.add(fila)
        except IntegrityError as error:
            # El UNIQUE de `oferta_clave` es la única restricción que un alta válida puede violar.
            raise PostulacionDuplicadaError(postulacion.oferta_clave) from error

    def obtener(self, id: str) -> Postulacion:
        with self._sesiones() as sesion:
            fila = sesion.get(PostulacionFila, id)
            if fila is None:
                raise PostulacionNoEncontradaError(id)
            return _postulacion(fila)

    def obtener_por_oferta(self, oferta_clave: str) -> Postulacion | None:
        consulta = select(PostulacionFila).where(PostulacionFila.oferta_clave == oferta_clave)
        with self._sesiones() as sesion:
            fila = sesion.scalars(consulta).first()
            return None if fila is None else _postulacion(fila)

    def listar(self, estado: EstadoPostulacion | None = None) -> list[Postulacion]:
        consulta = select(PostulacionFila)
        if estado is not None:
            consulta = consulta.where(PostulacionFila.estado == estado.value)
        consulta = consulta.order_by(PostulacionFila.actualizada_en.desc(), PostulacionFila.id)
        with self._sesiones() as sesion:
            return [_postulacion(f) for f in sesion.scalars(consulta)]

    def borrar(self, id: str) -> None:
        with self._sesiones.begin() as sesion:
            fila = sesion.get(PostulacionFila, id)
            if fila is None:
                raise PostulacionNoEncontradaError(id)
            sesion.delete(fila)


def _utc(fecha: datetime) -> datetime:
    # SQLite devuelve fechas sin zona aunque se guarden con ella; todas se guardan en UTC.
    return fecha if fecha.tzinfo else fecha.replace(tzinfo=UTC)


def _evento_a_json(e: Evento) -> dict[str, Any]:
    return {
        "momento": e.momento.isoformat(),
        "desde": e.desde.value,
        "hacia": e.hacia.value,
        "nota": e.nota,
    }


def _postulacion(f: PostulacionFila) -> Postulacion:
    return Postulacion(
        id=f.id,
        oferta_clave=f.oferta_clave,
        titulo=f.titulo,
        empresa=f.empresa,
        url=f.url,
        creada_en=_utc(f.creada_en),
        actualizada_en=_utc(f.actualizada_en),
        estado=EstadoPostulacion(f.estado),
        postulada_en=None if f.postulada_en is None else _utc(f.postulada_en),
        motivo_cierre=f.motivo_cierre,
        historial=tuple(
            Evento(
                momento=_utc(datetime.fromisoformat(e["momento"])),
                desde=EstadoPostulacion(e["desde"]),
                hacia=EstadoPostulacion(e["hacia"]),
                nota=e.get("nota", ""),
            )
            for e in f.historial
        ),
    )
