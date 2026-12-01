"""Dominio de los contratos de mantención: estados, historial, MRR, horas y capacidad.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-01
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import date, timedelta

import pytest

from applyops.domain.errores import ContratoInvalidoError, TransicionInvalidaError
from applyops.domain.servicios.contratos import (
    HORAS_MAX_REGISTRO,
    META_CLIENTES_MANTENCION,
    META_CONTACTOS_SEMANA,
    META_MRR_USD,
    TOPE_MANTENCIONES,
    TOPE_PRO,
    TRANSICIONES,
    Contrato,
    EstadoContrato,
    TipoEvento,
    avisos_capacidad,
    estado_en,
    horas_del_mes,
    mrr_en,
    resumir_horas,
    serie_mrr,
)
from applyops.domain.servicios.cotizacion import PlanMantencion
from tests.fakes import AHORA, un_catalogo

E = EstadoContrato
INICIO = date(2026, 1, 10)
TARIFA_MINIMA = 40


def _plan(clave: str) -> PlanMantencion:
    return un_catalogo().buscar_plan(clave)


def _contrato(
    id: str = "ct1", plan: str = "estandar", inicio: date = INICIO, empresa: str = "Acme"
) -> Contrato:
    return Contrato.firmar(
        id=id,
        oportunidad_id=f"op-{id}",
        prospecto_id=f"pr-{id}",
        empresa=empresa,
        plan=_plan(plan),
        inicio=inicio,
        momento=AHORA,
    )


def _en_estado(estado: EstadoContrato) -> Contrato:
    c = _contrato()
    if estado is E.PAUSADO:
        return c.pausar(date(2026, 2, 1), AHORA)
    if estado is E.TERMINADO:
        return c.terminar(date(2026, 2, 1), AHORA, "Cerró el negocio")
    return c


def test_las_metas_son_las_del_plan_de_negocio() -> None:
    assert (META_MRR_USD, META_CLIENTES_MANTENCION, META_CONTACTOS_SEMANA) == (1500, 3, 25)
    assert (TOPE_MANTENCIONES, TOPE_PRO) == (4, 2)


def test_firmar_copia_el_plan_y_abre_con_el_alta() -> None:
    c = _contrato()
    assert (c.plan_clave, c.plan_nombre, c.precio_mensual_usd, c.horas_mes) == (
        "estandar",
        "Estándar",
        300,
        4,
    )
    assert c.estado is E.ACTIVO
    assert c.fin is None
    assert len(c.historial) == 1
    alta = c.historial[0]
    assert (alta.tipo, alta.fecha, alta.estado_resultante) == (TipoEvento.ALTA, INICIO, E.ACTIVO)
    assert (alta.precio_mensual_usd, alta.horas_mes) == (300, 4)


@pytest.mark.parametrize(
    ("partida", "destino", "permitido"),
    [
        (E.ACTIVO, E.PAUSADO, True),
        (E.ACTIVO, E.TERMINADO, True),
        (E.ACTIVO, E.ACTIVO, False),
        (E.PAUSADO, E.ACTIVO, True),
        (E.PAUSADO, E.TERMINADO, True),
        (E.PAUSADO, E.PAUSADO, False),
        (E.TERMINADO, E.ACTIVO, False),
        (E.TERMINADO, E.PAUSADO, False),
        (E.TERMINADO, E.TERMINADO, False),
    ],
)
def test_transiciones(partida: EstadoContrato, destino: EstadoContrato, permitido: bool) -> None:
    c = _en_estado(partida)
    assert (destino in TRANSICIONES[partida]) is permitido
    assert (destino in c.siguientes) is permitido
    fecha = date(2026, 3, 1)
    acciones: dict[EstadoContrato, Callable[[Contrato], Contrato]] = {
        E.PAUSADO: lambda x: x.pausar(fecha, AHORA),
        E.ACTIVO: lambda x: x.reanudar(fecha, AHORA),
        E.TERMINADO: lambda x: x.terminar(fecha, AHORA, "Motivo"),
    }
    if permitido:
        assert acciones[destino](c).estado is destino
    else:
        with pytest.raises(TransicionInvalidaError):
            acciones[destino](c)


def test_terminar_exige_motivo_y_lo_guarda() -> None:
    c = _contrato()
    for vacio in ("", "   "):
        with pytest.raises(ContratoInvalidoError, match="motivo"):
            c.terminar(date(2026, 3, 1), AHORA, vacio)
    t = c.terminar(date(2026, 3, 1), AHORA, "  Cambió de proveedor ")
    assert (t.estado, t.fin, t.motivo_termino) == (
        E.TERMINADO,
        date(2026, 3, 1),
        "Cambió de proveedor",
    )
    assert t.historial[-1].tipo is TipoEvento.TERMINO
    assert t.siguientes == frozenset()
    assert t.terminado


def test_las_transiciones_no_mutan_el_original() -> None:
    c = _contrato()
    c.pausar(date(2026, 3, 1), AHORA)
    assert c.estado is E.ACTIVO
    assert len(c.historial) == 1


def test_fechas_hacia_atras_se_rechazan() -> None:
    c = _contrato()
    with pytest.raises(ContratoInvalidoError, match="anterior"):
        c.pausar(INICIO - timedelta(days=1), AHORA)  # antes del inicio
    pausado = c.pausar(date(2026, 3, 15), AHORA)
    with pytest.raises(ContratoInvalidoError, match="anterior"):
        pausado.reanudar(date(2026, 3, 14), AHORA)  # antes del último evento
    with pytest.raises(ContratoInvalidoError, match="anterior"):
        pausado.terminar(date(2026, 3, 14), AHORA, "Motivo")
    with pytest.raises(ContratoInvalidoError, match="anterior"):
        pausado.cambiar_plan(_plan("pro"), date(2026, 3, 14), AHORA)
    # El mismo día que el último evento sí vale.
    assert pausado.reanudar(date(2026, 3, 15), AHORA).estado is E.ACTIVO


def test_cambiar_plan_registra_el_evento_y_actualiza_precio_y_horas() -> None:
    c = _contrato().cambiar_plan(_plan("pro"), date(2026, 6, 1), AHORA, nota="Más tráfico")
    assert (c.plan_clave, c.precio_mensual_usd, c.horas_mes, c.estado) == ("pro", 500, 8, E.ACTIVO)
    evento = c.historial[-1]
    assert (evento.tipo, evento.precio_mensual_usd, evento.nota) == (
        TipoEvento.CAMBIO_PLAN,
        500,
        "Más tráfico",
    )


def test_cambiar_al_mismo_plan_se_rechaza() -> None:
    with pytest.raises(ContratoInvalidoError, match="ya está en el plan"):
        _contrato().cambiar_plan(_plan("estandar"), date(2026, 6, 1), AHORA)


def test_cambiar_plan_vale_pausado_pero_no_terminado() -> None:
    pausado = _en_estado(E.PAUSADO).cambiar_plan(_plan("basico"), date(2026, 3, 1), AHORA)
    assert (pausado.estado, pausado.precio_mensual_usd) == (E.PAUSADO, 150)
    with pytest.raises(TransicionInvalidaError):
        _en_estado(E.TERMINADO).cambiar_plan(_plan("basico"), date(2026, 3, 1), AHORA)


def test_invariantes() -> None:
    c = _contrato()
    with pytest.raises(ContratoInvalidoError, match="precio"):
        replace(c, precio_mensual_usd=0)
    with pytest.raises(ContratoInvalidoError, match="horas"):
        replace(c, horas_mes=-1)
    with pytest.raises(ContratoInvalidoError, match="empresa"):
        replace(c, empresa="  ")
    with pytest.raises(ContratoInvalidoError, match="alta"):
        replace(c, historial=())
    with pytest.raises(ContratoInvalidoError, match="inicio"):
        replace(c, inicio=INICIO + timedelta(days=1))
    with pytest.raises(ContratoInvalidoError, match="empresa"):
        _contrato(empresa=" ")
    assert replace(c, horas_mes=0).horas_mes == 0  # un plan sin horas incluidas es válido


def _ciclo_de_vida() -> Contrato:
    """Alta 10-ene, pausa 15-mar, reanuda 5-may, sube a Pro 1-jun y termina el 31-ago."""
    return (
        _contrato()
        .pausar(date(2026, 3, 15), AHORA)
        .reanudar(date(2026, 5, 5), AHORA)
        .cambiar_plan(_plan("pro"), date(2026, 6, 1), AHORA)
        .terminar(date(2026, 8, 31), AHORA, "Se fue a otro proveedor")
    )


def test_estado_en_reproduce_el_historial_dia_por_dia() -> None:
    c = _ciclo_de_vida()
    assert estado_en(c, INICIO - timedelta(days=1)) is None
    assert estado_en(c, INICIO) == (E.ACTIVO, 300)
    assert estado_en(c, date(2026, 3, 14)) == (E.ACTIVO, 300)
    assert estado_en(c, date(2026, 3, 15)) == (E.PAUSADO, 300)  # la fecha efectiva rige ese día
    assert estado_en(c, date(2026, 5, 4)) == (E.PAUSADO, 300)
    assert estado_en(c, date(2026, 5, 5)) == (E.ACTIVO, 300)
    assert estado_en(c, date(2026, 5, 31)) == (E.ACTIVO, 300)
    assert estado_en(c, date(2026, 6, 1)) == (E.ACTIVO, 500)
    assert estado_en(c, date(2026, 8, 30)) == (E.ACTIVO, 500)
    assert estado_en(c, date(2026, 8, 31)) == (E.TERMINADO, 500)
    assert estado_en(c, date(2030, 1, 1)) == (E.TERMINADO, 500)


def test_mrr_suma_solo_los_activos_ese_dia() -> None:
    c1 = _ciclo_de_vida()
    c2 = _contrato("ct2", "basico", inicio=date(2026, 4, 1))
    assert mrr_en([c1, c2], date(2026, 3, 31)) == 0  # c1 pausado, c2 aún no empieza
    assert mrr_en([c1, c2], date(2026, 4, 1)) == 150
    assert mrr_en([c1, c2], date(2026, 5, 5)) == 450
    assert mrr_en([c1, c2], date(2026, 6, 1)) == 650
    assert mrr_en([c1, c2], date(2026, 8, 31)) == 150  # el término del día 31 ya no suma
    assert mrr_en([], date(2026, 8, 31)) == 0


def test_serie_mrr_mes_a_mes_con_pausa_cambio_de_plan_y_termino() -> None:
    serie = serie_mrr([_ciclo_de_vida()], date(2026, 1, 1), date(2026, 9, 15))
    assert [(p.mes, p.mrr_usd) for p in serie] == [
        ("2026-01", 300),
        ("2026-02", 300),
        ("2026-03", 0),  # pausado desde el 15: a fin de mes no suma
        ("2026-04", 0),
        ("2026-05", 300),
        ("2026-06", 500),
        ("2026-07", 500),
        ("2026-08", 0),  # terminado el 31: el borde del último día ya no suma
        ("2026-09", 0),
    ]


def test_serie_mrr_mide_el_mes_en_curso_en_hasta() -> None:
    c = _contrato().terminar(date(2026, 9, 10), AHORA, "Fin")
    antes = serie_mrr([c], date(2026, 9, 1), date(2026, 9, 5))
    despues = serie_mrr([c], date(2026, 9, 1), date(2026, 9, 10))
    assert [p.mrr_usd for p in antes] == [300]
    assert [p.mrr_usd for p in despues] == [0]


def test_serie_mrr_cruza_el_cambio_de_anio_y_valida_el_rango() -> None:
    serie = serie_mrr([_contrato()], date(2026, 11, 20), date(2027, 2, 3))
    assert [p.mes for p in serie] == ["2026-11", "2026-12", "2027-01", "2027-02"]
    assert serie_mrr([_contrato()], date(2026, 5, 1), date(2026, 4, 30)) == []


def test_horas_se_suman_por_mes_calendario() -> None:
    c = _contrato()
    c = c.registrar_horas(date(2026, 2, 3), 1.5, "Parche", AHORA)
    c = c.registrar_horas(date(2026, 2, 28), 0.1, "", AHORA)
    c = c.registrar_horas(date(2026, 2, 28), 0.2, "", AHORA)
    c = c.registrar_horas(date(2026, 3, 1), 2, "", AHORA)
    assert horas_del_mes(c, 2026, 2) == 1.8  # sin ruido binario de 0.1 + 0.2
    assert horas_del_mes(c, 2026, 3) == 2
    assert horas_del_mes(c, 2026, 4) == 0
    assert horas_del_mes(c, 2025, 2) == 0  # otro año, mismo mes
    assert c.horas[0].nota == "Parche"


def test_horas_excedidas_solo_si_superan_las_del_plan() -> None:
    c = _contrato()  # Estándar: 4 h
    justo = c.registrar_horas(date(2026, 2, 3), 4, "", AHORA)
    assert resumir_horas(justo, 2026, 2, TARIFA_MINIMA).excedidas is False
    pasado = justo.registrar_horas(date(2026, 2, 4), 0.5, "", AHORA)
    r = resumir_horas(pasado, 2026, 2, TARIFA_MINIMA)
    assert (r.horas_usadas, r.horas_plan, r.excedidas) == (4.5, 4, True)


def test_tarifa_efectiva_es_none_sin_horas() -> None:
    r = resumir_horas(_contrato(), 2026, 2, TARIFA_MINIMA)
    assert (r.horas_usadas, r.tarifa_efectiva_usd, r.bajo_minimo, r.excedidas) == (
        0,
        None,
        False,
        False,
    )


def test_tarifa_efectiva_y_aviso_bajo_el_minimo() -> None:
    c = _contrato()  # USD 300 al mes
    caro = resumir_horas(c.registrar_horas(date(2026, 2, 3), 6, "", AHORA), 2026, 2, TARIFA_MINIMA)
    assert (caro.tarifa_efectiva_usd, caro.bajo_minimo) == (50, False)
    justo = resumir_horas(c.registrar_horas(date(2026, 2, 3), 7.5, "", AHORA), 2026, 2, 40)
    assert (justo.tarifa_efectiva_usd, justo.bajo_minimo) == (40, False)  # igual al mínimo no avisa
    barato = resumir_horas(c.registrar_horas(date(2026, 2, 3), 8, "", AHORA), 2026, 2, 40)
    assert (barato.tarifa_efectiva_usd, barato.bajo_minimo) == (37.5, True)


def test_el_resumen_usa_el_precio_y_las_horas_vigentes_al_ultimo_dia_del_mes() -> None:
    c = _contrato().registrar_horas(date(2026, 5, 10), 5, "", AHORA)
    c = c.cambiar_plan(_plan("pro"), date(2026, 6, 1), AHORA)
    c = c.registrar_horas(date(2026, 6, 10), 5, "", AHORA)
    mayo = resumir_horas(c, 2026, 5, TARIFA_MINIMA)
    junio = resumir_horas(c, 2026, 6, TARIFA_MINIMA)
    assert (mayo.horas_plan, mayo.excedidas, mayo.tarifa_efectiva_usd) == (4, True, 60)
    assert (junio.horas_plan, junio.excedidas, junio.tarifa_efectiva_usd) == (8, False, 100)
    # Un mes anterior al inicio usa el alta, sin romper.
    assert resumir_horas(c, 2025, 12, TARIFA_MINIMA).horas_plan == 4


def test_registrar_horas_valida_rango_y_fechas() -> None:
    c = _contrato()
    for invalida in (0, -1, HORAS_MAX_REGISTRO + 0.5):
        with pytest.raises(ContratoInvalidoError, match="horas"):
            c.registrar_horas(date(2026, 2, 3), invalida, "", AHORA)
    assert len(c.registrar_horas(date(2026, 2, 3), HORAS_MAX_REGISTRO, "", AHORA).horas) == 1
    with pytest.raises(ContratoInvalidoError, match="antes del inicio"):
        c.registrar_horas(INICIO - timedelta(days=1), 1, "", AHORA)
    terminado = c.terminar(date(2026, 3, 1), AHORA, "Fin")
    assert terminado.registrar_horas(date(2026, 3, 1), 1, "", AHORA).horas  # el día del término
    with pytest.raises(ContratoInvalidoError, match="después del término"):
        terminado.registrar_horas(date(2026, 3, 2), 1, "", AHORA)


def test_registrar_horas_vale_en_un_contrato_pausado() -> None:
    assert _en_estado(E.PAUSADO).registrar_horas(date(2026, 3, 1), 1, "", AHORA).horas


def _cartera(planes: list[str]) -> list[Contrato]:
    return [_contrato(f"ct{i}", plan) for i, plan in enumerate(planes)]


def test_capacidad_avisa_con_el_quinto_contrato() -> None:
    hoy = date(2026, 6, 1)
    assert avisos_capacidad(_cartera(["basico"] * TOPE_MANTENCIONES), hoy) == []
    avisos = avisos_capacidad(_cartera(["basico"] * (TOPE_MANTENCIONES + 1)), hoy)
    assert len(avisos) == 1
    assert "5 mantenciones" in avisos[0]


def test_capacidad_avisa_con_el_tercer_pro() -> None:
    hoy = date(2026, 6, 1)
    assert avisos_capacidad(_cartera(["pro", "pro", "estandar"]), hoy) == []
    avisos = avisos_capacidad(_cartera(["pro", "pro", "pro"]), hoy)
    assert len(avisos) == 1
    assert "3 planes Pro" in avisos[0]


def test_capacidad_cuenta_pausados_pero_no_terminados_ni_futuros() -> None:
    hoy = date(2026, 6, 1)
    cartera = _cartera(["basico"] * 4)
    pausado = _contrato("ct9").pausar(date(2026, 3, 1), AHORA)
    assert len(avisos_capacidad([*cartera, pausado], hoy)) == 1  # el pausado sigue siendo tuyo
    terminado = _contrato("ct9").terminar(date(2026, 3, 1), AHORA, "Fin")
    assert avisos_capacidad([*cartera, terminado], hoy) == []
    futuro = _contrato("ct9", inicio=date(2026, 7, 1))
    assert avisos_capacidad([*cartera, futuro], hoy) == []
    # El plan Pro se mide el día consultado: tras bajar de plan ya no cuenta como Pro.
    bajado = _contrato("ct5", "pro").cambiar_plan(_plan("basico"), date(2026, 5, 1), AHORA)
    assert avisos_capacidad([*_cartera(["pro", "pro"]), bajado], hoy) == []
