"""Puertos del dominio: lo que el núcleo necesita del mundo exterior.

Los casos de uso dependen de estos `Protocol`, nunca de httpx ni de
SQLAlchemy. Cada fuente de ofertas y cada base de datos es un adaptador que
los implementa; en los tests se reemplazan por fakes en memoria. Desde la 0.7.0
incluye `RepoPostulaciones`, la persistencia del seguimiento de postulaciones. Desde la
0.9.0 suma los del CV y la carta: `FuentePerfilCv` (los hechos), `RedactorCv` (Claude, opcional),
`GeneradorPdf` y `RepoDocumentos` (las versiones generadas con sus PDF). Desde la 0.11.0,
`RepoOfertas.otras_del_grupo` entrega las hermanas de una oferta (la misma vacante en otras
fuentes) para la deduplicación «agrupar y mostrar una».

Desde la 0.12.0 `FiltroOfertas.vistas_desde` (al final de la firma) acota a las vistas por primera
vez desde un momento, para el resumen diario. Desde la 0.15.0 `RepoOfertas.actualizar_puntajes`
reescribe solo el puntaje (re-puntuar al cambiar el perfil) y `FiltroOfertas.limite=None` las trae
todas.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-05
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from applyops.domain.cv import (
    ContenidoDocumentos,
    ContextoRedaccion,
    DocumentoGenerado,
    PerfilCv,
    Redaccion,
)
from applyops.domain.oferta import Oferta
from applyops.domain.postulaciones import EstadoPostulacion, Postulacion
from applyops.domain.scoring import OfertaPuntuada, Puntaje


@dataclass(frozen=True, slots=True)
class ResultadoBusqueda:
    """Lo que devolvió una consulta y si es TODO lo que la fuente tiene para ella.

    `completa=False` cuando la fuente cortó por el tope de páginas, omitió alguna
    oferta mal formada o la paginación no se pudo leer. Con un resultado incompleto,
    que una oferta falte no prueba que se cerró: no se vence nada.
    """

    ofertas: list[Oferta]
    completa: bool = True


class FuenteOfertas(Protocol):
    """Una fuente de ofertas con API o feed público (ver ADR 0001)."""

    @property
    def nombre(self) -> str: ...

    def buscar(self, consulta: str) -> ResultadoBusqueda:
        """Ofertas que calzan con la consulta, declarando si el resultado está completo.

        Lanza `FuenteNoDisponibleError` si la fuente no responde bien tras los
        reintentos; nunca devuelve una lista vacía para disimular un fallo.
        """
        ...


# Valor de `FiltroOfertas.idioma` para las ofertas que no indican idioma.
IDIOMA_NO_INDICA = "no_indica"
# Valores aceptados por el filtro de idioma (None = no filtrar).
IDIOMAS_FILTRO = frozenset({"es", "en", "pt", IDIOMA_NO_INDICA})


@dataclass(frozen=True, slots=True)
class FiltroOfertas:
    """Criterios de listado. `limite` acota la respuesta para no traer la tabla entera;
    `None` las trae todas (solo re-puntuar, que debe recorrerlas sin excepción).

    `idioma`: código ISO 639-1 que pide la oferta (`es`, `en`, `pt`),
    `IDIOMA_NO_INDICA` para las que no lo publican ni lo dejan inferir (ADR 0011), o `None`
    para no filtrar. Las inferidas cuentan en su idioma.
    Va al final para no correr la posición de `limite` (revisión Sourcery, PR #6), y
    un valor fuera de `IDIOMAS_FILTRO` falla al construir: un filtro inválido no
    puede parecer una lista vacía válida.
    """

    min_puntaje: int = 0
    incluir_descartadas: bool = False
    incluir_vencidas: bool = False
    limite: int | None = 50
    idioma: str | None = None
    # Solo las vistas por primera vez desde este momento (resumen diario). Se filtra ANTES del
    # límite: si no, las más antiguas con más puntaje llenaban el cupo (revisión Sourcery, PR #16).
    vistas_desde: datetime | None = None

    def __post_init__(self) -> None:
        if self.idioma is not None and self.idioma not in IDIOMAS_FILTRO:
            raise ValueError(f"Idioma de filtro no soportado: {self.idioma!r}")

    def acepta_idioma(self, idioma: str | None) -> bool:
        """Regla del filtro de idioma, compartida por los repositorios."""
        if self.idioma is None:
            return True
        if self.idioma == IDIOMA_NO_INDICA:
            return idioma is None
        return idioma == self.idioma


class RepoOfertas(Protocol):
    """Persistencia de ofertas puntuadas."""

    def guardar(self, puntuadas: Sequence[OfertaPuntuada]) -> int:
        """Inserta las nuevas y actualiza las existentes (por `clave`).

        Lo guardado deja de estar vencido (reapareció en su fuente).

        Devuelve cuántas eran nuevas. Idempotente: guardar dos veces lo mismo
        no duplica ni cambia `vista_en`.
        """
        ...

    def marcar_vencidas(self, fuente: str, vigentes: Collection[str], momento: datetime) -> int:
        """Marca vencidas las ofertas de `fuente` cuya clave no está en `vigentes`.

        Solo se llama tras una recolección COMPLETA de esa fuente (si una consulta
        falló, faltar no prueba que la oferta se cerró). Devuelve cuántas venció.
        """
        ...

    def listar(self, filtro: FiltroOfertas) -> list[OfertaPuntuada]:
        """Ofertas ordenadas por puntaje descendente y, a igual puntaje, las más nuevas primero."""
        ...

    def actualizar_puntajes(self, puntajes: Mapping[str, Puntaje]) -> int:
        """Reemplaza SOLO el puntaje (total, componentes, descarte) de las claves dadas.

        No toca la oferta, `vista_en`, `actualizada_en` ni el vencimiento: re-puntuar no es volver
        a ver la oferta en su fuente. Las claves que no existen se ignoran. Devuelve cuántas
        actualizó.
        """
        ...

    def obtener(self, clave: str) -> OfertaPuntuada:
        """La oferta con esa clave. Lanza `OfertaNoEncontradaError` si no existe."""
        ...

    def otras_del_grupo(self, oferta: OfertaPuntuada) -> list[OfertaPuntuada]:
        """Las OTRAS ofertas vigentes (no vencidas) de su mismo grupo (`domain.dedupe.grupo_de`).

        Es la misma vacante publicada en otras fuentes. Excluye a la propia oferta.
        """
        ...

    def disponible(self) -> bool:
        """¿La base de datos responde? Lo usa `/ready`."""
        ...


class RepoPostulaciones(Protocol):
    """Postulaciones en seguimiento: una por oferta, con su historial."""

    def guardar(self, postulacion: Postulacion) -> None:
        """Inserta o reemplaza por `id`.

        Lanza `PostulacionDuplicadaError` si OTRA postulación ya sigue esa oferta.
        """
        ...

    def obtener(self, id: str) -> Postulacion:
        """Lanza `PostulacionNoEncontradaError` si no existe."""
        ...

    def obtener_por_oferta(self, oferta_clave: str) -> Postulacion | None:
        """La postulación de esa oferta, o None si no se sigue."""
        ...

    def listar(self, estado: EstadoPostulacion | None = None) -> list[Postulacion]:
        """Las de actividad más reciente primero; con `estado`, solo las de ese estado."""
        ...

    def borrar(self, id: str) -> None:
        """Borrado real. Lanza `PostulacionNoEncontradaError` si no existe."""
        ...


class FuentePerfilCv(Protocol):
    """De dónde salen los hechos del CV (hoy `perfil/perfil.yaml`)."""

    def cargar(self) -> PerfilCv:
        """El perfil vigente (se relee si el archivo cambió).

        Lanza `PerfilCvNoConfiguradoError` si no existe y `PerfilCvInvalidoError` si está mal.
        """
        ...


class RedactorCv(Protocol):
    """Quien reescribe el resumen y la carta con los hechos dados (hoy, Claude)."""

    @property
    def modelo(self) -> str: ...

    def redactar(self, contexto: ContextoRedaccion) -> Redaccion:
        """Lanza `RedaccionNoDisponibleError` (con el motivo) si no pudo: red, límite, formato."""
        ...


class GeneradorPdf(Protocol):
    """Pinta el contenido en los dos PDF."""

    def cv(self, contenido: ContenidoDocumentos) -> bytes: ...

    def carta(self, contenido: ContenidoDocumentos) -> bytes: ...


class RepoDocumentos(Protocol):
    """Versiones generadas por postulación, con los bytes de ambos PDF."""

    def guardar(self, documento: DocumentoGenerado) -> None: ...

    def obtener(self, id: str) -> DocumentoGenerado:
        """Lanza `DocumentoNoEncontradoError` si no existe."""
        ...

    def listar_por_postulacion(self, postulacion_id: str) -> list[DocumentoGenerado]:
        """Las versiones de esa postulación, la más nueva primero."""
        ...

    def borrar_por_postulacion(self, postulacion_id: str) -> int:
        """Borrado real de todas sus versiones; devuelve cuántas. Sin versiones no es error."""
        ...
