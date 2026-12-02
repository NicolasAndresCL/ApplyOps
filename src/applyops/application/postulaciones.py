"""Caso de uso: seguir las postulaciones hechas a las ofertas de la bandeja.

Registra lo que la persona hizo (guardó una oferta, postuló, tuvo una entrevista,
recibió respuesta); no postula ni contacta a nadie (ADR 0001). Al crear toma una
FOTO de la oferta (título, empresa, URL) para que la postulación siga legible
aunque la oferta venza. El reloj y el generador de ids se inyectan para que los
tests sean deterministas. La semana del resumen la calcula `domain/semanas.py`
(lunes a lunes en la zona horaria del usuario, no en UTC: un domingo 23:30 en
Chile ya es lunes en UTC). Desde la 0.9.0, borrar una postulación borra antes los
CV y cartas que se generaron para ella (repo de documentos inyectado, opcional).

Refactor: Nicolás Cano Leal / Fecha: 2026-12-01
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from zoneinfo import ZoneInfo

from applyops.domain.errores import PostulacionDuplicadaError
from applyops.domain.postulaciones import (
    EstadoPostulacion,
    Postulacion,
    ResumenSemanal,
    proximo_seguimiento,
    resumir_semana,
    toca_seguimiento,
)
from applyops.domain.puertos import RepoDocumentos, RepoOfertas, RepoPostulaciones
from applyops.domain.semanas import semana_que_contiene

logger = logging.getLogger(__name__)

LARGO_ID = 16
ZONA_DEFECTO = "America/Santiago"


def _id_aleatorio() -> str:
    return uuid.uuid4().hex[:LARGO_ID]


@dataclass(frozen=True, slots=True)
class PostulacionConSeguimiento:
    """Lo que muestra la API: la postulación y si ya toca escribir de nuevo."""

    postulacion: Postulacion
    proximo_seguimiento: datetime | None
    toca_seguimiento: bool


class SeguirPostulaciones:
    """Alta de postulaciones desde una oferta, cambios de estado, notas y resumen semanal."""

    def __init__(
        self,
        repo: RepoPostulaciones,
        repo_ofertas: RepoOfertas,
        reloj: Callable[[], datetime],
        generar_id: Callable[[], str] = _id_aleatorio,
        zona: ZoneInfo | None = None,
        repo_documentos: RepoDocumentos | None = None,
    ) -> None:
        self._repo = repo
        self._repo_ofertas = repo_ofertas
        self._reloj = reloj
        self._generar_id = generar_id
        self._zona = zona if zona is not None else ZoneInfo(ZONA_DEFECTO)
        self._repo_documentos = repo_documentos

    def _con_seguimiento(self, p: Postulacion) -> PostulacionConSeguimiento:
        return PostulacionConSeguimiento(
            postulacion=p,
            proximo_seguimiento=proximo_seguimiento(p),
            toca_seguimiento=toca_seguimiento(p, self._reloj()),
        )

    def crear(self, oferta_clave: str, nota: str = "") -> PostulacionConSeguimiento:
        """Nace «guardada». Una `nota` opcional queda como primer evento del historial.

        Lanza `OfertaNoEncontradaError` si la oferta no existe y
        `PostulacionDuplicadaError` si ya se sigue.
        """
        oferta = self._repo_ofertas.obtener(oferta_clave).oferta
        if self._repo.obtener_por_oferta(oferta.clave) is not None:
            raise PostulacionDuplicadaError(oferta.clave)
        ahora = self._reloj()
        postulacion = Postulacion(
            id=self._generar_id(),
            oferta_clave=oferta.clave,
            titulo=oferta.titulo,
            empresa=oferta.empresa,
            url=oferta.url,
            creada_en=ahora,
            actualizada_en=ahora,
        )
        if nota.strip():
            postulacion = postulacion.anotar(nota, ahora)
        self._repo.guardar(postulacion)
        logger.info(
            "Postulación creada",
            extra={"postulacion_id": postulacion.id, "oferta_clave": oferta.clave},
        )
        return self._con_seguimiento(postulacion)

    def mover(
        self,
        id: str,
        destino: EstadoPostulacion,
        nota: str = "",
        motivo: str | None = None,
    ) -> PostulacionConSeguimiento:
        """Lanza `TransicionInvalidaError` si el paso no está permitido."""
        actual = self._repo.obtener(id)
        movida = actual.avanzar(destino, self._reloj(), nota=nota, motivo=motivo)
        self._repo.guardar(movida)
        logger.info(
            "Postulación movida",
            extra={"postulacion_id": id, "desde": actual.estado.value, "hacia": destino.value},
        )
        return self._con_seguimiento(movida)

    def anotar(self, id: str, texto: str) -> PostulacionConSeguimiento:
        """Suma una nota al historial; también en una postulación cerrada."""
        anotada = self._repo.obtener(id).anotar(texto, self._reloj())
        self._repo.guardar(anotada)
        return self._con_seguimiento(anotada)

    def obtener(self, id: str) -> PostulacionConSeguimiento:
        return self._con_seguimiento(self._repo.obtener(id))

    def obtener_por_oferta(self, oferta_clave: str) -> PostulacionConSeguimiento | None:
        encontrada = self._repo.obtener_por_oferta(oferta_clave)
        return None if encontrada is None else self._con_seguimiento(encontrada)

    def listar(
        self, estado: EstadoPostulacion | None = None, solo_seguimiento: bool = False
    ) -> list[PostulacionConSeguimiento]:
        """Con `solo_seguimiento`, solo las que ya pasaron el plazo sin novedades."""
        vistas = [self._con_seguimiento(p) for p in self._repo.listar(estado)]
        return [v for v in vistas if v.toca_seguimiento] if solo_seguimiento else vistas

    def borrar(self, id: str) -> None:
        """Borra la postulación y, ANTES, sus documentos generados (no hay FK que lo haga).

        Lanza `PostulacionNoEncontradaError` sin tocar nada si no existe.
        """
        self._repo.obtener(id)
        if self._repo_documentos is not None:
            self._repo_documentos.borrar_por_postulacion(id)
        self._repo.borrar(id)
        logger.info("Postulación borrada", extra={"postulacion_id": id})

    def resumen_semanal(self, referencia: date | None = None) -> ResumenSemanal:
        """Resumen de la semana (lunes 00:00 a lunes 00:00 en la zona) que contiene `referencia`.

        Sin `referencia`, la semana de hoy en esa zona.
        """
        ahora = self._reloj()
        dia = referencia if referencia is not None else ahora.astimezone(self._zona).date()
        inicio, fin = semana_que_contiene(dia, self._zona)
        return resumir_semana(self._repo.listar(), inicio, fin, ahora)
