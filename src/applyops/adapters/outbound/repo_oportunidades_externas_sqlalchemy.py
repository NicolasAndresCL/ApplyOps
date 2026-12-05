"""Repositorio de oportunidades externas sobre SQLAlchemy: implementa `RepoOportunidadesExternas`.

Mismo patrón que el repositorio de ofertas: `guardar` es idempotente (una query para saber qué
claves existen; inserta las nuevas y actualiza las demás), no toca `vista_por_primera_vez` ni
`oportunidad_embudo_id` de las existentes —llevar una licitación al embudo sobrevive a las
recolecciones siguientes— y la deja vigente otra vez. `marcar_vencidas` cierra el ciclo en un solo
UPDATE tras una recolección completa.

Las fechas se guardan en UTC (las de Mercado Público llegan con zona `America/Santiago`) y SQLite
las devuelve sin zona: al leer se les vuelve a poner UTC. Los textos se recortan al largo de su
columna para que una fuente verbosa no tumbe el guardado en PostgreSQL.

Desde la 0.14.0 `actualizar_puntajes` reescribe solo las columnas del puntaje (re-puntuar), en
tandas de `TANDA_CLAVES` claves por consulta.

Desde la 0.12.0 `listar` aplica `vistas_desde` sobre `vista_por_primera_vez`, antes del límite.
Orden de `listar`: puntaje desc → cierra antes → publicada más reciente → clave. La fecha de
publicación desempata los encargos freelance, que casi nunca traen cierre ni monto y empataban
en el mismo puntaje (9 de 32 en 80 en la primera recolección real).

Refactor: Nicolás Cano Leal / Fecha: 2026-12-05
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session, sessionmaker

from applyops.adapters.outbound.modelos_sqlalchemy import OportunidadExternaFila
from applyops.domain.errores import OportunidadExternaNoEncontradaError
from applyops.domain.scoring import Componente, Puntaje
from applyops.domain.servicios.oportunidades_externas import (
    LARGO_MAXIMO_TITULO,
    OportunidadExterna,
    OportunidadPuntuada,
)
from applyops.domain.servicios.puertos import FiltroOportunidades

# Claves por `IN (...)` al re-puntuar: lejos del límite de parámetros de SQLite y PostgreSQL.
TANDA_CLAVES = 500


class RepoOportunidadesExternasSqlAlchemy:
    """Persistencia de las oportunidades externas en cualquier motor que soporte SQLAlchemy."""

    def __init__(self, sesiones: sessionmaker[Session]) -> None:
        self._sesiones = sesiones

    def guardar(self, puntuadas: Sequence[OportunidadPuntuada]) -> int:
        if not puntuadas:
            return 0
        claves = [p.oportunidad.clave for p in puntuadas]
        with self._sesiones.begin() as sesion:
            existentes = {
                f.clave: f
                for f in sesion.scalars(
                    select(OportunidadExternaFila).where(OportunidadExternaFila.clave.in_(claves))
                )
            }
            nuevas = 0
            for puntuada in puntuadas:
                fila = existentes.get(puntuada.oportunidad.clave)
                if fila is None:
                    fila = OportunidadExternaFila(
                        clave=puntuada.oportunidad.clave,
                        vista_por_primera_vez=_a_utc(puntuada.vista_por_primera_vez),
                    )
                    sesion.add(fila)
                    existentes[fila.clave] = fila
                    nuevas += 1
                _copiar(puntuada, fila)
        return nuevas

    def marcar_vencidas(self, fuente: str, vigentes: Collection[str], momento: datetime) -> int:
        consulta = update(OportunidadExternaFila).where(
            OportunidadExternaFila.fuente == fuente,
            OportunidadExternaFila.vencida_en.is_(None),
        )
        if vigentes:
            consulta = consulta.where(OportunidadExternaFila.clave.not_in(list(vigentes)))
        with self._sesiones.begin() as sesion:
            resultado = sesion.execute(consulta.values(vencida_en=_a_utc(momento)))
        return int(getattr(resultado, "rowcount", 0) or 0)

    def listar(self, filtro: FiltroOportunidades) -> list[OportunidadPuntuada]:
        consulta = select(OportunidadExternaFila).where(
            OportunidadExternaFila.puntaje >= filtro.min_puntaje
        )
        if filtro.fuente is not None:
            consulta = consulta.where(OportunidadExternaFila.fuente == filtro.fuente)
        if not filtro.incluir_descartadas:
            consulta = consulta.where(OportunidadExternaFila.descarte.is_(None))
        if not filtro.incluir_vencidas:
            consulta = consulta.where(OportunidadExternaFila.vencida_en.is_(None))
        if filtro.vistas_desde is not None:
            consulta = consulta.where(
                OportunidadExternaFila.vista_por_primera_vez >= _a_utc(filtro.vistas_desde)
            )
        consulta = consulta.order_by(
            OportunidadExternaFila.puntaje.desc(),
            OportunidadExternaFila.cierra_en.asc().nulls_last(),
            OportunidadExternaFila.publicada_en.desc().nulls_last(),
            OportunidadExternaFila.clave,
        ).limit(filtro.limite)
        with self._sesiones() as sesion:
            return [_a_dominio(f) for f in sesion.scalars(consulta)]

    def actualizar_puntajes(self, puntajes: Mapping[str, Puntaje]) -> int:
        claves = list(puntajes)
        actualizadas = 0
        with self._sesiones.begin() as sesion:
            for i in range(0, len(claves), TANDA_CLAVES):
                tanda = claves[i : i + TANDA_CLAVES]
                consulta = select(OportunidadExternaFila).where(
                    OportunidadExternaFila.clave.in_(tanda)
                )
                for fila in sesion.scalars(consulta):
                    _copiar_puntaje(puntajes[fila.clave], fila)
                    actualizadas += 1
        return actualizadas

    def obtener(self, clave: str) -> OportunidadPuntuada:
        with self._sesiones() as sesion:
            fila = sesion.get(OportunidadExternaFila, clave)
            if fila is None:
                raise OportunidadExternaNoEncontradaError(clave)
            return _a_dominio(fila)

    def marcar_en_embudo(self, clave: str, oportunidad_id: str | None) -> None:
        with self._sesiones.begin() as sesion:
            fila = sesion.get(OportunidadExternaFila, clave)
            if fila is None:
                raise OportunidadExternaNoEncontradaError(clave)
            fila.oportunidad_embudo_id = oportunidad_id


def _copiar(puntuada: OportunidadPuntuada, fila: OportunidadExternaFila) -> None:
    o, p = puntuada.oportunidad, puntuada.puntaje
    fila.fuente = o.fuente
    fila.id_externo = o.id_externo
    fila.titulo = o.titulo[:LARGO_MAXIMO_TITULO]
    fila.descripcion = o.descripcion
    fila.comprador = o.comprador[:510]
    fila.unidad = o.unidad[:510] if o.unidad else None
    fila.region = o.region[:510] if o.region else None
    fila.tipo = o.tipo[:20] if o.tipo else None
    fila.monto = o.monto
    fila.moneda = o.moneda[:10] if o.moneda else None
    fila.publicada_en = _a_utc_o_none(o.publicada_en)
    fila.cierra_en = _a_utc_o_none(o.cierra_en)
    fila.url = o.url
    _copiar_puntaje(p, fila)
    fila.vista_por_ultima_vez = _a_utc(puntuada.vista_por_ultima_vez)
    fila.vencida_en = None  # si se guarda, la fuente la trajo: está vigente


def _copiar_puntaje(puntaje: Puntaje, fila: OportunidadExternaFila) -> None:
    fila.puntaje = puntaje.total
    fila.descarte = puntaje.descarte[:300] if puntaje.descarte else None
    fila.componentes = [_componente_a_json(c) for c in puntaje.componentes]


def _componente_a_json(c: Componente) -> dict[str, Any]:
    return {"nombre": c.nombre, "puntos": c.puntos, "maximo": c.maximo, "detalle": c.detalle}


def _a_utc(fecha: datetime) -> datetime:
    """Todo se guarda en UTC; una fecha sin zona se toma como UTC (nunca debería llegar así)."""
    return fecha.astimezone(UTC) if fecha.tzinfo else fecha.replace(tzinfo=UTC)


def _a_utc_o_none(fecha: datetime | None) -> datetime | None:
    return None if fecha is None else _a_utc(fecha)


def _con_zona(fecha: datetime | None) -> datetime | None:
    # SQLite devuelve fechas sin zona aunque se guarden con ella; todas se guardan en UTC.
    if fecha is not None and fecha.tzinfo is None:
        return fecha.replace(tzinfo=UTC)
    return fecha


def _a_dominio(fila: OportunidadExternaFila) -> OportunidadPuntuada:
    oportunidad = OportunidadExterna(
        fuente=fila.fuente,
        id_externo=fila.id_externo,
        titulo=fila.titulo,
        comprador=fila.comprador,
        url=fila.url,
        descripcion=fila.descripcion,
        unidad=fila.unidad,
        region=fila.region,
        tipo=fila.tipo,
        monto=fila.monto,
        moneda=fila.moneda,
        publicada_en=_con_zona(fila.publicada_en),
        cierra_en=_con_zona(fila.cierra_en),
    )
    puntaje = Puntaje(
        total=fila.puntaje,
        componentes=tuple(Componente(**c) for c in fila.componentes),
        descarte=fila.descarte,
    )
    return OportunidadPuntuada(
        oportunidad=oportunidad,
        puntaje=puntaje,
        vista_por_primera_vez=_con_zona(fila.vista_por_primera_vez) or fila.vista_por_primera_vez,
        vista_por_ultima_vez=_con_zona(fila.vista_por_ultima_vez) or fila.vista_por_ultima_vez,
        vencida_en=_con_zona(fila.vencida_en),
        oportunidad_embudo_id=fila.oportunidad_embudo_id,
    )
