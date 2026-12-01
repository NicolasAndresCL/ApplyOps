"""Esquemas de salida de la API: son el contrato publicado en `/docs`.

Se separan de las dataclasses del dominio a propósito: el dominio puede
cambiar por dentro sin romper a los clientes (la UI NiceGUI, n8n), y un cambio
acá es un cambio de contrato que se versiona.

Desde la 0.5.0 incluye el contrato del embudo comercial (prospectos y
oportunidades con sus etapas siguientes e historial) y desde la 0.6.0 el del
cotizador (catálogo, selección y cotización explicada) y desde la 0.7.0 el del
seguimiento de postulaciones (estado, siguientes, seguimiento y resumen semanal).

Refactor: Nicolás Cano Leal / Fecha: 2026-12-01
"""

from __future__ import annotations

from dataclasses import asdict
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from applyops.application.postulaciones import PostulacionConSeguimiento
from applyops.application.recolectar import ResumenRecoleccion
from applyops.application.registrar_manual import DatosOfertaManual
from applyops.application.servicios.embudo import DatosProspecto, OportunidadConProspecto
from applyops.domain.oferta import Modalidad, Seniority
from applyops.domain.postulaciones import EstadoPostulacion, ResumenSemanal
from applyops.domain.scoring import OfertaPuntuada
from applyops.domain.servicios.cotizacion import (
    DESCUENTO_MAXIMO_PCT,
    Catalogo,
    Cotizacion,
    SeleccionCotizacion,
)
from applyops.domain.servicios.embudo import ORDEN_ETAPAS, Canal, Etapa, Prospecto

# Orden en que la API lista los estados siguientes: el del enum, de guardada a retirada.
ORDEN_ESTADOS: tuple[EstadoPostulacion, ...] = tuple(EstadoPostulacion)


class OfertaManualEntrada(BaseModel):
    """Oferta copiada a mano de un portal sin API. URL, título, empresa y texto son obligatorios."""

    url: str = Field(min_length=10, max_length=1000, pattern=r"^https?://\S+$")
    titulo: str = Field(min_length=2, max_length=300)
    empresa: str = Field(min_length=1, max_length=200)
    descripcion: str = Field(min_length=20, max_length=50_000)
    modalidad: Modalidad = Modalidad.DESCONOCIDA
    paises: list[str] = Field(default_factory=list, max_length=20)
    sueldo_min_usd: int | None = Field(default=None, ge=0, le=100_000)
    sueldo_max_usd: int | None = Field(default=None, ge=0, le=100_000)
    seniority: Seniority | None = None
    idioma: Literal["es", "en", "pt"] | None = None

    def a_datos(self) -> DatosOfertaManual:
        return DatosOfertaManual(
            url=self.url,
            titulo=self.titulo,
            empresa=self.empresa,
            descripcion=self.descripcion,
            modalidad=self.modalidad,
            paises=tuple(self.paises),
            sueldo_min_usd=self.sueldo_min_usd,
            sueldo_max_usd=self.sueldo_max_usd,
            seniority=self.seniority,
            idioma=self.idioma,
        )


class ComponenteSalida(BaseModel):
    nombre: str
    puntos: float
    maximo: float
    detalle: str


class OfertaResumenSalida(BaseModel):
    """Fila de la bandeja: lo necesario para decidir si abrir la oferta."""

    clave: str
    fuente: str
    titulo: str
    empresa: str
    url: str
    modalidad: str
    paises: list[str]
    sueldo_min_usd: int | None
    sueldo_max_usd: int | None
    seniority: str | None
    idioma: str | None
    publicada_en: datetime | None
    puntaje: int
    descarte: str | None
    vista_en: datetime
    vencida_en: datetime | None = None

    @classmethod
    def desde(cls, p: OfertaPuntuada) -> OfertaResumenSalida:
        o = p.oferta
        return cls(
            clave=o.clave,
            fuente=o.fuente,
            titulo=o.titulo,
            empresa=o.empresa,
            url=o.url,
            modalidad=o.modalidad.value,
            paises=list(o.paises),
            sueldo_min_usd=o.sueldo_min_usd,
            sueldo_max_usd=o.sueldo_max_usd,
            seniority=o.seniority.value if o.seniority else None,
            idioma=o.idioma,
            publicada_en=o.publicada_en,
            puntaje=p.puntaje.total,
            descarte=p.puntaje.descarte,
            vista_en=p.vista_en,
            vencida_en=p.vencida_en,
        )


