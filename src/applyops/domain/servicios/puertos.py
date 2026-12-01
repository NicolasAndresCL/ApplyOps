"""Puertos del módulo Servicios: lo que el embudo y los contratos necesitan de la persistencia.

Desde la 0.8.0 incluye `RepoContratos` (contratos de mantención con su historial y horas).

Refactor: Nicolás Cano Leal / Fecha: 2026-12-01
"""

from __future__ import annotations

from typing import Protocol

from applyops.domain.servicios.contratos import Contrato, EstadoContrato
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
