"""Fakes de los puertos y fábricas de datos para los tests.

Implementan el contrato del puerto (no mockean la implementación): si un caso
de uso funciona con estos fakes, funciona con cualquier adaptador que cumpla
el mismo contrato. Desde la 0.5.0 incluye el repositorio del embudo comercial
y un generador de ids secuenciales, desde la 0.6.0 el catálogo de ejemplo del cotizador
desde la 0.7.0 el repositorio en memoria de las postulaciones y desde la 0.8.0 el de los
contratos de mantención (con el mismo catálogo en el cotizador y en los contratos) y desde la
0.9.0 el perfil de CV ficticio (`un_perfil_cv`), la fuente del perfil, el redactor y el
generador de PDF falsos y el repositorio en memoria de los documentos. Desde la 0.10.0 suma los
criterios y las fuentes de oportunidades de prueba (`un_criterios`, `una_externa`,
`FuenteOportunidadesFalsa`, `FuenteOportunidadesCaida`) y el repositorio en memoria de la bandeja.
Desde la 0.11.0 el repositorio de ofertas implementa `otras_del_grupo` (deduplicación) y hay un
reloj manual (`RelojManual`) para probar el circuit breaker. Desde la 0.12.0 el contenedor de prueba
arma también el resumen diario (`ResumirDia`) sobre los mismos fakes.

Los repositorios en memoria respetan `vistas_desde` igual que los reales.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-05
"""

from __future__ import annotations

import itertools
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from applyops.adapters.inbound.api.contenedor import Contenedor
from applyops.adapters.outbound.catalogo_yaml import cargar_catalogo
from applyops.application.avisos import ResumirDia
from applyops.application.consultar import ConsultarOfertas
from applyops.application.documentos import GenerarDocumentos
from applyops.application.postulaciones import SeguirPostulaciones
from applyops.application.recolectar import RecolectarOfertas
from applyops.application.registrar_manual import RegistrarOfertaManual
from applyops.application.servicios.contratos import GestionarContratos
from applyops.application.servicios.cotizador import Cotizador
from applyops.application.servicios.embudo import GestionarEmbudo
from applyops.application.servicios.oportunidades_externas import (
    ConsultarOportunidades,
    LlevarAlEmbudo,
    RecolectarOportunidades,
)
from applyops.domain.cv import (
    ContenidoDocumentos,
    ContextoRedaccion,
    DocumentoGenerado,
    Experiencia,
    GrupoHabilidades,
    Idioma,
    Logro,
    PerfilCv,
    Persona,
    Proyecto,
    Redaccion,
    TextoBilingue,
    armar_contenido,
    seleccionar,
)
from applyops.domain.cv_redaccion import redactar_con_plantilla
from applyops.domain.dedupe import grupo_de_oferta
from applyops.domain.errores import (
    ContratoNoEncontradoError,
    DocumentoNoEncontradoError,
    FuenteNoDisponibleError,
    OfertaNoEncontradaError,
    OportunidadExternaNoEncontradaError,
    OportunidadNoEncontradaError,
    PostulacionDuplicadaError,
    PostulacionNoEncontradaError,
    ProspectoNoEncontradoError,
    RedaccionNoDisponibleError,
)
from applyops.domain.oferta import Modalidad, Oferta, Seniority
from applyops.domain.perfil import PerfilBusqueda, Skill
from applyops.domain.postulaciones import EstadoPostulacion, Postulacion
from applyops.domain.puertos import (
    FiltroOfertas,
    FuenteOfertas,
    FuentePerfilCv,
    RedactorCv,
    ResultadoBusqueda,
)
from applyops.domain.scoring import OfertaPuntuada, Puntaje
from applyops.domain.servicios.contratos import Contrato, EstadoContrato
from applyops.domain.servicios.cotizacion import Catalogo
from applyops.domain.servicios.embudo import Etapa, Oportunidad, Prospecto
from applyops.domain.servicios.oportunidades_externas import (
    FUENTE_MERCADO_PUBLICO,
    CriteriosOportunidades,
    OportunidadExterna,
    OportunidadPuntuada,
    PesosOportunidades,
    RangoMonto,
)
from applyops.domain.servicios.puertos import FiltroOportunidades, ResultadoBusquedaOportunidades

AHORA = datetime(2026, 11, 25, 12, 0, tzinfo=UTC)
CATALOGO_EJEMPLO = (
    Path(__file__).resolve().parents[1] / "perfil" / "catalogo_servicios.example.yaml"
)


