"""Puertos del módulo Servicios: lo que el embudo y los contratos necesitan de la persistencia.

Desde la 0.8.0 incluye `RepoContratos` (contratos de mantención con su historial y horas). Desde
la 0.10.0 suma los de las oportunidades externas: `FuenteOportunidades` (licitaciones y encargos
freelance), `ResultadoBusquedaOportunidades`, `FiltroOportunidades` y `RepoOportunidadesExternas`.

Desde la 0.12.0 `FiltroOportunidades.vistas_desde` acota a las vistas por primera vez desde un
momento, para el resumen diario. Desde la 0.14.0 `RepoOportunidadesExternas.actualizar_puntajes`
reescribe solo el puntaje de oportunidades ya guardadas (re-puntuar al cambiar criterios o el día).

Refactor: Nicolás Cano Leal / Fecha: 2026-12-05
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from applyops.domain.scoring import Puntaje
from applyops.domain.servicios.contratos import Contrato, EstadoContrato
from applyops.domain.servicios.embudo import Etapa, Oportunidad, Prospecto
from applyops.domain.servicios.oportunidades_externas import (
    OportunidadExterna,
    OportunidadPuntuada,
)


@dataclass(frozen=True, slots=True)
class ResultadoBusquedaOportunidades:
    """Lo que devolvió una fuente y si es TODO lo que tiene para los criterios.

    `completa=False` cuando la fuente cortó por un tope, omitió algún detalle o no pudo leer
    parte de lo que debía: con un resultado incompleto, que una oportunidad falte no prueba que
    se cerró, y no se vence nada. `motivo` dice por qué es incompleta (vacío si lo es).
    """

    oportunidades: list[OportunidadExterna]
    completa: bool = True
    motivo: str = ""


class FuenteOportunidades(Protocol):
    """Una fuente de licitaciones o encargos con API pública (ADR 0003)."""

    @property
    def nombre(self) -> str: ...

    @property
    def configurada(self) -> bool:
        """¿Tiene lo que necesita para correr (p. ej. el ticket)? Si no, no se ejecuta."""
        ...

    def buscar(self) -> ResultadoBusquedaOportunidades:
        """Oportunidades que calzan con los criterios de la fuente.

        Lanza `FuenteNoDisponibleError` si no pudo leer lo esencial tras los reintentos; nunca
        devuelve una lista vacía para disimular un fallo.
        """
        ...


@dataclass(frozen=True, slots=True)
class FiltroOportunidades:
    """Criterios de listado de la bandeja de licitaciones. `limite` acota la respuesta.

    `limite=None` = todas (lo usa re-puntuar: un tope dejaría siempre fuera las de menor puntaje).
    """

    min_puntaje: int = 0
    fuente: str | None = None
    incluir_descartadas: bool = False
    incluir_vencidas: bool = False
    limite: int | None = 50
    # Solo las vistas por primera vez desde este momento (resumen diario), antes del límite.
    vistas_desde: datetime | None = None


class RepoOportunidadesExternas(Protocol):
    """Persistencia de las oportunidades externas puntuadas."""

    def guardar(self, puntuadas: Sequence[OportunidadPuntuada]) -> int:
        """Inserta las nuevas y actualiza las existentes (por `clave`); devuelve las nuevas.

        Idempotente. Conserva `vista_por_primera_vez` y `oportunidad_embudo_id` de la existente, y
        la deja vigente (reapareció en su fuente).
        """
        ...

    def marcar_vencidas(self, fuente: str, vigentes: Collection[str], momento: datetime) -> int:
        """Marca vencidas las de `fuente` cuya clave no está en `vigentes`. Devuelve cuántas."""
        ...

    def listar(self, filtro: FiltroOportunidades) -> list[OportunidadPuntuada]:
        """Mayor puntaje primero; a igual puntaje, las que cierran antes (sin cierre al final)."""
        ...

    def actualizar_puntajes(self, puntajes: Mapping[str, Puntaje]) -> int:
        """Reemplaza SOLO el puntaje (total, descarte, componentes) de las claves que existen.

        No toca fechas de vista, vencimiento ni el vínculo con el embudo. Las claves que no existen
        se ignoran. Devuelve cuántas se actualizaron.
        """
        ...

    def obtener(self, clave: str) -> OportunidadPuntuada:
        """Lanza `OportunidadExternaNoEncontradaError` si no existe."""
        ...

    def marcar_en_embudo(self, clave: str, oportunidad_id: str | None) -> None:
        """Anota (o con None, borra) la oportunidad del embudo a la que se llevó.

        Lanza `OportunidadExternaNoEncontradaError` si no existe.
        """
        ...


class RepoEmbudo(Protocol):
    """Prospectos y oportunidades. Borrar un prospecto borra sus oportunidades (ADR 0003)."""

    def guardar_prospecto(self, prospecto: Prospecto) -> None:
        """Inserta o reemplaza por `id`."""
        ...

    def obtener_prospecto(self, id: str) -> Prospecto:
        """Lanza `ProspectoNoEncontradoError` si no existe."""
        ...

    def listar_prospectos(self) -> list[Prospecto]:
        """Los más recientes primero."""
        ...

    def borrar_prospecto(self, id: str) -> None:
        """Borrado real del prospecto y sus oportunidades.

        Lanza `ProspectoNoEncontradoError` si no existe.
        """
        ...

    def guardar_oportunidad(self, oportunidad: Oportunidad) -> None:
        """Inserta o reemplaza por `id`, historial incluido."""
        ...

    def obtener_oportunidad(self, id: str) -> Oportunidad:
        """Lanza `OportunidadNoEncontradaError` si no existe."""
        ...

    def listar_oportunidades(self, etapa: Etapa | None = None) -> list[Oportunidad]:
        """Las movidas más recientemente primero; con `etapa`, solo las de esa etapa."""
        ...


class RepoContratos(Protocol):
    """Contratos de mantención. Borrar un prospecto borra sus contratos (ADR 0003 y 0005)."""

    def guardar(self, contrato: Contrato) -> None:
        """Inserta o reemplaza por `id`, historial y horas incluidos."""
        ...

    def obtener(self, id: str) -> Contrato:
        """Lanza `ContratoNoEncontradoError` si no existe."""
        ...

    def listar(self, estado: EstadoContrato | None = None) -> list[Contrato]:
        """Los de actividad más reciente primero; con `estado`, solo los de ese estado."""
        ...

    def de_oportunidad(self, oportunidad_id: str) -> list[Contrato]:
        """Todos los contratos de esa oportunidad (terminados incluidos), el más nuevo primero."""
        ...

    def borrar_de_prospecto(self, prospecto_id: str) -> int:
        """Borrado real de los contratos del prospecto. Devuelve cuántos borró (0 si no tenía)."""
        ...
