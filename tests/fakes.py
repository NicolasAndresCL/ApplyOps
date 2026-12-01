"""Fakes de los puertos y fábricas de datos para los tests.

Implementan el contrato del puerto (no mockean la implementación): si un caso
de uso funciona con estos fakes, funciona con cualquier adaptador que cumpla
el mismo contrato. Desde la 0.5.0 incluye el repositorio del embudo comercial
y un generador de ids secuenciales, desde la 0.6.0 el catálogo de ejemplo del cotizador
desde la 0.7.0 el repositorio en memoria de las postulaciones y desde la 0.8.0 el de los
contratos de mantención (con el mismo catálogo en el cotizador y en los contratos).

Refactor: Nicolás Cano Leal / Fecha: 2026-12-01
"""

from __future__ import annotations

import itertools
from collections.abc import Callable, Collection, Sequence
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from applyops.adapters.inbound.api.contenedor import Contenedor
from applyops.adapters.outbound.catalogo_yaml import cargar_catalogo
from applyops.application.consultar import ConsultarOfertas
from applyops.application.postulaciones import SeguirPostulaciones
from applyops.application.recolectar import RecolectarOfertas
from applyops.application.registrar_manual import RegistrarOfertaManual
from applyops.application.servicios.contratos import GestionarContratos
from applyops.application.servicios.cotizador import Cotizador
from applyops.application.servicios.embudo import GestionarEmbudo
from applyops.domain.errores import (
    ContratoNoEncontradoError,
    FuenteNoDisponibleError,
    OfertaNoEncontradaError,
    OportunidadNoEncontradaError,
    PostulacionDuplicadaError,
    PostulacionNoEncontradaError,
    ProspectoNoEncontradoError,
)
from applyops.domain.oferta import Modalidad, Oferta, Seniority
from applyops.domain.perfil import PerfilBusqueda, Skill
from applyops.domain.postulaciones import EstadoPostulacion, Postulacion
from applyops.domain.puertos import FiltroOfertas, FuenteOfertas, ResultadoBusqueda
from applyops.domain.scoring import OfertaPuntuada, Puntaje
from applyops.domain.servicios.contratos import Contrato, EstadoContrato
from applyops.domain.servicios.cotizacion import Catalogo
from applyops.domain.servicios.embudo import Etapa, Oportunidad, Prospecto

AHORA = datetime(2026, 11, 25, 12, 0, tzinfo=UTC)
CATALOGO_EJEMPLO = (
    Path(__file__).resolve().parents[1] / "perfil" / "catalogo_servicios.example.yaml"
)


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
) -> Contenedor:
    """Contenedor completo de la API sobre fakes; el reloj queda fijo en `AHORA`."""
    perfil = perfil or un_perfil()
    embudo = repo_embudo if repo_embudo is not None else RepoEmbudoEnMemoria()
    contratos = repo_contratos if repo_contratos is not None else RepoContratosEnMemoria()
    catalogo = un_catalogo()
    return Contenedor(
        recolectar=recolectar or RecolectarOfertas(fuentes, repo, perfil, reloj=lambda: AHORA),
        consultar=ConsultarOfertas(repo),
        registrar=RegistrarOfertaManual(repo, perfil, reloj=lambda: AHORA),
        repo=repo,
        embudo=GestionarEmbudo(
            embudo, reloj=lambda: AHORA, generar_id=ids_secuenciales(), repo_contratos=contratos
        ),
        cotizador=Cotizador(catalogo, embudo, reloj=lambda: AHORA),
        postulaciones=SeguirPostulaciones(
            repo_postulaciones if repo_postulaciones is not None else RepoPostulacionesEnMemoria(),
            repo,
            reloj=lambda: AHORA,
            generar_id=ids_secuenciales("po"),
        ),
        contratos=GestionarContratos(
            contratos, embudo, catalogo, reloj=lambda: AHORA, generar_id=ids_secuenciales("ct")
        ),
    )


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
        ]
        filas.sort(key=lambda p: (-p.puntaje.total, p.oferta.clave))
        return filas[: filtro.limite]

    def obtener(self, clave: str) -> OfertaPuntuada:
        try:
            return self.filas[clave]
        except KeyError:
            raise OfertaNoEncontradaError(clave) from None

    def disponible(self) -> bool:
        return self._disponible