class RelojManual:
    """Reloj que solo avanza cuando el test lo pide (circuit breaker, TTL de cachés)."""

    def __init__(self, inicio: datetime = AHORA) -> None:
        self.ahora = inicio

    def __call__(self) -> datetime:
        return self.ahora

    def avanzar(self, **delta: float) -> None:
        self.ahora += timedelta(**delta)


def una_oferta(**cambios: Any) -> Oferta:
    base = Oferta(
        fuente="falsa",
        id_externo="1",
        titulo="Backend Developer Python",
        empresa="ACME",
        url="https://ejemplo.cl/ofertas/1",
        descripcion="Buscamos experiencia con Python, FastAPI y PostgreSQL en Docker.",
        modalidad=Modalidad.REMOTO,
        paises=(),
        sueldo_min_usd=2000,
        sueldo_max_usd=3000,
        seniority=Seniority.SEMI_SENIOR,
        idioma="es",
        publicada_en=AHORA,
    )
    return replace(base, **cambios)


def una_puntuada(**cambios: Any) -> OfertaPuntuada:
    """Oferta ya puntuada (80 puntos, sin descarte), lista para guardar en el repo en memoria."""
    return OfertaPuntuada(
        oferta=una_oferta(**cambios),
        puntaje=Puntaje(total=80, componentes=()),
        vista_en=AHORA,
    )


def un_perfil(**cambios: Any) -> PerfilBusqueda:
    base = PerfilBusqueda(
        consultas=("python",),
        skills=(
            Skill("Python", 3),
            Skill("FastAPI", 2),
            Skill("PostgreSQL", 2, ("postgres",)),
            Skill("Docker", 2),
            Skill("Kubernetes", 2, ("k8s",)),
            Skill("CI/CD", 1, ("github actions",)),
        ),
        saturacion_stack=10,
        sueldo_minimo_usd=1500,
        factor_modalidad={
            Modalidad.REMOTO: 1.0,
            Modalidad.REMOTO_LOCAL: 1.0,
            Modalidad.HIBRIDO: 0.6,
            Modalidad.PRESENCIAL: 0.2,
        },
        paises_presenciales=("Chile",),
        factor_seniority={
            Seniority.JUNIOR: 0.8,
            Seniority.SEMI_SENIOR: 1.0,
            Seniority.SENIOR: 0.6,
        },
        idiomas=("es", "en"),
        palabras_descarte=("ventas", "práctica"),
    )
    return replace(base, **cambios)


