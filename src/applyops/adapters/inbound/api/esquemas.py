"""Esquemas de salida de la API: son el contrato publicado en `/docs`.

Se separan de las dataclasses del dominio a propósito: el dominio puede
cambiar por dentro sin romper a los clientes (la UI NiceGUI, n8n), y un cambio
acá es un cambio de contrato que se versiona.

Desde la 0.5.0 incluye el contrato del embudo comercial (prospectos y
oportunidades con sus etapas siguientes e historial) y desde la 0.6.0 el del
cotizador (catálogo, selección y cotización explicada) y desde la 0.7.0 el del
seguimiento de postulaciones (estado, siguientes, seguimiento y resumen semanal) y desde la
0.8.0 el de los contratos de mantención (estado, plan, historial, horas) y las métricas y desde
la 0.9.0 el del CV y la carta adaptados (versión generada con su contenido, sin los bytes de los
PDF, y estado del redactor) y desde la 0.10.0 el de las oportunidades externas (bandeja, detalle con
desglose, fuentes, resumen de la recolección y los ids que deja «Llevar al embudo»). Desde la
0.11.0 las ofertas traen `tambien_en` (la misma vacante en otras fuentes) y `GET /fuentes` el
estado de cada fuente de ofertas: si está habilitada, su última recolección y su circuito. Desde la
0.12.0, el resumen diario que lee n8n (`GET /avisos/diario`): secciones con sus elementos, totales,
`hay_novedades` y el `texto` listo para Telegram. Desde la 0.15.0 las ofertas traen
`idioma_inferido` (el idioma lo dedujo ApplyOps del texto porque la fuente no lo publicaba).

Refactor: Nicolás Cano Leal / Fecha: 2026-12-05
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field

from applyops.application.documentos import EstadoRedactor
from applyops.application.postulaciones import PostulacionConSeguimiento
from applyops.application.recolectar import EstadoFuente, ResumenRecoleccion
from applyops.application.registrar_manual import DatosOfertaManual
from applyops.application.servicios.contratos import ContratoConResumen
from applyops.application.servicios.embudo import DatosProspecto, OportunidadConProspecto
from applyops.application.servicios.oportunidades_externas import (
    EstadoFuenteOportunidades,
    OportunidadConPlazo,
    ResultadoFuenteOportunidades,
    ResumenRecoleccionOportunidades,
)
from applyops.domain.avisos import ElementoAviso, ResumenDiario, SeccionAviso
from applyops.domain.cv import DocumentoGenerado
from applyops.domain.dedupe import OfertaAgrupada, OtraPublicacion
from applyops.domain.oferta import Modalidad, Seniority
from applyops.domain.postulaciones import EstadoPostulacion, ResumenSemanal
from applyops.domain.scoring import OfertaPuntuada
from applyops.domain.servicios.contratos import (
    HORAS_MAX_REGISTRO,
    EstadoContrato,
    PuntoMrr,
    ResumenHorasMes,
)
from applyops.domain.servicios.cotizacion import (
    DESCUENTO_MAXIMO_PCT,
    Catalogo,
    Cotizacion,
    SeleccionCotizacion,
)
from applyops.domain.servicios.embudo import ORDEN_ETAPAS, Canal, Etapa, Prospecto
from applyops.domain.servicios.metricas import MetricasSemana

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


class PublicacionSalida(BaseModel):
    """La misma vacante publicada en otra fuente (deduplicación, 0.11.0)."""

    fuente: str
    clave: str
    url: str

    @classmethod
    def desde(cls, o: OtraPublicacion) -> PublicacionSalida:
        return cls(fuente=o.fuente, clave=o.clave, url=o.url)


class OfertaResumenSalida(BaseModel):
    """Fila de la bandeja: lo necesario para decidir si abrir la oferta.

    `tambien_en` lista dónde más aparece la misma vacante (vacía si solo está en una fuente).
    """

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
    # True = ApplyOps dedujo el idioma del texto (la fuente no lo publicaba): puede equivocarse.
    idioma_inferido: bool = False
    publicada_en: datetime | None
    puntaje: int
    descarte: str | None
    vista_en: datetime
    vencida_en: datetime | None = None
    tambien_en: list[PublicacionSalida] = Field(default_factory=list)

    @classmethod
    def desde(
        cls, p: OfertaPuntuada, tambien_en: Sequence[OtraPublicacion] = ()
    ) -> OfertaResumenSalida:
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
            idioma_inferido=o.idioma_inferido,
            publicada_en=o.publicada_en,
            puntaje=p.puntaje.total,
            descarte=p.puntaje.descarte,
            vista_en=p.vista_en,
            vencida_en=p.vencida_en,
            tambien_en=[PublicacionSalida.desde(x) for x in tambien_en],
        )

    @classmethod
    def desde_agrupada(cls, a: OfertaAgrupada) -> OfertaResumenSalida:
        return cls.desde(a.representante, a.tambien_en)


class OfertaDetalleSalida(OfertaResumenSalida):
    """Detalle: suma la descripción y el desglose del puntaje."""

    descripcion: str
    componentes: list[ComponenteSalida]

    @classmethod
    def desde(
        cls, p: OfertaPuntuada, tambien_en: Sequence[OtraPublicacion] = ()
    ) -> OfertaDetalleSalida:
        base = OfertaResumenSalida.desde(p, tambien_en).model_dump()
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

    @classmethod
    def desde_agrupada(cls, a: OfertaAgrupada) -> OfertaDetalleSalida:
        return cls.desde(a.representante, a.tambien_en)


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


class CircuitoSalida(BaseModel):
    """Estado del circuit breaker de una fuente: `cerrado` (corre) o `abierto` (se salta)."""

    estado: Literal["cerrado", "abierto"]
    hasta: datetime | None
    fallos_seguidos: int


class UltimaRecoleccionFuenteSalida(BaseModel):
    """Lo que dejó la fuente en el último ciclo que corrió en este proceso."""

    encontradas: int
    nuevas: int
    vencidas: int
    error: str | None
    en: datetime


class FuenteOfertasSalida(BaseModel):
    """Una fuente de ofertas: si está habilitada, su última recolección y su circuito."""

    nombre: str
    habilitada: bool
    ultima_recoleccion: UltimaRecoleccionFuenteSalida | None
    circuito: CircuitoSalida

    @classmethod
    def desde(cls, e: EstadoFuente) -> FuenteOfertasSalida:
        ultima = None
        if e.ultima is not None and e.ultima_en is not None:
            ultima = UltimaRecoleccionFuenteSalida(
                encontradas=e.ultima.encontradas,
                nuevas=e.ultima.nuevas,
                vencidas=e.ultima.vencidas,
                error=e.ultima.error,
                en=e.ultima_en,
            )
        return cls(
            nombre=e.nombre,
            habilitada=e.habilitada,
            ultima_recoleccion=ultima,
            circuito=CircuitoSalida(
                estado="abierto" if e.circuito_abierto_hasta else "cerrado",
                hasta=e.circuito_abierto_hasta,
                fallos_seguidos=e.fallos_seguidos,
            ),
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


class GenerarDocumentosEntrada(BaseModel):
    """Cuerpo (opcional) de la generación: sin `idioma`, el de la oferta; `usar_claude` lo apaga."""

    idioma: Literal["es", "en"] | None = None
    usar_claude: bool = True


class LogroCvSalida(BaseModel):
    id: str
    texto: str
    grupo: str | None


class ExperienciaCvSalida(BaseModel):
    id: str
    empresa: str
    cargo: str
    periodo: str
    contexto: str | None
    destacado: str | None
    logros: list[LogroCvSalida]
    stack: list[str]


class ProyectoCvSalida(BaseModel):
    id: str
    nombre: str
    descripcion: str | None
    url: str | None
    logros: list[LogroCvSalida]
    tecnologias: list[str]


class GrupoHabilidadesSalida(BaseModel):
    categoria: str
    items: list[str]


class CartaSalida(BaseModel):
    empresa: str
    cargo: str
    saludo: str
    parrafos: list[str]
    despedida: str
    firma: str
    fecha: str


class ContenidoSalida(BaseModel):
    """Todo lo que se pintó en el CV y la carta, ya en el idioma elegido (sin los bytes)."""

    idioma: str
    nombre: str
    titular: str
    ubicacion: str
    email: str
    telefono: str
    enlaces: list[str]
    resumen: str
    experiencias: list[ExperienciaCvSalida]
    proyectos: list[ProyectoCvSalida]
    habilidades: list[GrupoHabilidadesSalida]
    formacion: list[str]
    idiomas: list[str]
    certificaciones: list[str]
    carta: CartaSalida


class DocumentoSalida(BaseModel):
    """Una versión generada. Los PDF se bajan aparte (`/documentos/{id}/cv.pdf` y `/carta.pdf`).

    `origen` es «claude» o «plantilla»; con plantilla, `motivo_respaldo` dice por qué.
    """

    id: str
    postulacion_id: str
    creado_en: datetime
    idioma: str
    origen: str
    modelo: str | None
    motivo_respaldo: str | None
    hechos_citados: list[str]
    contenido: ContenidoSalida

    @classmethod
    def desde(cls, d: DocumentoGenerado) -> DocumentoSalida:
        return cls(
            id=d.id,
            postulacion_id=d.postulacion_id,
            creado_en=d.creado_en,
            idioma=d.idioma.value,
            origen=d.origen.value,
            modelo=d.modelo,
            motivo_respaldo=d.motivo_respaldo,
            hechos_citados=list(d.hechos_citados),
            contenido=ContenidoSalida.model_validate(d.contenido.a_dict()),
        )


class EstadoRedactorSalida(BaseModel):
    """Qué se usaría hoy: si hay perfil del CV y si redacta Claude o la plantilla."""

    perfil_configurado: bool
    redactor: Literal["claude", "plantilla"]
    modelo: str | None
    problema: str | None

    @classmethod
    def desde(cls, e: EstadoRedactor) -> EstadoRedactorSalida:
        return cls(
            perfil_configurado=e.perfil_configurado,
            redactor="claude" if e.redactor == "claude" else "plantilla",
            modelo=e.modelo,
            problema=e.problema,
        )


class ContratoEntrada(BaseModel):
    """Abre la mantención de una oportunidad ganada. Sin `plan`, el de su cotización."""

    oportunidad_id: str = Field(min_length=1, max_length=32)
    plan: str | None = Field(default=None, max_length=40)
    inicio: date | None = None


class CambioEstadoContratoEntrada(BaseModel):
    """Paso a otro estado (`activo` desde pausado = reanudar); `motivo` obligatorio al terminar."""

    destino: EstadoContrato
    fecha: date | None = None
    motivo: str | None = Field(default=None, max_length=500)
    nota: str = Field(default="", max_length=1_000)


class CambioPlanEntrada(BaseModel):
    plan: str = Field(min_length=1, max_length=40)
    fecha: date | None = None
    nota: str = Field(default="", max_length=1_000)


class HorasEntrada(BaseModel):
    fecha: date | None = None
    horas: float = Field(gt=0, le=HORAS_MAX_REGISTRO)
    nota: str = Field(default="", max_length=1_000)


class EventoContratoSalida(BaseModel):
    fecha: date
    tipo: str
    estado_resultante: str
    precio_mensual_usd: int
    plan_clave: str
    plan_nombre: str
    horas_mes: float
    nota: str


class RegistroHorasSalida(BaseModel):
    fecha: date
    horas: float
    nota: str


class ResumenHorasSalida(BaseModel):
    """Horas del mes contra el plan; `tarifa_efectiva_usd` null = sin horas (sin datos)."""

    horas_usadas: float
    horas_plan: float
    excedidas: bool
    tarifa_efectiva_usd: float | None
    bajo_minimo: bool

    @classmethod
    def desde(cls, r: ResumenHorasMes) -> ResumenHorasSalida:
        return cls(**asdict(r))


class ContratoSalida(BaseModel):
    """Contrato con los estados a los que puede pasar y las horas del mes en curso."""

    id: str
    oportunidad_id: str
    prospecto_id: str
    empresa: str
    plan_clave: str
    plan_nombre: str
    precio_mensual_usd: int
    horas_mes: float
    inicio: date
    fin: date | None
    estado: str
    motivo_termino: str | None
    creado_en: datetime
    actualizado_en: datetime
    siguientes: list[str]
    resumen_horas_mes: ResumenHorasSalida
    historial: list[EventoContratoSalida]
    horas: list[RegistroHorasSalida]

    @classmethod
    def desde(cls, x: ContratoConResumen) -> ContratoSalida:
        c = x.contrato
        return cls(
            id=c.id,
            oportunidad_id=c.oportunidad_id,
            prospecto_id=c.prospecto_id,
            empresa=c.empresa,
            plan_clave=c.plan_clave,
            plan_nombre=c.plan_nombre,
            precio_mensual_usd=c.precio_mensual_usd,
            horas_mes=c.horas_mes,
            inicio=c.inicio,
            fin=c.fin,
            estado=c.estado.value,
            motivo_termino=c.motivo_termino,
            creado_en=c.creado_en,
            actualizado_en=c.actualizado_en,
            siguientes=[e.value for e in x.siguientes],
            resumen_horas_mes=ResumenHorasSalida.desde(x.resumen_horas),
            historial=[
                EventoContratoSalida(
                    fecha=e.fecha,
                    tipo=e.tipo.value,
                    estado_resultante=e.estado_resultante.value,
                    precio_mensual_usd=e.precio_mensual_usd,
                    plan_clave=e.plan_clave,
                    plan_nombre=e.plan_nombre,
                    horas_mes=e.horas_mes,
                    nota=e.nota,
                )
                for e in c.historial
            ],
            horas=[RegistroHorasSalida(fecha=r.fecha, horas=r.horas, nota=r.nota) for r in c.horas],
        )


class ContratoSenaladoSalida(BaseModel):
    contrato_id: str
    empresa: str


class MetricasServiciosSalida(BaseModel):
    """Métricas de la semana [inicio, fin) y foto a hoy de MRR, capacidad y horas."""

    inicio: datetime
    fin: datetime
    contactos: int
    reuniones: int
    propuestas: int
    ganadas: int
    perdidas: int
    facturado_desarrollo_usd: int
    altas: int
    bajas: int
    mrr_usd: int
    clientes_mantencion: int
    meta_mrr_usd: int
    meta_clientes_mantencion: int
    meta_contactos_semana: int
    en_meta_contactos: bool
    avisos_capacidad: list[str]
    contratos_horas_excedidas: list[ContratoSenaladoSalida]
    contratos_bajo_minimo: list[ContratoSenaladoSalida]

    @classmethod
    def desde(cls, m: MetricasSemana) -> MetricasServiciosSalida:
        return cls(**asdict(m))


class PuntoMrrSalida(BaseModel):
    mes: str
    mrr_usd: int

    @classmethod
    def desde(cls, p: PuntoMrr) -> PuntoMrrSalida:
        return cls(mes=p.mes, mrr_usd=p.mrr_usd)


class OportunidadExternaResumenSalida(BaseModel):
    """Fila de la bandeja «Licitaciones»: lo necesario para decidir si abrir la oportunidad.

    `monto` va tal cual lo publicó la fuente, en su `moneda` (CLP, CLF = UF, USD…), sin convertir.
    `dias_al_cierre` lo calcula el servidor (None sin fecha de cierre; negativo si ya pasó).
    """

    clave: str
    fuente: str
    titulo: str
    comprador: str
    region: str | None
    tipo: str | None
    monto: float | None
    moneda: str | None
    publicada_en: datetime | None
    cierra_en: datetime | None
    dias_al_cierre: int | None
    url: str
    puntaje: int
    descarte: str | None
    vista_por_primera_vez: datetime
    vista_por_ultima_vez: datetime
    vencida: bool
    oportunidad_embudo_id: str | None

    @classmethod
    def desde(cls, x: OportunidadConPlazo) -> OportunidadExternaResumenSalida:
        p = x.puntuada
        o = p.oportunidad
        return cls(
            clave=o.clave,
            fuente=o.fuente,
            titulo=o.titulo,
            comprador=o.comprador,
            region=o.region,
            tipo=o.tipo,
            monto=o.monto,
            moneda=o.moneda,
            publicada_en=o.publicada_en,
            cierra_en=o.cierra_en,
            dias_al_cierre=x.dias_al_cierre,
            url=o.url,
            puntaje=p.puntaje.total,
            descarte=p.puntaje.descarte,
            vista_por_primera_vez=p.vista_por_primera_vez,
            vista_por_ultima_vez=p.vista_por_ultima_vez,
            vencida=p.vencida,
            oportunidad_embudo_id=p.oportunidad_embudo_id,
        )


class OportunidadExternaDetalleSalida(OportunidadExternaResumenSalida):
    """Detalle: suma la unidad compradora, la descripción y el desglose del puntaje."""

    unidad: str | None
    descripcion: str
    componentes: list[ComponenteSalida]

    @classmethod
    def desde(cls, x: OportunidadConPlazo) -> OportunidadExternaDetalleSalida:
        base = OportunidadExternaResumenSalida.desde(x)
        o = x.puntuada.oportunidad
        return cls(
            **base.model_dump(),
            unidad=o.unidad,
            descripcion=o.descripcion,
            componentes=[ComponenteSalida(**asdict(c)) for c in x.puntuada.puntaje.componentes],
        )


class ResultadoFuenteOportunidadesSalida(BaseModel):
    """Qué dejó una fuente en el ciclo. `estado`: ok, parcial, error o no_configurada."""

    fuente: str
    estado: str
    encontradas: int
    nuevas: int
    actualizadas: int
    vencidas: int
    detalle: str

    @classmethod
    def desde(cls, r: ResultadoFuenteOportunidades) -> ResultadoFuenteOportunidadesSalida:
        return cls(**asdict(r))


class ResumenRecoleccionOportunidadesSalida(BaseModel):
    inicio: datetime
    fin: datetime
    total_nuevas: int
    resultados: list[ResultadoFuenteOportunidadesSalida]

    @classmethod
    def desde(cls, r: ResumenRecoleccionOportunidades) -> ResumenRecoleccionOportunidadesSalida:
        return cls(
            inicio=r.inicio,
            fin=r.fin,
            total_nuevas=r.total_nuevas,
            resultados=[ResultadoFuenteOportunidadesSalida.desde(x) for x in r.resultados],
        )


class FuenteOportunidadesSalida(BaseModel):
    """Una fuente de oportunidades: si está configurada y qué pasó la última vez que corrió."""

    nombre: str
    configurada: bool
    ultima_recoleccion: ResultadoFuenteOportunidadesSalida | None
    ultima_recoleccion_en: datetime | None

    @classmethod
    def desde(cls, e: EstadoFuenteOportunidades) -> FuenteOportunidadesSalida:
        return cls(
            nombre=e.nombre,
            configurada=e.configurada,
            ultima_recoleccion=(
                ResultadoFuenteOportunidadesSalida.desde(e.ultima) if e.ultima else None
            ),
            ultima_recoleccion_en=e.ultima_en,
        )


class LlevadaAlEmbudoSalida(BaseModel):
    """Los ids que quedaron en el embudo tras «Llevar al embudo»."""

    prospecto_id: str
    oportunidad_id: str


class ErrorSalida(BaseModel):
    codigo: str
    mensaje: str


class RespuestaError(BaseModel):
    """Forma única de todo error de la API: `{"error": {"codigo", "mensaje"}}`."""

    error: ErrorSalida


class ElementoAvisoSalida(BaseModel):
    """Una línea del resumen: `puntaje` en ofertas y oportunidades, `desde` en seguimientos."""

    referencia: str
    titulo: str
    origen: str
    url: str
    puntaje: int | None
    desde: datetime | None

    @classmethod
    def desde_dominio(cls, e: ElementoAviso) -> ElementoAvisoSalida:
        return cls(**asdict(e))


class SeccionAvisoSalida(BaseModel):
    """`ofertas`, `seguimientos` u `oportunidades`: los primeros `tope` y el total."""

    clave: str
    titulo: str
    total: int
    elementos: list[ElementoAvisoSalida]

    @classmethod
    def desde(cls, s: SeccionAviso) -> SeccionAvisoSalida:
        return cls(
            clave=s.clave,
            titulo=s.titulo,
            total=s.total,
            elementos=[ElementoAvisoSalida.desde_dominio(e) for e in s.elementos],
        )


class ResumenDiarioSalida(BaseModel):
    """Lo que n8n lee cada mañana. Si `hay_novedades` es falso, no hace falta mandar nada."""

    generado_en: datetime
    desde: datetime
    hay_novedades: bool
    secciones: list[SeccionAvisoSalida]
    texto: str = Field(description="Mensaje en texto plano, listo para Telegram")

    @classmethod
    def desde_dominio(cls, r: ResumenDiario) -> ResumenDiarioSalida:
        return cls(
            generado_en=r.generado_en,
            desde=r.desde,
            hay_novedades=r.hay_novedades,
            secciones=[SeccionAvisoSalida.desde(s) for s in r.secciones],
            texto=r.texto(),
        )
