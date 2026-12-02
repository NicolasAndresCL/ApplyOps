"""Embudo comercial: prospectos y oportunidades que avanzan por etapas.

Un `Prospecto` es la empresa y su contacto comercial (datos mínimos, ADR 0003).
Una `Oportunidad` es un proyecto posible con ese prospecto; avanza por `Etapa`
según `TRANSICIONES` y guarda su historial. Todo es inmutable: `avanzar()`
devuelve una oportunidad nueva y lanza `TransicionInvalidaError` si el paso no
está permitido. Nada de esto contacta a nadie: registra lo que la persona hizo.
Desde la 0.6.0 la oportunidad guarda su última selección de cotización. Desde la 0.10.0 el
canal `mercado_publico` identifica a los prospectos que vienen de una licitación.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-02
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime
from enum import StrEnum

from applyops.domain.errores import ProspectoInvalidoError, TransicionInvalidaError
from applyops.domain.servicios.cotizacion import SeleccionCotizacion


class Canal(StrEnum):
    """Por dónde llegó el prospecto: sirve para medir qué canal convierte."""

    LINKEDIN = "linkedin"
    WORKANA = "workana"
    REFERIDO = "referido"
    COMPRA_AGIL = "compra_agil"
    GETONBOARD = "getonboard"
    MERCADO_PUBLICO = "mercado_publico"  # 0.10.0: licitaciones llevadas desde «Licitaciones»
    CONTRA = "contra"
    EVENTO = "evento"
    OTRO = "otro"


class Etapa(StrEnum):
    IDENTIFICADO = "identificado"
    CONTACTADO = "contactado"
    REUNION = "reunion"
    PROPUESTA = "propuesta"
    GANADO = "ganado"
    PERDIDO = "perdido"


# A dónde puede ir cada etapa. Se puede saltar la reunión (proyectos por plataforma
# piden propuesta directa); ganado y perdido son terminales.
TRANSICIONES: dict[Etapa, frozenset[Etapa]] = {
    Etapa.IDENTIFICADO: frozenset({Etapa.CONTACTADO, Etapa.PERDIDO}),
    Etapa.CONTACTADO: frozenset({Etapa.REUNION, Etapa.PROPUESTA, Etapa.PERDIDO}),
    Etapa.REUNION: frozenset({Etapa.PROPUESTA, Etapa.PERDIDO}),
    Etapa.PROPUESTA: frozenset({Etapa.GANADO, Etapa.PERDIDO}),
    Etapa.GANADO: frozenset(),
    Etapa.PERDIDO: frozenset(),
}

# Probabilidad de cierre por etapa, para el pipeline ponderado (0.7.0).
PROBABILIDAD: dict[Etapa, float] = {
    Etapa.IDENTIFICADO: 0.10,
    Etapa.CONTACTADO: 0.20,
    Etapa.REUNION: 0.40,
    Etapa.PROPUESTA: 0.60,
    Etapa.GANADO: 1.0,
    Etapa.PERDIDO: 0.0,
}

# Orden en que se muestran las columnas del embudo.
ORDEN_ETAPAS: tuple[Etapa, ...] = tuple(Etapa)


@dataclass(frozen=True, slots=True)
class Prospecto:
    """Empresa y contacto comercial. Solo datos de trabajo, nada sensible (Ley 21.719)."""

    id: str
    empresa: str
    canal: Canal
    creado_en: datetime
    contacto: str = ""
    cargo: str = ""
    rubro: str = ""
    pais: str = "Chile"
    medio_contacto: str = ""
    notas: str = ""

    def __post_init__(self) -> None:
        if not self.empresa.strip():
            raise ProspectoInvalidoError("La empresa es obligatoria")


@dataclass(frozen=True, slots=True)
class CambioEtapa:
    desde: Etapa
    hacia: Etapa
    momento: datetime
    nota: str = ""


@dataclass(frozen=True, slots=True)
class Oportunidad:
    """Un proyecto posible con un prospecto, en una etapa del embudo."""

    id: str
    prospecto_id: str
    titulo: str
    creada_en: datetime
    actualizada_en: datetime
    etapa: Etapa = Etapa.IDENTIFICADO
    monto_estimado_usd: int | None = None
    motivo_perdida: str | None = None
    historial: tuple[CambioEtapa, ...] = ()
    # Lo último cotizado (desde la 0.6.0). El monto estimado pasa a ser su total.
    seleccion: SeleccionCotizacion | None = None

    def __post_init__(self) -> None:
        if not self.titulo.strip():
            raise ProspectoInvalidoError("La oportunidad necesita un título")
        if self.monto_estimado_usd is not None and self.monto_estimado_usd < 0:
            raise ProspectoInvalidoError("El monto estimado no puede ser negativo")

    @property
    def siguientes(self) -> frozenset[Etapa]:
        """Etapas a las que puede pasar ahora."""
        return TRANSICIONES[self.etapa]

    @property
    def cerrada(self) -> bool:
        return not self.siguientes

    def avanzar(
        self, destino: Etapa, momento: datetime, motivo: str | None = None, nota: str = ""
    ) -> Oportunidad:
        """Copia en la etapa `destino`, con el cambio sumado al historial.

        Perder exige motivo: sin él no se aprende por qué se cae el embudo.
        """
        if destino not in self.siguientes:
            raise TransicionInvalidaError(self.etapa, destino)
        motivo = (motivo or "").strip() or None
        if destino is Etapa.PERDIDO and motivo is None:
            raise TransicionInvalidaError(self.etapa, destino, "perder exige un motivo")
        cambio = CambioEtapa(desde=self.etapa, hacia=destino, momento=momento, nota=nota.strip())
        return replace(
            self,
            etapa=destino,
            motivo_perdida=motivo if destino is Etapa.PERDIDO else None,
            historial=(*self.historial, cambio),
            actualizada_en=momento,
        )