def contenedor_de_prueba(
    repo: RepoEnMemoria,
    fuentes: Sequence[FuenteOfertas] = (),
    recolectar: RecolectarOfertas | None = None,
    perfil: PerfilBusqueda | None = None,
    repo_embudo: RepoEmbudoEnMemoria | None = None,
    repo_postulaciones: RepoPostulacionesEnMemoria | None = None,
    repo_contratos: RepoContratosEnMemoria | None = None,
    fuente_perfil_cv: FuentePerfilCv | None = None,
    redactor: RedactorCv | None = None,
    repo_documentos: RepoDocumentosEnMemoria | None = None,
    fuentes_oportunidades: Sequence[FuenteOportunidadesFalsa | FuenteOportunidadesCaida] = (),
    repo_oportunidades: RepoOportunidadesEnMemoria | None = None,
    criterios_oportunidades: CriteriosOportunidades | None = None,
) -> Contenedor:
    """Contenedor completo de la API sobre fakes; el reloj queda fijo en `AHORA`.

    El CV y la carta usan un perfil ficticio (`un_perfil_cv()`), sin redactor Claude por
    defecto y un generador de PDF falso: los PDF reales se prueban en `test_pdf_fpdf.py`.
    """
    perfil = perfil or un_perfil()
    embudo = repo_embudo if repo_embudo is not None else RepoEmbudoEnMemoria()
    contratos = repo_contratos if repo_contratos is not None else RepoContratosEnMemoria()
    postulaciones = (
        repo_postulaciones if repo_postulaciones is not None else RepoPostulacionesEnMemoria()
    )
    documentos = repo_documentos if repo_documentos is not None else RepoDocumentosEnMemoria()
    catalogo = un_catalogo()
    externas = (
        repo_oportunidades if repo_oportunidades is not None else RepoOportunidadesEnMemoria()
    )
    gestionar_embudo = GestionarEmbudo(
        embudo, reloj=lambda: AHORA, generar_id=ids_secuenciales(), repo_contratos=contratos
    )
    consultar = ConsultarOfertas(repo, reloj=lambda: AHORA)
    seguir = SeguirPostulaciones(
        postulaciones,
        repo,
        reloj=lambda: AHORA,
        generar_id=ids_secuenciales("po"),
        repo_documentos=documentos,
    )
    consultar_oportunidades = ConsultarOportunidades(externas, reloj=lambda: AHORA)
    return Contenedor(
        recolectar=recolectar or RecolectarOfertas(fuentes, repo, perfil, reloj=lambda: AHORA),
        consultar=consultar,
        registrar=RegistrarOfertaManual(repo, perfil, reloj=lambda: AHORA),
        repo=repo,
        embudo=gestionar_embudo,
        cotizador=Cotizador(catalogo, embudo, reloj=lambda: AHORA),
        postulaciones=seguir,
        contratos=GestionarContratos(
            contratos, embudo, catalogo, reloj=lambda: AHORA, generar_id=ids_secuenciales("ct")
        ),
        documentos=GenerarDocumentos(
            postulaciones,
            repo,
            fuente_perfil_cv if fuente_perfil_cv is not None else FuentePerfilCvFalsa(),
            redactor,
            GeneradorPdfFalso(),
            documentos,
            reloj=lambda: AHORA,
            generar_id=ids_secuenciales("doc"),
        ),
        recolectar_oportunidades=RecolectarOportunidades(
            fuentes_oportunidades,
            externas,
            criterios_oportunidades or un_criterios(),
            reloj=lambda: AHORA,
        ),
        consultar_oportunidades=consultar_oportunidades,
        llevar_al_embudo=LlevarAlEmbudo(externas, gestionar_embudo),
        resumir_dia=ResumirDia(consultar, consultar_oportunidades, seguir, reloj=lambda: AHORA),
    )


