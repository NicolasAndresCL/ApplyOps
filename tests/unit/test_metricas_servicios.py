"""Métricas semanales de Servicios: conteo por eventos en [inicio, fin) y foto a hoy.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-01
"""

from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

from applyops.domain.semanas import semana_que_contiene
from applyops.domain.servicios.contratos import META_CONTACTOS_SEMANA, Contrato
from applyops.domain.servicios.embudo import Etapa, Oportunidad
from applyops.domain.servicios.metricas import MetricasSemana, medir_semana
from tests.fakes import AHORA, un_catalogo

SANTIAGO = ZoneInfo("America/Santiago")
TARIFA_MINIMA = 40
# Semana del lunes 30-nov al lunes 7-dic (hora de Chile) y un «hoy» dentro de ella.
INICIO, FIN = semana_que_contiene(date(2026, 12, 2), SANTIAGO)
HOY = date(2026, 12, 3)


def _en(dia: int, hora: int = 12, minuto: int = 0, mes: int = 12) -> datetime:
    return datetime(2026, mes, dia, hora, minuto, tzinfo=SANTIAGO)


def _oportunidad(id: str, monto: int | None = None) -> Oportunidad:
    return Oportunidad(
        id=id,
        prospecto_id=f"pr-{id}",
        titulo=f"Proyecto {id}",
        creada_en=AHORA,
        actualizada_en=AHORA,
        monto_estimado_usd=monto,
    )


def _recorrer(o: Oportunidad, pasos: list[tuple[Etapa, datetime]]) -> Oportunidad:
    for etapa, momento in pasos:
        o = o.avanzar(etapa, momento, motivo="Sin presupuesto" if etapa is Etapa.PERDIDO else None)
    return o


def _contrato(id: str, plan: str = "estandar", inicio: date = date(2026, 11, 1)) -> Contrato:
    return Contrato.firmar(
        id=id,
        oportunidad_id=f"op-{id}",
        prospecto_id=f"pr-{id}",
        empresa=f"Empresa {id}",
        plan=un_catalogo().buscar_plan(plan),
        inicio=inicio,
        momento=AHORA,
    )


def _medir(oportunidades: list[Oportunidad], contratos: list[Contrato]) -> MetricasSemana:
    return medir_semana(oportunidades, contratos, INICIO, FIN, HOY, TARIFA_MINIMA)


def test_cuenta_por_eventos_en_el_intervalo_semiabierto() -> None:
    o1 = _recorrer(
        _oportunidad("o1", 1000),
        [
            (Etapa.CONTACTADO, _en(30, 0, 0, mes=11)),  # el borde de apertura SÍ entra
            (Etapa.PROPUESTA, _en(3)),
            (Etapa.GANADO, _en(4)),
        ],
    )
    o2 = _recorrer(
        _oportunidad("o2"),
        [
            (Etapa.CONTACTADO, _en(29, 23, 59, mes=11)),  # domingo 23:59: semana anterior
            (Etapa.REUNION, _en(1)),
            (Etapa.PERDIDO, _en(2)),
        ],
    )
    o3 = _recorrer(_oportunidad("o3"), [(Etapa.CONTACTADO, _en(7, 0, 0))])  # el cierre NO entra
    m = _medir([o1, o2, o3], [])
    assert (m.contactos, m.reuniones, m.propuestas, m.ganadas, m.perdidas) == (1, 1, 1, 1, 1)
    assert (m.inicio, m.fin) == (INICIO, FIN)


def test_facturado_suma_el_monto_de_las_ganadas_de_la_semana() -> None:
    ganada_con_monto = _recorrer(
        _oportunidad("a", 1000), [(Etapa.CONTACTADO, _en(1)), (Etapa.PROPUESTA, _en(2)),
                                  (Etapa.GANADO, _en(3))]
    )  # fmt: skip
    ganada_sin_monto = _recorrer(
        _oportunidad("b"), [(Etapa.CONTACTADO, _en(1)), (Etapa.PROPUESTA, _en(2)),
                            (Etapa.GANADO, _en(3))]
    )  # fmt: skip
    ganada_otra_semana = _recorrer(
        _oportunidad("c", 5000),
        [(Etapa.CONTACTADO, _en(20, mes=11)), (Etapa.PROPUESTA, _en(21, mes=11)),
         (Etapa.GANADO, _en(22, mes=11))],
    )  # fmt: skip
    m = _medir([ganada_con_monto, ganada_sin_monto, ganada_otra_semana], [])
    assert m.ganadas == 2
    assert m.facturado_desarrollo_usd == 1000  # sin monto cuenta 0; la de otra semana no suma


