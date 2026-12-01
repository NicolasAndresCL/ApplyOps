"""Caso de uso de los contratos de mantención sobre fakes y con reloj fijo.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-01
"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

import pytest

from applyops.application.servicios.contratos import ContratoConResumen, GestionarContratos
from applyops.application.servicios.cotizador import Cotizador
from applyops.application.servicios.embudo import DatosProspecto, GestionarEmbudo
from applyops.domain.errores import (
    ContratoDuplicadoError,
    ContratoInvalidoError,
    ContratoNoEncontradoError,
    CotizacionInvalidaError,
    OportunidadNoEncontradaError,
    OportunidadNoGanadaError,
    ProspectoNoEncontradoError,
    TransicionInvalidaError,
)
from applyops.domain.servicios.contratos import EstadoContrato, TipoEvento
from applyops.domain.servicios.cotizacion import PlanMantencion, SeleccionCotizacion
from applyops.domain.servicios.embudo import Etapa
from tests.fakes import (
    AHORA,
    RepoContratosEnMemoria,
    RepoEmbudoEnMemoria,
    ids_secuenciales,
    un_catalogo,
)

E = EstadoContrato
HOY = date(2026, 11, 25)  # AHORA = 25-nov 12:00 UTC = 09:00 en Santiago


class Reloj:
    """Reloj que el test mueve a voluntad."""

    def __init__(self, ahora: datetime = AHORA) -> None:
        self.ahora = ahora

    def __call__(self) -> datetime:
        return self.ahora


class Escenario:
    """Embudo, cotizador y contratos sobre los mismos fakes."""

    def __init__(self) -> None:
        self.reloj = Reloj()
        self.repo_embudo = RepoEmbudoEnMemoria()
        self.repo_contratos = RepoContratosEnMemoria()
        self.catalogo = un_catalogo()
        self.embudo = GestionarEmbudo(
            self.repo_embudo,
            self.reloj,
            generar_id=ids_secuenciales("e"),
            repo_contratos=self.repo_contratos,
        )
        self.cotizador = Cotizador(self.catalogo, self.repo_embudo, self.reloj)
        self.contratos = self.armar(self.catalogo)

    def armar(self, catalogo: object) -> GestionarContratos:
        return GestionarContratos(
            self.repo_contratos,
            self.repo_embudo,
            catalogo,  # type: ignore[arg-type]
            self.reloj,
            generar_id=ids_secuenciales("ct"),
        )

    def oportunidad(
        self, empresa: str = "Acme", etapa: Etapa = Etapa.GANADO, plan: str | None = "estandar"
    ) -> str:
        """Crea prospecto y oportunidad; la lleva a `etapa` y, con `plan`, la cotiza."""
        prospecto = self.embudo.registrar_prospecto(DatosProspecto(empresa=empresa))
        oportunidad = self.embudo.abrir_oportunidad(prospecto.id, f"App de {empresa}").oportunidad
        if plan is not None:
            self.cotizador.guardar(oportunidad.id, SeleccionCotizacion("mvp", plan=plan))
        camino = [Etapa.CONTACTADO, Etapa.PROPUESTA, Etapa.GANADO]
        for paso in camino[: camino.index(etapa) + 1] if etapa in camino else []:
            self.embudo.mover(oportunidad.id, paso)
        return oportunidad.id


@pytest.fixture
def esc() -> Escenario:
    return Escenario()


def test_abrir_copia_empresa_y_plan_de_la_cotizacion(esc: Escenario) -> None:
    op = esc.oportunidad("Acme", plan="estandar")
    vista = esc.contratos.abrir(op)
    c = vista.contrato
    assert (c.id, c.oportunidad_id, c.empresa) == ("ct1", op, "Acme")
    assert c.prospecto_id == "e1"
    assert (c.plan_clave, c.plan_nombre, c.precio_mensual_usd, c.horas_mes) == (
        "estandar",
        "Estándar",
        300,
        4,
    )
    assert (c.inicio, c.estado, c.creado_en) == (HOY, E.ACTIVO, AHORA)
    assert c.historial[0].tipo is TipoEvento.ALTA
    assert vista.siguientes == (E.PAUSADO, E.TERMINADO)
    assert vista.resumen_horas.horas_usadas == 0
    assert esc.repo_contratos.obtener("ct1") == c


def test_abrir_con_plan_explicito_e_inicio_distinto(esc: Escenario) -> None:
    op = esc.oportunidad(plan="basico")
    c = esc.contratos.abrir(op, plan_clave="pro", inicio=date(2026, 12, 1)).contrato
    assert (c.plan_clave, c.precio_mensual_usd, c.inicio) == ("pro", 500, date(2026, 12, 1))


def test_el_inicio_por_defecto_es_hoy_en_santiago_no_en_utc(esc: Escenario) -> None:
    esc.reloj.ahora = datetime(2026, 11, 26, 1, 30, tzinfo=UTC)  # 22:30 del 25 en Chile
    c = esc.contratos.abrir(esc.oportunidad()).contrato
    assert c.inicio == date(2026, 11, 25)


def test_abrir_solo_desde_ganado(esc: Escenario) -> None:
    for etapa in (Etapa.IDENTIFICADO, Etapa.CONTACTADO, Etapa.PROPUESTA):
        op = esc.oportunidad(f"Empresa {etapa.value}", etapa=etapa)
        with pytest.raises(OportunidadNoGanadaError) as error:
            esc.contratos.abrir(op)
        assert etapa.value in str(error.value)
    assert esc.repo_contratos.filas == {}


def test_abrir_oportunidad_inexistente_es_404(esc: Escenario) -> None:
    with pytest.raises(OportunidadNoEncontradaError):
        esc.contratos.abrir("nada")


def test_sin_plan_en_la_cotizacion_pide_elegir_uno(esc: Escenario) -> None:
    op = esc.oportunidad(plan=None)
    with pytest.raises(CotizacionInvalidaError, match="plan de mantención"):
        esc.contratos.abrir(op)
    assert esc.contratos.abrir(op, plan_clave="basico").contrato.plan_clave == "basico"


def test_cotizacion_sin_plan_tampoco_sirve(esc: Escenario) -> None:
    op = esc.oportunidad(plan=None)
    esc.cotizador.guardar(op, SeleccionCotizacion("mvp", plan=None))
    with pytest.raises(CotizacionInvalidaError):
        esc.contratos.abrir(op)


def test_plan_fuera_del_catalogo_es_422(esc: Escenario) -> None:
    op = esc.oportunidad()
    with pytest.raises(CotizacionInvalidaError, match="No existe el plan de mantención"):
        esc.contratos.abrir(op, plan_clave="platino")


def test_un_solo_contrato_sin_terminar_por_oportunidad(esc: Escenario) -> None:
    op = esc.oportunidad()
    esc.contratos.abrir(op)
    with pytest.raises(ContratoDuplicadoError):
        esc.contratos.abrir(op)
    esc.contratos.pausar("ct1")
    with pytest.raises(ContratoDuplicadoError):  # pausado sigue vigente
        esc.contratos.abrir(op)
    esc.contratos.terminar("ct1", "Se fue")
    esc.reloj.ahora = datetime(2026, 11, 26, 12, tzinfo=UTC)
    assert esc.contratos.abrir(op).contrato.id == "ct2"  # tras terminar se puede firmar de nuevo
    assert [v.contrato.id for v in esc.contratos.de_oportunidad(op)] == ["ct2", "ct1"]


def test_el_contrato_conserva_el_precio_aunque_cambie_el_catalogo(esc: Escenario) -> None:
    esc.contratos.abrir(esc.oportunidad())
    caro = replace(
        esc.catalogo,
        planes=tuple(
            PlanMantencion(p.clave, p.nombre, p.precio_mensual_usd * 2, p.horas_mes, p.incluye)
            for p in esc.catalogo.planes
        ),
    )
    nuevo = esc.armar(caro)
    assert nuevo.obtener("ct1").contrato.precio_mensual_usd == 300
    assert nuevo.metricas_semana().mrr_usd == 300
    assert [p.mrr_usd for p in nuevo.serie_mrr(1)] == [300]
    # El contrato nuevo sí toma el precio nuevo.
    assert nuevo.abrir(esc.oportunidad("Beta")).contrato.precio_mensual_usd == 600


def test_borrar_el_prospecto_borra_sus_contratos(esc: Escenario) -> None:
    op_acme = esc.oportunidad("Acme")
    op_beta = esc.oportunidad("Beta")
    esc.contratos.abrir(op_acme)
    esc.contratos.abrir(op_beta)
    esc.contratos.terminar("ct1", "Se fue")  # los terminados también se borran
    esc.embudo.borrar_prospecto("e1")  # e1 = Acme
    assert [c.empresa for c in esc.repo_contratos.filas.values()] == ["Beta"]
    esc.embudo.borrar_prospecto("e3")  # e3 = Beta
    assert esc.repo_contratos.filas == {}


def test_borrar_un_prospecto_inexistente_no_toca_los_contratos(esc: Escenario) -> None:
    esc.contratos.abrir(esc.oportunidad())
    with pytest.raises(ProspectoNoEncontradoError):
        esc.embudo.borrar_prospecto("nada")
    assert len(esc.repo_contratos.filas) == 1


def test_el_embudo_sin_repo_de_contratos_sigue_borrando() -> None:
    repo = RepoEmbudoEnMemoria()
    embudo = GestionarEmbudo(repo, Reloj(), generar_id=ids_secuenciales("e"))
    prospecto = embudo.registrar_prospecto(DatosProspecto(empresa="Solo"))
    embudo.borrar_prospecto(prospecto.id)
    assert repo.prospectos == {}


def test_mover_despacha_al_paso_y_al_destino(esc: Escenario) -> None:
    esc.contratos.abrir(esc.oportunidad())
    pausado = esc.contratos.mover("ct1", E.PAUSADO, nota="Vacaciones")
    assert (pausado.contrato.estado, pausado.siguientes) == (E.PAUSADO, (E.ACTIVO, E.TERMINADO))
    assert pausado.contrato.historial[-1].nota == "Vacaciones"
    activo = esc.contratos.mover("ct1", E.ACTIVO)
    assert activo.contrato.estado is E.ACTIVO
    terminado = esc.contratos.mover("ct1", E.TERMINADO, motivo="Cerró")
    assert (terminado.contrato.estado, terminado.contrato.fin) == (E.TERMINADO, HOY)
    assert terminado.siguientes == ()


def test_mover_errores_de_dominio(esc: Escenario) -> None:
    esc.contratos.abrir(esc.oportunidad())
    with pytest.raises(TransicionInvalidaError):
        esc.contratos.mover("ct1", E.ACTIVO)  # ya está activo
    with pytest.raises(ContratoInvalidoError, match="motivo"):
        esc.contratos.mover("ct1", E.TERMINADO)
    with pytest.raises(ContratoInvalidoError, match="anterior"):
        esc.contratos.pausar("ct1", fecha=date(2020, 1, 1))
    with pytest.raises(ContratoNoEncontradoError):
        esc.contratos.pausar("nada")
    assert esc.contratos.obtener("ct1").contrato.estado is E.ACTIVO  # nada se guardó a medias


def test_cambiar_plan_registra_desde_la_fecha(esc: Escenario) -> None:
    esc.contratos.abrir(esc.oportunidad())
    c = esc.contratos.cambiar_plan(
        "ct1", "pro", fecha=date(2026, 12, 1), nota="Más tráfico"
    ).contrato
    assert (c.plan_clave, c.precio_mensual_usd, c.horas_mes) == ("pro", 500, 8)
    assert c.historial[-1].fecha == date(2026, 12, 1)
    with pytest.raises(CotizacionInvalidaError):
        esc.contratos.cambiar_plan("ct1", "platino")
    with pytest.raises(ContratoInvalidoError, match="ya está en el plan"):
        esc.contratos.cambiar_plan("ct1", "pro")


def test_registrar_horas_y_resumen_del_mes(esc: Escenario) -> None:
    esc.contratos.abrir(esc.oportunidad(), inicio=date(2026, 11, 1))
    esc.contratos.registrar_horas("ct1", 3, nota="Parche")
    vista = esc.contratos.registrar_horas("ct1", 2, fecha=date(2026, 11, 10))
    r = vista.resumen_horas
    assert (r.horas_usadas, r.horas_plan, r.excedidas, r.tarifa_efectiva_usd) == (5, 4, True, 60)
    assert vista.contrato.horas[0].fecha == HOY
    assert esc.contratos.resumen_horas("ct1", 2026, 10).horas_usadas == 0
    with pytest.raises(ContratoInvalidoError, match="mes"):
        esc.contratos.resumen_horas("ct1", 2026, 13)
    with pytest.raises(ContratoInvalidoError, match="horas"):
        esc.contratos.registrar_horas("ct1", 0)


def test_listar_filtra_por_estado(esc: Escenario) -> None:
    esc.contratos.abrir(esc.oportunidad("Acme"))
    esc.contratos.abrir(esc.oportunidad("Beta"))
    esc.reloj.ahora = datetime(2026, 11, 26, 12, tzinfo=UTC)
    esc.contratos.pausar("ct2")
    assert [v.contrato.id for v in esc.contratos.listar()] == ["ct2", "ct1"]
    assert [v.contrato.id for v in esc.contratos.listar(E.PAUSADO)] == ["ct2"]
    assert esc.contratos.listar(E.TERMINADO) == []


def test_serie_mrr_cubre_los_ultimos_meses_hasta_hoy(esc: Escenario) -> None:
    esc.contratos.abrir(esc.oportunidad(), inicio=date(2026, 9, 15))
    serie = esc.contratos.serie_mrr(3)
    assert [(p.mes, p.mrr_usd) for p in serie] == [
        ("2026-09", 300),
        ("2026-10", 300),
        ("2026-11", 300),
    ]
    doce = esc.contratos.serie_mrr()
    assert (doce[0].mes, doce[-1].mes, len(doce)) == ("2025-12", "2026-11", 12)
    assert doce[0].mrr_usd == 0  # antes del inicio


def test_serie_mrr_cruza_el_anio(esc: Escenario) -> None:
    esc.reloj.ahora = datetime(2027, 1, 20, 12, tzinfo=UTC)
    assert [p.mes for p in esc.contratos.serie_mrr(3)] == ["2026-11", "2026-12", "2027-01"]


def test_metricas_de_la_semana_con_referencia(esc: Escenario) -> None:
    op = esc.oportunidad("Acme", etapa=Etapa.GANADO)  # contactado, propuesta, ganado hoy
    esc.contratos.abrir(op)
    esta = esc.contratos.metricas_semana()
    assert (esta.contactos, esta.propuestas, esta.ganadas, esta.altas, esta.mrr_usd) == (
        1,
        1,
        1,
        1,
        300,
    )
    assert esta.facturado_desarrollo_usd == 1500  # total del paquete MVP cotizado
    assert esta.inicio == datetime(2026, 11, 23, tzinfo=ZoneInfo("America/Santiago"))
    # Otra semana: sin eventos, pero la foto de MRR sigue siendo la de hoy.
    otra = esc.contratos.metricas_semana(date(2026, 12, 2))
    assert (otra.contactos, otra.altas, otra.mrr_usd) == (0, 0, 300)
    # Cualquier día de la semana de hoy da la misma semana.
    assert esc.contratos.metricas_semana(date(2026, 11, 29)).contactos == 1


def test_la_vista_trae_siguientes_y_resumen(esc: Escenario) -> None:
    esc.contratos.abrir(esc.oportunidad())
    vista = esc.contratos.pausar("ct1")
    assert isinstance(vista, ContratoConResumen)
    assert vista.siguientes == (E.ACTIVO, E.TERMINADO)