def un_perfil_cv(**cambios: Any) -> PerfilCv:
    """Perfil de CV ficticio: 2 experiencias (7 y 3 logros), 4 proyectos y datos de contacto."""
    t = TextoBilingue
    base = PerfilCv(
        persona=Persona(
            nombre="Ada Ejemplo",
            titular=t(
                "Ingeniera backend · Python y Docker", "Backend engineer · Python and Docker"
            ),
            ubicacion=t("Santiago, Chile (remoto)", "Santiago, Chile (remote)"),
            email="ada@ejemplo.cl",
            telefono="+56 9 1111 2222",
            enlaces=("github.com/ada-ejemplo", "linkedin.com/in/ada-ejemplo"),
        ),
        resumen_base=t(
            "Ingeniera backend en Python que lleva sus proyectos a producción con tests y CI.",
            "Python backend engineer who takes projects to production with tests and CI.",
        ),
        experiencias=(
            Experiencia(
                id="acme",
                empresa="Acme Logística",
                cargo=t("Ingeniera backend", "Backend engineer"),
                desde=date(2024, 1, 1),
                hasta=None,
                contexto=t("Único desarrollador del equipo.", "Only developer on the team."),
                destacado=t("~5.000 pedidos al día", "~5,000 orders a day"),
                stack=("Python", "FastAPI", "PostgreSQL"),
                logros=(
                    Logro(
                        "a1",
                        t(
                            "Reduje un reporte de 30 min a menos de 5 min con una API en FastAPI.",
                            "Cut a report from 30 min to under 5 min with a FastAPI API.",
                        ),
                        ("Python", "FastAPI"),
                        ("api", "reportes"),
                    ),
                    Logro(
                        "a2",
                        t(
                            "Contenericé el servicio con Docker y lo entregué con CI en GitHub.",
                            "Containerized the service with Docker and shipped it with GitHub CI.",
                        ),
                        ("Docker", "GitHub Actions"),
                        ("ci/cd",),
                    ),
                    Logro(
                        "a3",
                        t(
                            "Modelé una base PostgreSQL de 12.000 filas con migraciones.",
                            "Modeled a 12,000-row PostgreSQL database with migrations.",
                        ),
                        ("PostgreSQL", "SQL"),
                    ),
                    Logro(
                        "a4",
                        t(
                            "Documenté ADRs y runbooks del equipo.",
                            "Documented the team's ADRs and runbooks.",
                        ),
                        (),
                        ("documentación", "adr"),
                    ),
                    Logro(
                        "a5",
                        t(
                            "Orquesté 10 motores concurrentes con un centinela de caídas.",
                            "Orchestrated 10 concurrent engines with a failure watchdog.",
                        ),
                        ("Python", "Selenium"),
                        grupo=t("Plataforma de operaciones", "Operations platform"),
                    ),
                    Logro(
                        "a6",
                        t(
                            "Migré la interfaz a NiceGUI sin downtime.",
                            "Migrated the UI to NiceGUI with zero downtime.",
                        ),
                        ("NiceGUI",),
                        grupo=t("Plataforma de operaciones", "Operations platform"),
                    ),
                    Logro(
                        "a7",
                        t(
                            "Entrené un modelo de demanda con scikit-learn.",
                            "Trained a demand model with scikit-learn.",
                        ),
                        ("scikit-learn", "Pandas"),
                    ),
                ),
            ),
            Experiencia(
                id="beta",
                empresa="Beta Datos",
                cargo=t("Analista de datos", "Data analyst"),
                desde=date(2021, 3, 1),
                hasta=date(2023, 12, 1),
                logros=(
                    Logro(
                        "b1",
                        t(
                            "Automaticé informes en Excel con Python.",
                            "Automated Excel reports with Python.",
                        ),
                        ("Python", "Pandas"),
                    ),
                    Logro(
                        "b2",
                        t(
                            "Armé dashboards sobre BigQuery.",
                            "Built dashboards on top of BigQuery.",
                        ),
                        ("BigQuery", "SQL"),
                    ),
                    Logro(
                        "b3",
                        t("Capacité a 8 analistas.", "Trained 8 analysts."),
                        (),
                        ("mentoría",),
                    ),
                ),
            ),
        ),
        proyectos=(
            Proyecto(
                "p-vps",
                t("VPS propio en producción", "Own production VPS"),
                (
                    Logro(
                        "v1",
                        t("Administro un VPS con Traefik.", "I run a VPS with Traefik."),
                        ("Traefik",),
                    ),
                ),
                tecnologias=("Docker", "Traefik", "Linux"),
                url="https://github.com/ada-ejemplo/vps",
            ),
            Proyecto(
                "p-cmd",
                t("CmdVault", "CmdVault"),
                (Logro("c1", t("Biblioteca de comandos.", "Command library."), ("Django",)),),
                tecnologias=("Django", "Docker"),
            ),
            Proyecto(
                "p-mnemo",
                t("Mnemotecnia", "Mnemonics"),
                (Logro("m1", t("Repaso espaciado.", "Spaced repetition."), ("PostgreSQL",)),),
                tecnologias=("PostgreSQL",),
            ),
            Proyecto(
                "p-otros",
                t("Otros", "Other"),
                (Logro("o1", t("Un portafolio web.", "A web portfolio."), ()),),
            ),
        ),
        habilidades=(
            GrupoHabilidades(
                t("Uso en producción", "Used in production"),
                tuple(
                    t(x)
                    for x in (
                        "SQL",
                        "Pandas",
                        "Docker (multi-stage)",
                        "FastAPI",
                        "Python",
                        "BigQuery",
                    )
                ),
            ),
            GrupoHabilidades(
                t("Prácticas", "Practices"),
                (t("CI desde el día uno", "CI from day one"), t("ADRs")),
            ),
        ),
        formacion=(
            t(
                "Ingeniería en Informática — IP Ejemplo (en curso)",
                "Computer Engineering — IP Ejemplo (in progress)",
            ),
        ),
        idiomas=(t("Español nativo", "Spanish (native)"), t("Inglés B2", "English B2")),
        certificaciones=(t("Docker — Curso Ejemplo (2025)", "Docker — Example Course (2025)"),),
    )
    return replace(base, **cambios)


class FuentePerfilCvFalsa:
    """`FuentePerfilCv` en memoria: devuelve el perfil dado o lanza el error dado."""

    def __init__(self, perfil: PerfilCv | None = None, error: Exception | None = None) -> None:
        self.perfil = perfil if perfil is not None else un_perfil_cv()
        self.error = error
        self.cargas = 0

    def cargar(self) -> PerfilCv:
        self.cargas += 1
        if self.error is not None:
            raise self.error
        return self.perfil


