"""Seguimiento de postulaciones: qué postulé, en qué estado va y cuándo toca insistir.

Una `Postulacion` nace «guardada» desde una oferta, con una FOTO de su título,
empresa y URL (la oferta puede vencer o cambiar y la postulación debe seguir
legible). Avanza por `EstadoPostulacion` según `TRANSICIONES` y guarda su
historial de `Evento`s: cada cambio de estado y cada nota (una nota es un evento
con `desde == hacia`; las varias rondas de entrevista se anotan, no son estados).

Todo es inmutable: `avanzar()` y `anotar()` devuelven una postulación nueva y
`avanzar()` lanza `TransicionInvalidaError` si el paso no está permitido. Las
funciones puras calculan cuándo toca seguimiento y el resumen semanal contra la
meta de postulaciones. Nada de esto postula ni contacta a nadie: registra lo que
la persona hizo (ADR 0001).

Refactor: Nicolás Cano Leal / Fecha: 2026-12-01
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from enum import StrEnum

from applyops.domain.errores import PostulacionInvalidaError, TransicionInvalidaError


class EstadoPostulacion(StrEnum):
    GUARDADA = "guardada"
    POSTULADA = "postulada"
    ENTREVISTA = "entrevista"
    OFERTA = "oferta"
    ACEPTADA = "aceptada"
    RECHAZADA = "rechazada"
    RETIRADA = "retirada"


# A dónde puede ir cada estado. «rechazada» es que la empresa dijo no (o retiró la oferta);
# «retirada» es que yo me bajé. Las rondas de entrevista se registran como notas.
TRANSICIONES: dict[EstadoPostulacion, frozenset[EstadoPostulacion]] = {
    EstadoPostulacion.GUARDADA: frozenset(
        {EstadoPostulacion.POSTULADA, EstadoPostulacion.RETIRADA}
    ),
    EstadoPostulacion.POSTULADA: frozenset(
        {
            EstadoPostulacion.ENTREVISTA,
            EstadoPostulacion.OFERTA,
            EstadoPostulacion.RECHAZADA,
            EstadoPostulacion.RETIRADA,
        }
    ),
    EstadoPostulacion.ENTREVISTA: frozenset(
        {EstadoPostulacion.OFERTA, EstadoPostulacion.RECHAZADA, EstadoPostulacion.RETIRADA}
    ),
    EstadoPostulacion.OFERTA: frozenset(
        {EstadoPostulacion.ACEPTADA, EstadoPostulacion.RECHAZADA, EstadoPostulacion.RETIRADA}
    ),
    EstadoPostulacion.ACEPTADA: frozenset(),
    EstadoPostulacion.RECHAZADA: frozenset(),
    EstadoPostulacion.RETIRADA: frozenset(),
}

# Estados en que la pelota está en la cancha de la empresa: ahí tiene sentido insistir.
ESTADOS_ABIERTOS_SEGUIMIENTO: frozenset[EstadoPostulacion] = frozenset(
    {EstadoPostulacion.POSTULADA, EstadoPostulacion.ENTREVISTA, EstadoPostulacion.OFERTA}
)

# Estados que cuentan como respuesta de la empresa para la tasa de respuesta.
ESTADOS_RESPUESTA: frozenset[EstadoPostulacion] = frozenset(
    {
        EstadoPostulacion.ENTREVISTA,
        EstadoPostulacion.OFERTA,
        EstadoPostulacion.RECHAZADA,
        EstadoPostulacion.ACEPTADA,
    }
)

# Una semana sin novedades es el plazo razonable para escribir de nuevo: antes parece
# insistencia; después, la postulación se enfría y se pierde de vista.
DIAS_SEGUIMIENTO = 7

# Meta de postulaciones por semana: pocas no mueven el embudo; muchas bajan la calidad.
META_SEMANAL_MIN = 5
META_SEMANAL_MAX = 10


@dataclass(frozen=True, slots=True)
class Evento:
    """Un cambio de estado o, si `desde == hacia`, una nota sin cambio de estado."""

    momento: datetime
    desde: EstadoPostulacion
    hacia: EstadoPostulacion
    nota: str = ""

    @property
    def cambia_estado(self) -> bool:
        return self.desde is not self.hacia


@dataclass(frozen=True, slots=True)
class Postulacion:
    """Una oferta que sigo, con la foto de sus datos y su historial."""

    id: str
    oferta_clave: str
    titulo: str
    empresa: str
    url: str
    creada_en: datetime
    # Momento de la última actividad (cambio de estado o nota): corre el reloj de seguimiento.
    actualizada_en: datetime
    estado: EstadoPostulacion = EstadoPostulacion.GUARDADA
    # Se fija la PRIMERA vez que pasa a «postulada»; None si nunca llegó ahí.
    postulada_en: datetime | None = None
    motivo_cierre: str | None = None
    historial: tuple[Evento, ...] = ()

    def __post_init__(self) -> None:
        if not self.titulo.strip():
            raise PostulacionInvalidaError("La postulación necesita el título de la oferta")
        if not self.url.strip():
            raise PostulacionInvalidaError("La postulación necesita la URL de la oferta")

    @property
    def siguientes(self) -> frozenset[EstadoPostulacion]:
        """Estados a los que puede pasar ahora."""
        return TRANSICIONES[self.estado]

    @property
    def cerrada(self) -> bool:
        return not self.siguientes

    def avanzar(
        self,
        destino: EstadoPostulacion,
        momento: datetime,
        nota: str = "",
        motivo: str | None = None,
    ) -> Postulacion:
        """Copia en el estado `destino`, con el cambio sumado al historial.

        El `motivo` es opcional y solo se guarda al cerrar por rechazo o retiro.
        """
        if destino not in self.siguientes:
            raise TransicionInvalidaError(self.estado, destino)
        motivo = (motivo or "").strip() or None
        evento = Evento(momento=momento, desde=self.estado, hacia=destino, nota=nota.strip())
        es_cierre_con_motivo = destino in (EstadoPostulacion.RECHAZADA, EstadoPostulacion.RETIRADA)
        return replace(
            self,
            estado=destino,
            postulada_en=(
                self.postulada_en or momento
                if destino is EstadoPostulacion.POSTULADA
                else self.postulada_en
            ),
            motivo_cierre=motivo if es_cierre_con_motivo else None,
            historial=(*self.historial, evento),
            actualizada_en=momento,
        )

    def anotar(self, texto: str, momento: datetime) -> Postulacion:
        """Copia con una nota en el historial (también en una postulación cerrada)."""
        texto = texto.strip()
        if not texto:
            raise PostulacionInvalidaError("La nota no puede estar vacía")
        evento = Evento(momento=momento, desde=self.estado, hacia=self.estado, nota=texto)
        return replace(self, historial=(*self.historial, evento), actualizada_en=momento)


def proximo_seguimiento(p: Postulacion) -> datetime | None:
    """Cuándo toca escribir de nuevo; None si la pelota no está en la cancha de la empresa."""
    if p.estado not in ESTADOS_ABIERTOS_SEGUIMIENTO:
        return None
    return p.actualizada_en + timedelta(days=DIAS_SEGUIMIENTO)


def toca_seguimiento(p: Postulacion, ahora: datetime) -> bool:
    """¿Ya pasó el plazo de seguimiento? El borde exacto (7 días justos) ya toca."""
    limite = proximo_seguimiento(p)
    return limite is not None and ahora >= limite


@dataclass(frozen=True, slots=True)
class ResumenSemanal:
    """Lo hecho en [inicio, fin) contra la meta, más el estado actual del seguimiento."""

    inicio: datetime
    fin: datetime
    postuladas: int
    entrevistas: int
    ofertas: int
    rechazos: int
    retiradas: int
    aceptadas: int
    meta_min: int
    meta_max: int
    en_meta: bool
    pendientes_seguimiento: int
    activas: int
    # De las que alguna vez se postularon (todo el histórico), cuántas tuvieron respuesta.
    # None si no hay ninguna: «sin datos» no es lo mismo que 0 %.
    tasa_respuesta: float | None


def _cambios_en(
    postulaciones: Iterable[Postulacion], inicio: datetime, fin: datetime
) -> list[Evento]:
    """Eventos que cambiaron un estado dentro de [inicio, fin); las notas no cuentan."""
    return [
        e
        for p in postulaciones
        for e in p.historial
        if e.cambia_estado and inicio <= e.momento < fin
    ]


def resumir_semana(
    postulaciones: Iterable[Postulacion],
    inicio: datetime,
    fin: datetime,
    ahora: datetime,
    meta_min: int = META_SEMANAL_MIN,
    meta_max: int = META_SEMANAL_MAX,
) -> ResumenSemanal:
    """Cuenta por EVENTOS del historial en [inicio, fin), no por el estado actual."""
    lista = list(postulaciones)
    cambios = _cambios_en(lista, inicio, fin)

    def contar(estado: EstadoPostulacion) -> int:
        return sum(1 for e in cambios if e.hacia is estado)

    postuladas = contar(EstadoPostulacion.POSTULADA)
    enviadas = [p for p in lista if p.postulada_en is not None]
    con_respuesta = [p for p in enviadas if any(e.hacia in ESTADOS_RESPUESTA for e in p.historial)]
    return ResumenSemanal(
        inicio=inicio,
        fin=fin,
        postuladas=postuladas,
        entrevistas=contar(EstadoPostulacion.ENTREVISTA),
        ofertas=contar(EstadoPostulacion.OFERTA),
        rechazos=contar(EstadoPostulacion.RECHAZADA),
        retiradas=contar(EstadoPostulacion.RETIRADA),
        aceptadas=contar(EstadoPostulacion.ACEPTADA),
        meta_min=meta_min,
        meta_max=meta_max,
        en_meta=postuladas >= meta_min,
        pendientes_seguimiento=sum(1 for p in lista if toca_seguimiento(p, ahora)),
        activas=sum(1 for p in lista if not p.cerrada),
        tasa_respuesta=len(con_respuesta) / len(enviadas) if enviadas else None,
    )