def test_la_meta_de_contactos_es_inclusiva() -> None:
    def con_contactos(n: int) -> list[Oportunidad]:
        return [_recorrer(_oportunidad(f"o{i}"), [(Etapa.CONTACTADO, _en(2))]) for i in range(n)]

    en_el_limite = _medir(con_contactos(META_CONTACTOS_SEMANA), [])
    assert (en_el_limite.contactos, en_el_limite.en_meta_contactos) == (25, True)
    debajo = _medir(con_contactos(META_CONTACTOS_SEMANA - 1), [])
    assert (debajo.contactos, debajo.en_meta_contactos) == (24, False)
    assert debajo.meta_contactos_semana == 25


def test_altas_y_bajas_comparan_fechas_locales_de_la_semana() -> None:
    alta_el_lunes = _contrato("a", inicio=date(2026, 11, 30))  # primer día de la semana
    alta_el_proximo_lunes = _contrato("b", inicio=date(2026, 12, 7))  # ya es otra semana
    alta_el_domingo_previo = _contrato("c", inicio=date(2026, 11, 29))
    baja_el_domingo = _contrato("d").terminar(date(2026, 12, 6), AHORA, "Fin")  # último día
    baja_el_lunes_siguiente = _contrato("e").terminar(date(2026, 12, 7), AHORA, "Fin")
    m = _medir(
        [],
        [alta_el_lunes, alta_el_proximo_lunes, alta_el_domingo_previo, baja_el_domingo,
         baja_el_lunes_siguiente],
    )  # fmt: skip
    assert m.altas == 1
    assert m.bajas == 1


def test_foto_a_hoy_mrr_clientes_y_metas() -> None:
    activo = _contrato("a", "estandar")
    pausado = _contrato("b", "pro").pausar(date(2026, 11, 20), AHORA)
    terminado = _contrato("c", "basico").terminar(date(2026, 11, 25), AHORA, "Fin")
    futuro = _contrato("d", "basico", inicio=date(2026, 12, 20))
    m = _medir([], [activo, pausado, terminado, futuro])
    assert m.mrr_usd == 300
    assert m.clientes_mantencion == 1
    assert (m.meta_mrr_usd, m.meta_clientes_mantencion) == (1500, 3)
    assert m.avisos_capacidad == ()


def test_senala_horas_excedidas_y_tarifa_bajo_el_minimo_este_mes() -> None:
    excedido = _contrato("a", "estandar").registrar_horas(date(2026, 12, 1), 5, "", AHORA)
    bajo_minimo = _contrato("b", "pro").registrar_horas(date(2026, 12, 2), 13, "", AHORA)
    en_regla = _contrato("c", "basico").registrar_horas(date(2026, 12, 2), 1, "", AHORA)
    del_mes_pasado = _contrato("d", "estandar").registrar_horas(date(2026, 11, 2), 9, "", AHORA)
    terminado = (
        _contrato("e", "estandar")
        .registrar_horas(date(2026, 12, 1), 9, "", AHORA)
        .terminar(date(2026, 12, 2), AHORA, "Fin")
    )
    m = _medir([], [excedido, bajo_minimo, en_regla, del_mes_pasado, terminado])
    assert [c.contrato_id for c in m.contratos_horas_excedidas] == ["a", "b"]
    assert m.contratos_horas_excedidas[0].empresa == "Empresa a"
    assert [c.contrato_id for c in m.contratos_bajo_minimo] == ["b"]  # 500 / 13 h = 38,5


def test_avisos_de_capacidad_llegan_a_las_metricas() -> None:
    cartera = [_contrato(f"c{i}", "basico") for i in range(5)]
    m = _medir([], cartera)
    assert len(m.avisos_capacidad) == 1
    assert m.clientes_mantencion == 5


def test_sin_datos_todo_en_cero() -> None:
    m = _medir([], [])
    assert (m.contactos, m.ganadas, m.facturado_desarrollo_usd, m.altas, m.bajas) == (0, 0, 0, 0, 0)
    assert (m.mrr_usd, m.clientes_mantencion, m.en_meta_contactos) == (0, 0, False)
    assert m.contratos_horas_excedidas == ()
    assert m.contratos_bajo_minimo == ()