class RedactorFalso:
    """`RedactorCv` que devuelve una redacción fija o falla con un motivo; guarda lo que vio."""

    def __init__(
        self,
        redaccion: Redaccion | None = None,
        motivo_error: str | None = None,
        modelo: str = "claude-falso",
    ) -> None:
        self._redaccion = redaccion
        self._motivo_error = motivo_error
        self._modelo = modelo
        self.contextos: list[ContextoRedaccion] = []

    @property
    def modelo(self) -> str:
        return self._modelo

    def redactar(self, contexto: ContextoRedaccion) -> Redaccion:
        self.contextos.append(contexto)
        if self._motivo_error is not None:
            raise RedaccionNoDisponibleError(self._motivo_error)
        assert self._redaccion is not None
        return self._redaccion


class GeneradorPdfFalso:
    """`GeneradorPdf` que devuelve bytes reconocibles sin pintar nada."""

    def cv(self, contenido: ContenidoDocumentos) -> bytes:
        return f"%PDF-falso CV {contenido.nombre} {contenido.idioma.value}".encode()

    def carta(self, contenido: ContenidoDocumentos) -> bytes:
        return f"%PDF-falso CARTA {contenido.carta.empresa}".encode()


class RepoDocumentosEnMemoria:
    """Misma semántica que `RepoDocumentosSqlAlchemy`: upsert por id, borrado por postulación."""

    def __init__(self) -> None:
        self.filas: dict[str, DocumentoGenerado] = {}

    def guardar(self, documento: DocumentoGenerado) -> None:
        self.filas[documento.id] = documento

    def obtener(self, id: str) -> DocumentoGenerado:
        try:
            return self.filas[id]
        except KeyError:
            raise DocumentoNoEncontradoError(id) from None

    def listar_por_postulacion(self, postulacion_id: str) -> list[DocumentoGenerado]:
        filas = [d for d in self.filas.values() if d.postulacion_id == postulacion_id]
        return sorted(filas, key=lambda d: (d.creado_en, d.id), reverse=True)

    def borrar_por_postulacion(self, postulacion_id: str) -> int:
        borrar = [k for k, d in self.filas.items() if d.postulacion_id == postulacion_id]
        for k in borrar:
            del self.filas[k]
        return len(borrar)


def un_catalogo() -> Catalogo:
    """El catálogo de ejemplo versionado: los tests usan los mismos precios que un clon limpio."""
    return cargar_catalogo(CATALOGO_EJEMPLO)


def ids_secuenciales(prefijo: str = "id") -> Callable[[], str]:
    """Generador de ids predecibles (`id1`, `id2`…) para tests."""
    contador = itertools.count(1)
    return lambda: f"{prefijo}{next(contador)}"


class RepoEmbudoEnMemoria:
    """Misma semántica que `RepoEmbudoSqlAlchemy`: upsert por id, borrado en cascada."""

    def __init__(self) -> None:
        self.prospectos: dict[str, Prospecto] = {}
        self.oportunidades: dict[str, Oportunidad] = {}

    def guardar_prospecto(self, prospecto: Prospecto) -> None:
        self.prospectos[prospecto.id] = prospecto

    def obtener_prospecto(self, id: str) -> Prospecto:
        try:
            return self.prospectos[id]
        except KeyError:
            raise ProspectoNoEncontradoError(id) from None

    def listar_prospectos(self) -> list[Prospecto]:
        return sorted(self.prospectos.values(), key=lambda p: (-p.creado_en.timestamp(), p.id))

    def borrar_prospecto(self, id: str) -> None:
        if id not in self.prospectos:
            raise ProspectoNoEncontradoError(id)
        del self.prospectos[id]
        self.oportunidades = {k: o for k, o in self.oportunidades.items() if o.prospecto_id != id}

    def guardar_oportunidad(self, oportunidad: Oportunidad) -> None:
        self.oportunidades[oportunidad.id] = oportunidad

    def obtener_oportunidad(self, id: str) -> Oportunidad:
        try:
            return self.oportunidades[id]
        except KeyError:
            raise OportunidadNoEncontradaError(id) from None

    def listar_oportunidades(self, etapa: Etapa | None = None) -> list[Oportunidad]:
        filas = [o for o in self.oportunidades.values() if etapa is None or o.etapa is etapa]
        return sorted(filas, key=lambda o: (-o.actualizada_en.timestamp(), o.id))


