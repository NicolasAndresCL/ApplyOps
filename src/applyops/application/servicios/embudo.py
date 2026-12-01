"""Caso de uso: llevar el embudo comercial (prospectos y oportunidades por etapa).

Registra lo que la persona hizo (contactó, tuvo reunión, envió propuesta); no
contacta a nadie ni envía nada (ADR 0003). El reloj y el generador de ids se
inyectan para que los tests sean deterministas.

Borrar un prospecto borra también sus contratos de mantención (ADR 0003 y 0005): lo hace
este caso de uso, con el `RepoContratos` que se le inyecta, y no una clave foránea,
porque en SQLite las FK vienen apagadas y la supresión debe ser real en cualquier base.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-01
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from applyops.domain.servicios.embudo import Canal, Etapa, Oportunidad, Prospecto
from applyops.domain.servicios.puertos import RepoContratos, RepoEmbudo

logger = logging.getLogger(__name__)

LARGO_ID = 16


def _id_aleatorio() -> str:
    return uuid.uuid4().hex[:LARGO_ID]


@dataclass(frozen=True, slots=True)
class DatosProspecto:
    empresa: str
    canal: Canal = Canal.OTRO
    contacto: str = ""
    cargo: str = ""
    rubro: str = ""
    pais: str = "Chile"
    medio_contacto: str = ""
    notas: str = ""


@dataclass(frozen=True, slots=True)
class OportunidadConProspecto:
    """Lo que muestra el embudo: la oportunidad y de quién es."""

    oportunidad: Oportunidad
    prospecto: Prospecto


class GestionarEmbudo:
    """Alta de prospectos, apertura de oportunidades y cambios de etapa."""

    def __init__(
        self,
        repo: RepoEmbudo,
        reloj: Callable[[], datetime],
        generar_id: Callable[[], str] = _id_aleatorio,
        repo_contratos: RepoContratos | None = None,
    ) -> None:
        # Opcional y al final para no romper a quien arma el caso de uso sin contratos.
        self._repo_contratos = repo_contratos
        self._repo = repo
        self._reloj = reloj
        self._generar_id = generar_id

    def registrar_prospecto(self, datos: DatosProspecto) -> Prospecto:
        """Lanza `ProspectoInvalidoError` si falta la empresa."""
        prospecto = Prospecto(
            id=self._generar_id(),
            empresa=datos.empresa.strip(),
            canal=datos.canal,
            creado_en=self._reloj(),
            contacto=datos.contacto.strip(),
            cargo=datos.cargo.strip(),
            rubro=datos.rubro.strip(),
            pais=datos.pais.strip(),
            medio_contacto=datos.medio_contacto.strip(),
            notas=datos.notas.strip(),
        )
        self._repo.guardar_prospecto(prospecto)
        return prospecto

    def listar_prospectos(self) -> list[Prospecto]:
        return self._repo.listar_prospectos()

    def borrar_prospecto(self, id: str) -> None:
        """Borrado real, con sus oportunidades y contratos: atiende una solicitud de supresión.

        Los contratos se borran PRIMERO: si algo falla a medias, queda el prospecto (visible y
        reintentable) y no contratos huérfanos con el nombre de la empresa, invisibles en la UI.
        """
        if self._repo_contratos is not None:
            borrados = self._repo_contratos.borrar_de_prospecto(id)
            if borrados:
                logger.info(
                    "Contratos borrados con el prospecto",
                    extra={"prospecto_id": id, "contratos": borrados},
                )
        self._repo.borrar_prospecto(id)

    def abrir_oportunidad(
        self, prospecto_id: str, titulo: str, monto_estimado_usd: int | None = None
    ) -> OportunidadConProspecto:
        """Nace en «identificado». `ProspectoNoEncontradoError` si el prospecto no existe."""
        prospecto = self._repo.obtener_prospecto(prospecto_id)
        ahora = self._reloj()
        oportunidad = Oportunidad(
            id=self._generar_id(),
            prospecto_id=prospecto.id,
            titulo=titulo.strip(),
            creada_en=ahora,
            actualizada_en=ahora,
            monto_estimado_usd=monto_estimado_usd,
        )
        self._repo.guardar_oportunidad(oportunidad)
        return OportunidadConProspecto(oportunidad, prospecto)

    def mover(
        self, oportunidad_id: str, destino: Etapa, motivo: str | None = None, nota: str = ""
    ) -> OportunidadConProspecto:
        """Lanza `TransicionInvalidaError` si el paso no está permitido."""
        actual = self._repo.obtener_oportunidad(oportunidad_id)
        movida = actual.avanzar(destino, self._reloj(), motivo=motivo, nota=nota)
        self._repo.guardar_oportunidad(movida)
        return OportunidadConProspecto(movida, self._repo.obtener_prospecto(movida.prospecto_id))

    def obtener(self, oportunidad_id: str) -> OportunidadConProspecto:
        oportunidad = self._repo.obtener_oportunidad(oportunidad_id)
        return OportunidadConProspecto(
            oportunidad, self._repo.obtener_prospecto(oportunidad.prospecto_id)
        )

    def listar(self, etapa: Etapa | None = None) -> list[OportunidadConProspecto]:
        prospectos = {p.id: p for p in self._repo.listar_prospectos()}
        return [
            OportunidadConProspecto(o, prospectos[o.prospecto_id])
            for o in self._repo.listar_oportunidades(etapa)
            if o.prospecto_id in prospectos
        ]