class OfertaDetalleSalida(OfertaResumenSalida):
    """Detalle: suma la descripción y el desglose del puntaje."""

    descripcion: str
    componentes: list[ComponenteSalida]

    @classmethod
    def desde(cls, p: OfertaPuntuada) -> OfertaDetalleSalida:
        base = OfertaResumenSalida.desde(p).model_dump()
        return cls(
            **base,
            descripcion=p.oferta.descripcion,
            componentes=[
                ComponenteSalida(
                    nombre=c.nombre, puntos=round(c.puntos, 2), maximo=c.maximo, detalle=c.detalle
                )
                for c in p.puntaje.componentes
            ],
        )


class ResultadoFuenteSalida(BaseModel):
    fuente: str
    encontradas: int
    nuevas: int
    error: str | None
    vencidas: int = 0


class ResumenRecoleccionSalida(BaseModel):
    inicio: datetime
    fin: datetime
    total_nuevas: int
    resultados: list[ResultadoFuenteSalida]

    @classmethod
    def desde(cls, r: ResumenRecoleccion) -> ResumenRecoleccionSalida:
        return cls(
            inicio=r.inicio,
            fin=r.fin,
            total_nuevas=r.total_nuevas,
            resultados=[
                ResultadoFuenteSalida(
                    fuente=x.fuente,
                    encontradas=x.encontradas,
                    nuevas=x.nuevas,
                    error=x.error,
                    vencidas=x.vencidas,
                )
                for x in r.resultados
            ],
        )


class ProspectoEntrada(BaseModel):
    """Empresa y contacto comercial. Solo datos de trabajo (ADR 0003)."""

    empresa: str = Field(min_length=1, max_length=200)
    canal: Canal = Canal.OTRO
    contacto: str = Field(default="", max_length=200)
    cargo: str = Field(default="", max_length=200)
    rubro: str = Field(default="", max_length=100)
    pais: str = Field(default="Chile", max_length=60)
    medio_contacto: str = Field(default="", max_length=300)
    notas: str = Field(default="", max_length=5_000)

    def a_datos(self) -> DatosProspecto:
        return DatosProspecto(**self.model_dump())


class ProspectoSalida(BaseModel):
    id: str
    empresa: str
    canal: str
    contacto: str
    cargo: str
    rubro: str
    pais: str
    medio_contacto: str
    notas: str
    creado_en: datetime

    @classmethod
    def desde(cls, p: Prospecto) -> ProspectoSalida:
        return cls(
            id=p.id,
            empresa=p.empresa,
            canal=p.canal.value,
            contacto=p.contacto,
            cargo=p.cargo,
            rubro=p.rubro,
            pais=p.pais,
            medio_contacto=p.medio_contacto,
            notas=p.notas,
            creado_en=p.creado_en,
        )


class OportunidadEntrada(BaseModel):
    prospecto_id: str = Field(min_length=1, max_length=32)
    titulo: str = Field(min_length=2, max_length=300)
    monto_estimado_usd: int | None = Field(default=None, ge=0, le=1_000_000)


class CambioEtapaEntrada(BaseModel):
    """Paso a otra etapa. `motivo` es obligatorio al pasar a «perdido»."""

    etapa: Etapa
    motivo: str | None = Field(default=None, max_length=500)
    nota: str = Field(default="", max_length=1_000)


class CambioEtapaSalida(BaseModel):
    desde: str
    hacia: str
    momento: datetime
    nota: str