class RepoPostulacionesEnMemoria:
    """Misma semántica que `RepoPostulacionesSqlAlchemy`: upsert por id, una por oferta."""

    def __init__(self) -> None:
        self.filas: dict[str, Postulacion] = {}

    def guardar(self, postulacion: Postulacion) -> None:
        for otra in self.filas.values():
            if otra.oferta_clave == postulacion.oferta_clave and otra.id != postulacion.id:
                raise PostulacionDuplicadaError(postulacion.oferta_clave)
        self.filas[postulacion.id] = postulacion

    def obtener(self, id: str) -> Postulacion:
        try:
            return self.filas[id]
        except KeyError:
            raise PostulacionNoEncontradaError(id) from None

    def obtener_por_oferta(self, oferta_clave: str) -> Postulacion | None:
        return next((p for p in self.filas.values() if p.oferta_clave == oferta_clave), None)

    def listar(self, estado: EstadoPostulacion | None = None) -> list[Postulacion]:
        filas = [p for p in self.filas.values() if estado is None or p.estado is estado]
        return sorted(filas, key=lambda p: (-p.actualizada_en.timestamp(), p.id))

    def borrar(self, id: str) -> None:
        if id not in self.filas:
            raise PostulacionNoEncontradaError(id)
        del self.filas[id]


class RepoContratosEnMemoria:
    """Misma semántica que `RepoContratosSqlAlchemy`: upsert por id, borrado por prospecto."""

    def __init__(self) -> None:
        self.filas: dict[str, Contrato] = {}

    def guardar(self, contrato: Contrato) -> None:
        self.filas[contrato.id] = contrato

    def obtener(self, id: str) -> Contrato:
        try:
            return self.filas[id]
        except KeyError:
            raise ContratoNoEncontradoError(id) from None

    def listar(self, estado: EstadoContrato | None = None) -> list[Contrato]:
        filas = [c for c in self.filas.values() if estado is None or c.estado is estado]
        return sorted(filas, key=lambda c: (-c.actualizado_en.timestamp(), c.id))

    def de_oportunidad(self, oportunidad_id: str) -> list[Contrato]:
        filas = [c for c in self.filas.values() if c.oportunidad_id == oportunidad_id]
        return sorted(filas, key=lambda c: (-c.creado_en.timestamp(), c.id))

    def borrar_de_prospecto(self, prospecto_id: str) -> int:
        borrar = [k for k, c in self.filas.items() if c.prospecto_id == prospecto_id]
        for k in borrar:
            del self.filas[k]
        return len(borrar)


class FuenteFalsa:
    """Devuelve ofertas fijas por consulta y registra qué se le pidió."""

    def __init__(self, nombre: str, por_consulta: dict[str, list[Oferta]]) -> None:
        self.nombre = nombre
        self._por_consulta = por_consulta
        self.consultas: list[str] = []
        self.completa = True  # los tests lo bajan para simular un corte por tope

    def buscar(self, consulta: str) -> ResultadoBusqueda:
        self.consultas.append(consulta)
        return ResultadoBusqueda(list(self._por_consulta.get(consulta, [])), self.completa)


class FuenteCaida:
    """Siempre falla como falla una fuente real tras agotar reintentos."""

    def __init__(self, nombre: str = "caida") -> None:
        self.nombre = nombre

    def buscar(self, consulta: str) -> ResultadoBusqueda:
        raise FuenteNoDisponibleError(self.nombre, "HTTP 503 tras 3 intentos")


