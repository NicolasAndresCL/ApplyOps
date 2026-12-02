"""Repositorio de documentos generados (CV y carta) sobre SQLAlchemy: implementa `RepoDocumentos`.

Cada fila es una versión inmutable: el contenido pintado vive como JSON (`ContenidoDocumentos`
↔ dict) y los dos PDF como bytes, así se baja exactamente lo que se envió aunque el perfil o la
plantilla cambien después. Las fechas se normalizan a UTC al leer: SQLite las devuelve sin
zona. Al listar se cargan también los bytes (pocas versiones por postulación, ~30–60 KB
cada PDF): evitarlo exigiría un dominio con PDF «a medias». Borrar las versiones de una
postulación es un `DELETE` explícito por `postulacion_id`: no hay clave foránea.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-01
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session, sessionmaker

from applyops.adapters.outbound.modelos_sqlalchemy import DocumentoFila
from applyops.domain.cv import ContenidoDocumentos, DocumentoGenerado, Idioma, OrigenRedaccion
from applyops.domain.errores import DocumentoNoEncontradoError


class RepoDocumentosSqlAlchemy:
    def __init__(self, sesiones: sessionmaker[Session]) -> None:
        self._sesiones = sesiones

    def guardar(self, documento: DocumentoGenerado) -> None:
        with self._sesiones.begin() as sesion:
            fila = sesion.get(DocumentoFila, documento.id) or DocumentoFila(id=documento.id)
            fila.postulacion_id = documento.postulacion_id
            fila.creado_en = documento.creado_en
            fila.idioma = documento.idioma.value
            fila.origen = documento.origen.value
            fila.modelo = documento.modelo
            fila.motivo_respaldo = documento.motivo_respaldo
            fila.contenido = documento.contenido.a_dict()
            fila.hechos_citados = list(documento.hechos_citados)
            fila.cv_pdf = documento.cv_pdf
            fila.carta_pdf = documento.carta_pdf
            sesion.add(fila)

    def obtener(self, id: str) -> DocumentoGenerado:
        with self._sesiones() as sesion:
            fila = sesion.get(DocumentoFila, id)
            if fila is None:
                raise DocumentoNoEncontradoError(id)
            return _documento(fila)

    def listar_por_postulacion(self, postulacion_id: str) -> list[DocumentoGenerado]:
        consulta = (
            select(DocumentoFila)
            .where(DocumentoFila.postulacion_id == postulacion_id)
            .order_by(DocumentoFila.creado_en.desc(), DocumentoFila.id.desc())
        )
        with self._sesiones() as sesion:
            return [_documento(f) for f in sesion.scalars(consulta)]

    def borrar_por_postulacion(self, postulacion_id: str) -> int:
        with self._sesiones.begin() as sesion:
            cuantos = sesion.scalar(
                select(func.count())
                .select_from(DocumentoFila)
                .where(DocumentoFila.postulacion_id == postulacion_id)
            )
            sesion.execute(
                delete(DocumentoFila).where(DocumentoFila.postulacion_id == postulacion_id)
            )
            return int(cuantos or 0)


def _utc(fecha: datetime) -> datetime:
    # SQLite devuelve fechas sin zona aunque se guarden con ella; todas se guardan en UTC.
    return fecha if fecha.tzinfo else fecha.replace(tzinfo=UTC)


def _documento(f: DocumentoFila) -> DocumentoGenerado:
    return DocumentoGenerado(
        id=f.id,
        postulacion_id=f.postulacion_id,
        creado_en=_utc(f.creado_en),
        idioma=Idioma(f.idioma),
        origen=OrigenRedaccion(f.origen),
        modelo=f.modelo,
        motivo_respaldo=f.motivo_respaldo,
        contenido=ContenidoDocumentos.desde_dict(f.contenido),
        hechos_citados=tuple(f.hechos_citados),
        cv_pdf=bytes(f.cv_pdf),
        carta_pdf=bytes(f.carta_pdf),
    )