class SeleccionEntrada(BaseModel):
    """Qué se cotiza: claves del catálogo. Un extra puede repetirse (dos integraciones)."""

    paquete: str = Field(min_length=1, max_length=40)
    extras: list[str] = Field(default_factory=list, max_length=10)
    plan: str | None = Field(default=None, max_length=40)
    descuento_pct: int = Field(default=0, ge=0, le=DESCUENTO_MAXIMO_PCT)

    def a_dominio(self) -> SeleccionCotizacion:
        return SeleccionCotizacion(
            paquete=self.paquete,
            extras=tuple(self.extras),
            plan=self.plan or None,
            descuento_pct=self.descuento_pct,
        )

    @classmethod
    def desde(cls, s: SeleccionCotizacion) -> SeleccionEntrada:
        return cls(
            paquete=s.paquete, extras=list(s.extras), plan=s.plan, descuento_pct=s.descuento_pct
        )


class PaqueteSalida(BaseModel):
    clave: str
    nombre: str
    precio_usd: int
    horas_min: int
    horas_max: int
    semanas: str
    incluye: list[str]


class ExtraSalida(BaseModel):
    clave: str
    nombre: str
    precio_usd: int
    horas: int


class PlanSalida(BaseModel):
    clave: str
    nombre: str
    precio_mensual_usd: int
    horas_mes: float
    incluye: list[str]


class HitoSalida(BaseModel):
    nombre: str
    porcentaje: int


class CatalogoSalida(BaseModel):
    moneda: str
    tarifa_hora_usd: int
    tarifa_minima_usd: int
    hitos: list[HitoSalida]
    paquetes: list[PaqueteSalida]
    extras: list[ExtraSalida]
    planes: list[PlanSalida]

    @classmethod
    def desde(cls, c: Catalogo) -> CatalogoSalida:
        return cls(
            moneda=c.moneda,
            tarifa_hora_usd=c.tarifa_hora_usd,
            tarifa_minima_usd=c.tarifa_minima_usd,
            hitos=[HitoSalida(nombre=h.nombre, porcentaje=h.porcentaje) for h in c.hitos],
            paquetes=[
                PaqueteSalida(**{**asdict(p), "incluye": list(p.incluye)}) for p in c.paquetes
            ],
            extras=[ExtraSalida(**asdict(e)) for e in c.extras],
            planes=[PlanSalida(**{**asdict(p), "incluye": list(p.incluye)}) for p in c.planes],
        )


class LineaSalida(BaseModel):
    concepto: str
    monto_usd: int
    horas: int


class CuotaSalida(BaseModel):
    nombre: str
    porcentaje: int
    monto_usd: int


class CotizacionSalida(BaseModel):
    """Cotización explicada: líneas, hitos de pago, horas y tarifa efectiva en el peor caso."""

    seleccion: SeleccionEntrada
    lineas: list[LineaSalida]
    subtotal_usd: int
    descuento_usd: int
    total_desarrollo_usd: int
    hitos: list[CuotaSalida]
    horas_min: int
    horas_max: int
    tarifa_efectiva_usd: float
    plan: PlanSalida | None
    mensual_usd: int
    primer_anio_usd: int
    advertencias: list[str]

    @classmethod
    def desde(cls, c: Cotizacion) -> CotizacionSalida:
        return cls(
            seleccion=SeleccionEntrada.desde(c.seleccion),
            lineas=[LineaSalida(**asdict(x)) for x in c.lineas],
            subtotal_usd=c.subtotal_usd,
            descuento_usd=c.descuento_usd,
            total_desarrollo_usd=c.total_desarrollo_usd,
            hitos=[CuotaSalida(**asdict(h)) for h in c.hitos],
            horas_min=c.horas_min,
            horas_max=c.horas_max,
            tarifa_efectiva_usd=c.tarifa_efectiva_usd,
            plan=PlanSalida(**{**asdict(c.plan), "incluye": list(c.plan.incluye)})
            if c.plan
            else None,
            mensual_usd=c.mensual_usd,
            primer_anio_usd=c.primer_anio_usd,
            advertencias=list(c.advertencias),
        )