class RepoEnMemoria:
    """Repositorio con la misma semántica que el de SQLAlchemy (idempotente por clave)."""

    def __init__(self, disponible: bool = True) -> None:
        self.filas: dict[str, OfertaPuntuada] = {}
        self._disponible = disponible

    def guardar(self, puntuadas: Sequence[OfertaPuntuada]) -> int:
        nuevas = 0
        for p in puntuadas:
            previa = self.filas.get(p.oferta.clave)
            if previa is None:
                nuevas += 1
                self.filas[p.oferta.clave] = replace(p, vencida_en=None)
            else:
                self.filas[p.oferta.clave] = replace(p, vista_en=previa.vista_en, vencida_en=None)
        return nuevas

    def marcar_vencidas(self, fuente: str, vigentes: Collection[str], momento: datetime) -> int:
        vencidas = 0
        for clave, p in self.filas.items():
            if p.oferta.fuente == fuente and clave not in vigentes and p.vencida_en is None:
                self.filas[clave] = replace(p, vencida_en=momento)
                vencidas += 1
        return vencidas

    def listar(self, filtro: FiltroOfertas) -> list[OfertaPuntuada]:
        filas = [
            p
            for p in self.filas.values()
            if p.puntaje.total >= filtro.min_puntaje
            and (filtro.incluir_descartadas or not p.puntaje.descartada)
            and (filtro.incluir_vencidas or p.vencida_en is None)
            and filtro.acepta_idioma(p.oferta.idioma)
            and (filtro.vistas_desde is None or p.vista_en >= filtro.vistas_desde)
        ]
        filas.sort(key=lambda p: (-p.puntaje.total, p.oferta.clave))
        return filas[: filtro.limite]

    def actualizar_puntajes(self, puntajes: Mapping[str, Puntaje]) -> int:
        actualizadas = 0
        for clave, puntaje in puntajes.items():
            if clave in self.filas:
                self.filas[clave] = replace(self.filas[clave], puntaje=puntaje)
                actualizadas += 1
        return actualizadas

    def obtener(self, clave: str) -> OfertaPuntuada:
        try:
            return self.filas[clave]
        except KeyError:
            raise OfertaNoEncontradaError(clave) from None

    def otras_del_grupo(self, oferta: OfertaPuntuada) -> list[OfertaPuntuada]:
        grupo = grupo_de_oferta(oferta)
        otras = [
            p
            for p in self.filas.values()
            if p.oferta.clave != oferta.oferta.clave
            and p.vencida_en is None
            and grupo_de_oferta(p) == grupo
        ]
        return sorted(otras, key=lambda p: (p.oferta.fuente, p.oferta.clave))

    def disponible(self) -> bool:
        return self._disponible


def un_contenido(
    idioma: Idioma = Idioma.ES,
    perfil: PerfilCv | None = None,
    texto_oferta: str = "Python FastAPI Docker",
    empresa: str = "Acme",
    titulo: str = "Backend Developer Python",
) -> ContenidoDocumentos:
    """Contenido de documentos armado con la plantilla sobre el perfil ficticio."""
    perfil = perfil if perfil is not None else un_perfil_cv()
    seleccion = seleccionar(perfil, texto_oferta, ("Python", "FastAPI", "Docker"), idioma)
    redaccion = redactar_con_plantilla(perfil, seleccion, titulo, empresa, idioma)
    return armar_contenido(perfil, seleccion, redaccion, titulo, empresa, date(2026, 12, 1))


def un_criterios(**cambios: Any) -> CriteriosOportunidades:
    """Criterios de oportunidades de prueba: palabras de software, CLP 1–25 M, 5 días de margen."""
    base = CriteriosOportunidades(
        palabras=(
            Skill("desarrollo de software", 3, ("software a medida",)),
            Skill("sistema web", 3, ("plataforma web",)),
            Skill("aplicación móvil", 3, ("app móvil",)),
            Skill("API", 2),
            Skill("automatización", 2),
            Skill("dashboard", 1),
        ),
        saturacion_palabras=8,
        palabras_excluidas=("obra", "obras", "aseo", "arriendo de inmueble"),
        montos={"CLP": RangoMonto(1_000_000, 25_000_000), "USD": RangoMonto(1_500, 20_000)},
        tipos_permitidos=("L1", "LE", "freelance"),
        dias_minimos_preparacion=5,
        regiones=(),
        pesos=PesosOportunidades(),
    )
    return replace(base, **cambios)


def una_externa(**cambios: Any) -> OportunidadExterna:
    """Licitación de prueba que calza con todo: software, CLP 8 M, cierra en 10 días."""
    base = OportunidadExterna(
        fuente=FUENTE_MERCADO_PUBLICO,
        id_externo="1000-1-LE26",
        titulo="Desarrollo de software para gestión de solicitudes",
        comprador="Municipalidad de Ejemplo",
        url="https://www.mercadopublico.cl/Procurement/Modules/RFB/DetailsAcquisition.aspx?idlicitacion=1000-1-LE26",
        descripcion="Sistema web con API y dashboard para la unidad de partes.",
        unidad="Dirección de Tecnología",
        region="Región Metropolitana de Santiago",
        tipo="LE",
        monto=8_000_000.0,
        moneda="CLP",
        publicada_en=AHORA - timedelta(days=3),
        cierra_en=AHORA + timedelta(days=10),
    )
    return replace(base, **cambios)


