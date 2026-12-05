"""Tablas de ApplyOps en SQLAlchemy 2 (estilo declarativo tipado).

Solo el adaptador de persistencia y Alembic importan este módulo: el dominio
no sabe que existe. Los tipos son portables (JSON genérico, no JSONB) para que
los tests de integración corran igual en SQLite y en PostgreSQL.

Tablas: `ofertas` (búsqueda de empleo), desde la 0.5.0 `prospectos` y
`oportunidades` (embudo comercial del módulo Servicios) y desde la 0.7.0
`postulaciones` (seguimiento de las ofertas que se postulan) y desde la 0.8.0
`contratos` (mantenciones del módulo Servicios, con su historial y horas en JSON) y desde
la 0.9.0 `documentos_postulacion` (CV y cartas generados, con los bytes de sus PDF) y desde la
0.10.0 `oportunidades_externas` (licitaciones y encargos freelance con su puntaje). Desde la
0.11.0 `ofertas.grupo` (empresa y título normalizados, indexado) para agrupar la misma vacante
publicada en varias fuentes. Desde la 0.15.0 `ofertas.idioma_inferido` (el idioma lo dedujo
ApplyOps del texto).

Refactor: Nicolás Cano Leal / Fecha: 2026-12-05
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    false,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from applyops.domain.dedupe import LARGO_MAXIMO_GRUPO


class Base(DeclarativeBase):
    """Base declarativa; su `metadata` la usa Alembic para autogenerar migraciones."""


class OfertaFila(Base):
    """Una oferta con su último puntaje. `clave` = `fuente:id_externo` (idempotencia)."""

    __tablename__ = "ofertas"

    clave: Mapped[str] = mapped_column(String(300), primary_key=True)
    fuente: Mapped[str] = mapped_column(String(50))
    id_externo: Mapped[str] = mapped_column(String(250))
    titulo: Mapped[str] = mapped_column(String(300))
    empresa: Mapped[str] = mapped_column(String(200))
    url: Mapped[str] = mapped_column(String(1000))
    descripcion: Mapped[str] = mapped_column(Text)
    modalidad: Mapped[str] = mapped_column(String(20))
    paises: Mapped[list[str]] = mapped_column(JSON)
    sueldo_min_usd: Mapped[int | None] = mapped_column(Integer)
    sueldo_max_usd: Mapped[int | None] = mapped_column(Integer)
    seniority: Mapped[str | None] = mapped_column(String(20))
    idioma: Mapped[str | None] = mapped_column(String(5))
    # True = el idioma lo dedujo ApplyOps del texto (`domain.idioma`); la fuente no lo publicaba.
    idioma_inferido: Mapped[bool] = mapped_column(Boolean, server_default=false())
    publicada_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Expiración que declara la fuente (None = no la informa): pasada, la oferta no se muestra.
    vence_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    puntaje: Mapped[int] = mapped_column(Integer)
    descarte: Mapped[str | None] = mapped_column(String(300))
    componentes: Mapped[list[dict[str, Any]]] = mapped_column(JSON)
    vista_en: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    actualizada_en: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # Cuándo una recolección completa de su fuente dejó de traerla (cerrada). None = vigente.
    vencida_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # `domain.dedupe.grupo_de(empresa, titulo)`: la misma vacante en varias fuentes comparte grupo.
    grupo: Mapped[str] = mapped_column(String(LARGO_MAXIMO_GRUPO), server_default="")

    __table_args__ = (
        Index("ix_ofertas_puntaje", "puntaje"),
        Index("ix_ofertas_fuente", "fuente"),
        Index("ix_ofertas_grupo", "grupo"),
    )


class OportunidadExternaFila(Base):
    """Licitación o encargo freelance de la bandeja «Licitaciones» (0.10.0), con su puntaje.

    `clave` = `fuente:id_externo`. Sin FK a `oportunidades` (el embudo): `oportunidad_embudo_id`
    solo apunta, y si esa oportunidad se borra, llevarla otra vez es posible. `monto` va tal cual
    lo publicó la fuente, en su `moneda`, sin convertir. Del comprador solo organismo, unidad y
    región: nada de las personas que publican (minimización de datos).
    """

    __tablename__ = "oportunidades_externas"

    clave: Mapped[str] = mapped_column(String(300), primary_key=True)
    fuente: Mapped[str] = mapped_column(String(50))
    id_externo: Mapped[str] = mapped_column(String(250))
    titulo: Mapped[str] = mapped_column(String(500))
    descripcion: Mapped[str] = mapped_column(Text)
    comprador: Mapped[str] = mapped_column(String(510))
    unidad: Mapped[str | None] = mapped_column(String(510))
    region: Mapped[str | None] = mapped_column(String(510))
    tipo: Mapped[str | None] = mapped_column(String(20))
    monto: Mapped[float | None] = mapped_column(Float)
    moneda: Mapped[str | None] = mapped_column(String(10))
    publicada_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cierra_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    url: Mapped[str] = mapped_column(String(1000))
    puntaje: Mapped[int] = mapped_column(Integer)
    descarte: Mapped[str | None] = mapped_column(String(300))
    componentes: Mapped[list[dict[str, Any]]] = mapped_column(JSON)
    vista_por_primera_vez: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    vista_por_ultima_vez: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # Cuándo una recolección completa de su fuente dejó de traerla. None = vigente.
    vencida_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    oportunidad_embudo_id: Mapped[str | None] = mapped_column(String(32))

    __table_args__ = (
        Index("ix_oportunidades_externas_puntaje", "puntaje"),
        Index("ix_oportunidades_externas_fuente", "fuente"),
    )


class ProspectoFila(Base):
    """Empresa y contacto comercial del embudo (datos mínimos, ADR 0003)."""

    __tablename__ = "prospectos"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    empresa: Mapped[str] = mapped_column(String(200))
    canal: Mapped[str] = mapped_column(String(20))
    contacto: Mapped[str] = mapped_column(String(200))
    cargo: Mapped[str] = mapped_column(String(200))
    rubro: Mapped[str] = mapped_column(String(100))
    pais: Mapped[str] = mapped_column(String(60))
    medio_contacto: Mapped[str] = mapped_column(String(300))
    notas: Mapped[str] = mapped_column(Text)
    creado_en: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class OportunidadFila(Base):
    """Proyecto posible con un prospecto. `historial` = cambios de etapa en JSON."""

    __tablename__ = "oportunidades"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    prospecto_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("prospectos.id", ondelete="CASCADE")
    )
    titulo: Mapped[str] = mapped_column(String(300))
    etapa: Mapped[str] = mapped_column(String(20))
    monto_estimado_usd: Mapped[int | None] = mapped_column(Integer)
    motivo_perdida: Mapped[str | None] = mapped_column(String(500))
    historial: Mapped[list[dict[str, Any]]] = mapped_column(JSON)
    # Selección de la última cotización (paquete, extras, plan, descuento). None = sin cotizar.
    cotizacion: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    creada_en: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    actualizada_en: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        Index("ix_oportunidades_etapa", "etapa"),
        Index("ix_oportunidades_prospecto_id", "prospecto_id"),
    )


class PostulacionFila(Base):
    """Seguimiento de una oferta. Sin FK a `ofertas`: la foto sobrevive si la oferta se borra.

    `oferta_clave` es UNIQUE (una postulación por oferta); `historial` = eventos en JSON.
    """

    __tablename__ = "postulaciones"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    oferta_clave: Mapped[str] = mapped_column(String(300))
    titulo: Mapped[str] = mapped_column(String(300))
    empresa: Mapped[str] = mapped_column(String(200))
    url: Mapped[str] = mapped_column(String(1000))
    estado: Mapped[str] = mapped_column(String(20))
    postulada_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    motivo_cierre: Mapped[str | None] = mapped_column(String(500))
    historial: Mapped[list[dict[str, Any]]] = mapped_column(JSON)
    creada_en: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    actualizada_en: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        UniqueConstraint("oferta_clave", name="uq_postulaciones_oferta_clave"),
        Index("ix_postulaciones_estado", "estado"),
        Index("ix_postulaciones_actualizada_en", "actualizada_en"),
    )


class DocumentoFila(Base):
    """Una versión del CV y la carta generada para una postulación, con sus PDF.

    Sin FK a `postulaciones` (igual que ellas con las ofertas): la aplicación borra los
    documentos antes que la postulación. `contenido` = lo pintado en JSON; `cv_pdf` y
    `carta_pdf` = los bytes tal como salieron, para bajar exactamente lo que se envió.
    """

    __tablename__ = "documentos_postulacion"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    postulacion_id: Mapped[str] = mapped_column(String(32))
    creado_en: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    idioma: Mapped[str] = mapped_column(String(5))
    origen: Mapped[str] = mapped_column(String(20))
    modelo: Mapped[str | None] = mapped_column(String(100))
    motivo_respaldo: Mapped[str | None] = mapped_column(String(500))
    contenido: Mapped[dict[str, Any]] = mapped_column(JSON)
    hechos_citados: Mapped[list[str]] = mapped_column(JSON)
    cv_pdf: Mapped[bytes] = mapped_column(LargeBinary)
    carta_pdf: Mapped[bytes] = mapped_column(LargeBinary)

    __table_args__ = (Index("ix_documentos_postulacion_postulacion_id", "postulacion_id"),)


class ContratoFila(Base):
    """Mantención pactada con un cliente. Sin FK: el borrado del prospecto lo hace la app.

    Guarda la FOTO del plan (clave, nombre, precio y horas) y la empresa; `historial` =
    eventos con fecha efectiva y `horas` = registros de horas, ambos en JSON.
    """

    __tablename__ = "contratos"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    oportunidad_id: Mapped[str] = mapped_column(String(32))
    prospecto_id: Mapped[str] = mapped_column(String(32))
    empresa: Mapped[str] = mapped_column(String(200))
    plan_clave: Mapped[str] = mapped_column(String(30))
    plan_nombre: Mapped[str] = mapped_column(String(100))
    precio_mensual_usd: Mapped[int] = mapped_column(Integer)
    horas_mes: Mapped[float] = mapped_column(Float)
    inicio: Mapped[date] = mapped_column(Date)
    fin: Mapped[date | None] = mapped_column(Date)
    estado: Mapped[str] = mapped_column(String(20))
    motivo_termino: Mapped[str | None] = mapped_column(String(500))
    historial: Mapped[list[dict[str, Any]]] = mapped_column(JSON)
    horas: Mapped[list[dict[str, Any]]] = mapped_column(JSON)
    creado_en: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    actualizado_en: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        Index("ix_contratos_oportunidad_id", "oportunidad_id"),
        Index("ix_contratos_prospecto_id", "prospecto_id"),
        Index("ix_contratos_estado", "estado"),
    )