class OportunidadSalida(BaseModel):
    """Oportunidad con su prospecto y las etapas a las que puede pasar (la UI no las deduce)."""

    id: str
    titulo: str
    etapa: str
    siguientes: list[str]
    monto_estimado_usd: int | None
    motivo_perdida: str | None
    creada_en: datetime
    actualizada_en: datetime
    historial: list[CambioEtapaSalida]
    prospecto: ProspectoSalida
    seleccion: SeleccionEntrada | None = None

    @classmethod
    def desde(cls, x: OportunidadConProspecto) -> OportunidadSalida:
        o = x.oportunidad
        return cls(
            id=o.id,
            titulo=o.titulo,
            etapa=o.etapa.value,
            siguientes=[e.value for e in ORDEN_ETAPAS if e in o.siguientes],
            monto_estimado_usd=o.monto_estimado_usd,
            motivo_perdida=o.motivo_perdida,
            creada_en=o.creada_en,
            actualizada_en=o.actualizada_en,
            historial=[
                CambioEtapaSalida(
                    desde=c.desde.value, hacia=c.hacia.value, momento=c.momento, nota=c.nota
                )
                for c in o.historial
            ],
            prospecto=ProspectoSalida.desde(x.prospecto),
            seleccion=SeleccionEntrada.desde(o.seleccion) if o.seleccion else None,
        )


class PostulacionEntrada(BaseModel):
    """Empieza a seguir una oferta de la bandeja; nace «guardada»."""

    oferta_clave: str = Field(min_length=1, max_length=300)
    nota: str = Field(default="", max_length=1_000)


class CambioEstadoEntrada(BaseModel):
    """Paso a otro estado. `motivo` es opcional y solo se guarda al rechazar o retirar."""

    destino: EstadoPostulacion
    nota: str = Field(default="", max_length=1_000)
    motivo: str | None = Field(default=None, max_length=500)


class NotaEntrada(BaseModel):
    texto: str = Field(min_length=1, max_length=1_000)


class EventoSalida(BaseModel):
    momento: datetime
    desde: str
    hacia: str
    nota: str


class PostulacionSalida(BaseModel):
    """Postulación con los estados a los que puede pasar (la UI no los deduce) y su seguimiento."""

    id: str
    oferta_clave: str
    titulo: str
    empresa: str
    url: str
    estado: str
    siguientes: list[str]
    cerrada: bool
    postulada_en: datetime | None
    motivo_cierre: str | None
    creada_en: datetime
    actualizada_en: datetime
    proximo_seguimiento: datetime | None
    toca_seguimiento: bool
    historial: list[EventoSalida]

    @classmethod
    def desde(cls, x: PostulacionConSeguimiento) -> PostulacionSalida:
        p = x.postulacion
        return cls(
            id=p.id,
            oferta_clave=p.oferta_clave,
            titulo=p.titulo,
            empresa=p.empresa,
            url=p.url,
            estado=p.estado.value,
            siguientes=[e.value for e in ORDEN_ESTADOS if e in p.siguientes],
            cerrada=p.cerrada,
            postulada_en=p.postulada_en,
            motivo_cierre=p.motivo_cierre,
            creada_en=p.creada_en,
            actualizada_en=p.actualizada_en,
            proximo_seguimiento=x.proximo_seguimiento,
            toca_seguimiento=x.toca_seguimiento,
            historial=[
                EventoSalida(
                    momento=e.momento, desde=e.desde.value, hacia=e.hacia.value, nota=e.nota
                )
                for e in p.historial
            ],
        )


class ResumenSemanalSalida(BaseModel):
    """Lo hecho en la semana [inicio, fin) contra la meta; `tasa_respuesta` null = sin datos."""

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
    tasa_respuesta: float | None

    @classmethod
    def desde(cls, r: ResumenSemanal) -> ResumenSemanalSalida:
        return cls(**asdict(r))


class ErrorSalida(BaseModel):
    codigo: str
    mensaje: str


class RespuestaError(BaseModel):
    """Forma única de todo error de la API: `{"error": {"codigo", "mensaje"}}`."""

    error: ErrorSalida