class FuenteOportunidadesFalsa:
    """Devuelve oportunidades fijas y cuenta cuántas veces la llamaron."""

    def __init__(
        self,
        nombre: str,
        oportunidades: Sequence[OportunidadExterna] = (),
        configurada: bool = True,
        completa: bool = True,
        motivo: str = "",
    ) -> None:
        self.nombre = nombre
        self.configurada = configurada
        self.oportunidades = list(oportunidades)
        self.completa = completa
        self.motivo = motivo
        self.llamadas = 0

    def buscar(self) -> ResultadoBusquedaOportunidades:
        self.llamadas += 1
        return ResultadoBusquedaOportunidades(list(self.oportunidades), self.completa, self.motivo)


class FuenteOportunidadesCaida:
    """Siempre falla como falla una fuente real tras agotar reintentos."""

    configurada = True

    def __init__(self, nombre: str = "caida", motivo: str = "HTTP 503 tras 3 intentos") -> None:
        self.nombre = nombre
        self._motivo = motivo

    def buscar(self) -> ResultadoBusquedaOportunidades:
        raise FuenteNoDisponibleError(self.nombre, self._motivo)


def _orden_como_el_repo_sql(p: OportunidadPuntuada) -> tuple[float, bool, float, bool, float, str]:
    """Mismo orden que `RepoOportunidadesExternasSqlAlchemy.listar`: puntaje desc → cierra antes
    (sin cierre al final) → publicada más reciente (sin fecha al final) → clave."""
    cierra, publicada = p.oportunidad.cierra_en, p.oportunidad.publicada_en
    return (
        -p.puntaje.total,
        cierra is None,
        cierra.timestamp() if cierra else 0.0,
        publicada is None,
        -publicada.timestamp() if publicada else 0.0,
        p.oportunidad.clave,
    )


class RepoOportunidadesEnMemoria:
    """Misma semántica que `RepoOportunidadesExternasSqlAlchemy`: idempotente por clave."""

    def __init__(self) -> None:
        self.filas: dict[str, OportunidadPuntuada] = {}

    def guardar(self, puntuadas: Sequence[OportunidadPuntuada]) -> int:
        nuevas = 0
        for p in puntuadas:
            previa = self.filas.get(p.oportunidad.clave)
            if previa is None:
                nuevas += 1
                self.filas[p.oportunidad.clave] = replace(p, vencida_en=None)
            else:
                self.filas[p.oportunidad.clave] = replace(
                    p,
                    vista_por_primera_vez=previa.vista_por_primera_vez,
                    oportunidad_embudo_id=previa.oportunidad_embudo_id,
                    vencida_en=None,
                )
        return nuevas

    def actualizar_puntajes(self, puntajes: Mapping[str, Puntaje]) -> int:
        actualizadas = 0
        for clave, puntaje in puntajes.items():
            if clave in self.filas:
                self.filas[clave] = replace(self.filas[clave], puntaje=puntaje)
                actualizadas += 1
        return actualizadas

    def marcar_vencidas(self, fuente: str, vigentes: Collection[str], momento: datetime) -> int:
        vencidas = 0
        for clave, p in self.filas.items():
            if p.oportunidad.fuente == fuente and clave not in vigentes and p.vencida_en is None:
                self.filas[clave] = replace(p, vencida_en=momento)
                vencidas += 1
        return vencidas

    def listar(self, filtro: FiltroOportunidades) -> list[OportunidadPuntuada]:
        filas = [
            p
            for p in self.filas.values()
            if p.puntaje.total >= filtro.min_puntaje
            and (filtro.fuente is None or p.oportunidad.fuente == filtro.fuente)
            and (filtro.incluir_descartadas or not p.puntaje.descartada)
            and (filtro.incluir_vencidas or p.vencida_en is None)
            and (filtro.vistas_desde is None or p.vista_por_primera_vez >= filtro.vistas_desde)
        ]
        filas.sort(key=_orden_como_el_repo_sql)
        return filas[: filtro.limite]

    def obtener(self, clave: str) -> OportunidadPuntuada:
        try:
            return self.filas[clave]
        except KeyError:
            raise OportunidadExternaNoEncontradaError(clave) from None

    def marcar_en_embudo(self, clave: str, oportunidad_id: str | None) -> None:
        self.filas[clave] = replace(self.obtener(clave), oportunidad_embudo_id=oportunidad_id)
