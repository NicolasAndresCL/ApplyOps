"""Puertos del módulo Servicios: lo que el embudo necesita de la persistencia.

Refactor: Nicolás Cano Leal / Fecha: 2026-11-29
"""

from __future__ import annotations

from typing import Protocol

from applyops.domain.servicios.embudo import Etapa, Oportunidad, Prospecto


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
