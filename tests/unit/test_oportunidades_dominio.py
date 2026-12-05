"""Puntaje de oportunidades externas (licitaciones y encargos): cada componente y cada descarte.

Congela las reglas del ADR 0002 aplicadas a oportunidades: lo desconocido vale la mitad (monto no
publicado, moneda sin rango, sin fecha de cierre, región no informada), descartar no borra (total 0,
motivo y desglose visibles) y el monto NO se convierte entre monedas.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-02
"""

from __future__ import annotations

from datetime import timedelta

import pytest

from applyops.domain.errores import (
    CriteriosOportunidadesInvalidosError,
    OportunidadExternaInvalidaError,
)
from applyops.domain.perfil import Skill
from applyops.domain.servicios.oportunidades_externas import (
    CriteriosOportunidades,
    PesosOportunidades,
    RangoMonto,
    construir_palabra,
    dias_hasta_cierre,
    puntuar_oportunidad,
)
from tests.fakes import AHORA, un_criterios, una_externa


def _por_nombre(puntaje, nombre):  # type: ignore[no-untyped-def]
    return next(c for c in puntaje.componentes if c.nombre == nombre)


def test_una_oportunidad_que_calza_con_todo_da_100() -> None:
    puntaje = puntuar_oportunidad(una_externa(), un_criterios(), AHORA)
    # Palabras: software(3)+sistema web(3)+API(2)+dashboard(1) = 9 ≥ saturación 8.
    assert puntaje.total == 100
    assert not puntaje.descartada
    assert [c.nombre for c in puntaje.componentes] == ["palabras", "monto", "plazo", "region"]


def test_la_clave_une_fuente_e_id() -> None:
    assert una_externa().clave == "mercadopublico:1000-1-LE26"


# --- palabras ---------------------------------------------------------------------------------


def test_palabras_suma_pesos_y_se_satura() -> None:
    una = una_externa(titulo="Servicio", descripcion="Se requiere una API")
    puntaje = _por_nombre(puntuar_oportunidad(una, un_criterios(), AHORA), "palabras")
    assert puntaje.puntos == pytest.approx(50 * 2 / 8)  # solo API (peso 2) de 8
    assert puntaje.detalle == "En la descripción: API"


def test_palabras_en_el_titulo_pesan_el_multiplicador() -> None:
    # El título dice de qué ES el encargo: API (peso 2) ahí cuenta ×2 por defecto = 4 de 8.
    una = una_externa(titulo="Servicio de API", descripcion="")
    puntaje = _por_nombre(puntuar_oportunidad(una, un_criterios(), AHORA), "palabras")
    assert puntaje.puntos == pytest.approx(50 * 4 / 8)
    assert puntaje.detalle == "En el título (×2): API"


def test_el_titulo_le_gana_a_una_descripcion_que_lista_todo() -> None:
    # El caso real que motivó el cambio: un encargo cuyo título nombra lo que buscas debe ganarle
    # a otro que solo lo menciona entre muchas cosas de su descripción.
    criterios = un_criterios(saturacion_palabras=12)
    en_titulo = una_externa(titulo="Automatización con API", descripcion="Proyecto de 3 meses")
    en_texto = una_externa(
        titulo="Ingeniero de soporte", descripcion="Stack: API, automatización y dashboard"
    )
    titulo = _por_nombre(puntuar_oportunidad(en_titulo, criterios, AHORA), "palabras")
    texto = _por_nombre(puntuar_oportunidad(en_texto, criterios, AHORA), "palabras")
    assert titulo.puntos > texto.puntos  # (2+2)×2 = 8 contra 2+2+1 = 5


def test_una_palabra_en_titulo_y_descripcion_cuenta_una_sola_vez() -> None:
    una = una_externa(titulo="Servicio de API", descripcion="La API debe ser REST")
    componente = _por_nombre(puntuar_oportunidad(una, un_criterios(), AHORA), "palabras")
    assert componente.puntos == pytest.approx(50 * 4 / 8)  # ×2 por el título, no ×2 + 1
    assert componente.detalle == "En el título (×2): API"


def test_se_puntua_el_titulo_que_se_guarda() -> None:
    # El repositorio guarda 500 caracteres de título y re-puntuar lee lo guardado: puntuar al
    # recolectar con el título entero daría otro resultado que re-puntuar (Sourcery, PR #24).
    largo = "x " * 260 + "API"  # «API» empieza después del carácter 500
    una = una_externa(titulo=largo, descripcion="")
    assert _por_nombre(puntuar_oportunidad(una, un_criterios(), AHORA), "palabras").puntos == 0
    con_obras = una_externa(titulo="x " * 260 + "obras", descripcion="")
    assert not puntuar_oportunidad(con_obras, un_criterios(), AHORA).descartada


def test_multiplicador_uno_trata_titulo_y_descripcion_igual() -> None:
    criterios = un_criterios(multiplicador_titulo=1)
    una = una_externa(titulo="Servicio de API", descripcion="Con dashboard")
    componente = _por_nombre(puntuar_oportunidad(una, criterios, AHORA), "palabras")
    assert componente.puntos == pytest.approx(50 * 3 / 8)  # API 2 + dashboard 1
    assert componente.detalle == "En el título: API · En la descripción: dashboard"


def test_palabras_sin_ninguna_coincidencia_da_cero_y_lo_dice() -> None:
    una = una_externa(titulo="Servicio de limpieza", descripcion="Limpieza de oficinas")
    componente = _por_nombre(puntuar_oportunidad(una, un_criterios(), AHORA), "palabras")
    assert componente.puntos == 0
    assert componente.detalle == "No menciona ninguna palabra clave"


def test_palabras_ignora_tildes_mayusculas_y_exige_palabra_completa() -> None:
    criterios = un_criterios()
    con_tildes = una_externa(titulo="AUTOMATIZACION de procesos", descripcion="")
    assert _por_nombre(puntuar_oportunidad(con_tildes, criterios, AHORA), "palabras").puntos > 0
    # «apis» no es «API»: la palabra debe estar completa.
    parcial = una_externa(titulo="Capis y rapis", descripcion="")
    assert _por_nombre(puntuar_oportunidad(parcial, criterios, AHORA), "palabras").puntos == 0


def test_palabras_usa_sinonimos_y_la_descripcion() -> None:
    una = una_externa(titulo="Servicio", descripcion="Se necesita software a medida")
    componente = _por_nombre(puntuar_oportunidad(una, un_criterios(), AHORA), "palabras")
    assert "desarrollo de software" in componente.detalle


# --- monto ------------------------------------------------------------------------------------


def test_monto_dentro_del_rango_vale_completo() -> None:
    componente = _por_nombre(puntuar_oportunidad(una_externa(), un_criterios(), AHORA), "monto")
    assert componente.puntos == 25
    assert "dentro de tu rango" in componente.detalle
    assert "CLP 8.000.000" in componente.detalle


def test_monto_bajo_el_minimo_es_proporcional() -> None:
    una = una_externa(monto=500_000.0)
    componente = _por_nombre(puntuar_oportunidad(una, un_criterios(), AHORA), "monto")
    assert componente.puntos == pytest.approx(25 * 0.5)
    assert "bajo tu rango" in componente.detalle


def test_monto_sobre_el_maximo_es_proporcional_al_reves() -> None:
    una = una_externa(monto=50_000_000.0)
    componente = _por_nombre(puntuar_oportunidad(una, un_criterios(), AHORA), "monto")
    assert componente.puntos == pytest.approx(25 * 0.5)
    assert "sobre tu rango" in componente.detalle


def test_monto_no_publicado_vale_la_mitad_no_cero() -> None:
    una = una_externa(monto=None, moneda=None)
    componente = _por_nombre(puntuar_oportunidad(una, un_criterios(), AHORA), "monto")
    assert componente.puntos == 12.5
    assert componente.detalle == "Monto no publicado"


def test_monto_en_otra_moneda_sin_rango_vale_la_mitad_y_no_se_convierte() -> None:
    """UF (CLF) no tiene rango: no se convierte a pesos, se deja a la mitad y se dice."""
    una = una_externa(monto=1500.5, moneda="CLF")
    componente = _por_nombre(puntuar_oportunidad(una, un_criterios(), AHORA), "monto")
    assert componente.puntos == 12.5
    assert "CLF 1.500,50" in componente.detalle
    assert "sin rango definido" in componente.detalle


def test_monto_en_usd_se_compara_con_el_rango_de_usd_no_el_de_clp() -> None:
    una = una_externa(monto=3000.0, moneda="USD")  # 3.000 cabe en USD 1.500–20.000
    assert _por_nombre(puntuar_oportunidad(una, un_criterios(), AHORA), "monto").puntos == 25


def test_monto_con_moneda_en_minusculas_usa_su_rango() -> None:
    una = una_externa(monto=3000.0, moneda="usd")
    assert _por_nombre(puntuar_oportunidad(una, un_criterios(), AHORA), "monto").puntos == 25


# --- plazo ------------------------------------------------------------------------------------


def test_plazo_con_margen_suficiente_vale_completo() -> None:
    componente = _por_nombre(puntuar_oportunidad(una_externa(), un_criterios(), AHORA), "plazo")
    assert componente.puntos == 15
    assert "Cierra en 10 días" in componente.detalle


def test_plazo_corto_es_proporcional_a_los_dias_de_margen() -> None:
    una = una_externa(cierra_en=AHORA + timedelta(days=2))
    componente = _por_nombre(puntuar_oportunidad(una, un_criterios(), AHORA), "plazo")
    assert componente.puntos == pytest.approx(15 * 2 / 5)
    assert "menos de los 5 de margen" in componente.detalle


def test_plazo_sin_fecha_de_cierre_vale_la_mitad() -> None:
    una = una_externa(cierra_en=None)
    componente = _por_nombre(puntuar_oportunidad(una, un_criterios(), AHORA), "plazo")
    assert componente.puntos == 7.5
    assert componente.detalle == "Sin fecha de cierre"


def test_dias_hasta_cierre() -> None:
    assert dias_hasta_cierre(una_externa(), AHORA) == pytest.approx(10)
    assert dias_hasta_cierre(una_externa(cierra_en=None), AHORA) is None
    assert dias_hasta_cierre(una_externa(cierra_en=AHORA - timedelta(days=1)), AHORA) < 0


# --- región -----------------------------------------------------------------------------------


def test_region_sin_restriccion_vale_completo() -> None:
    componente = _por_nombre(puntuar_oportunidad(una_externa(), un_criterios(), AHORA), "region")
    assert (componente.puntos, componente.detalle) == (10, "Sin restricción de región")


def test_region_dentro_de_las_aceptadas_vale_completo() -> None:
    criterios = un_criterios(regiones=("Metropolitana",))
    componente = _por_nombre(puntuar_oportunidad(una_externa(), criterios, AHORA), "region")
    assert componente.puntos == 10


def test_region_fuera_de_las_aceptadas_da_cero() -> None:
    criterios = un_criterios(regiones=("Biobío",))
    componente = _por_nombre(puntuar_oportunidad(una_externa(), criterios, AHORA), "region")
    assert componente.puntos == 0
    assert "fuera de tus regiones" in componente.detalle


def test_region_desconocida_con_restriccion_vale_la_mitad() -> None:
    criterios = un_criterios(regiones=("Metropolitana",))
    componente = _por_nombre(
        puntuar_oportunidad(una_externa(region=None), criterios, AHORA), "region"
    )
    assert componente.puntos == 5
    assert componente.detalle == "Región no informada"


# --- descartes --------------------------------------------------------------------------------


def test_palabra_excluida_en_el_titulo_descarta_y_conserva_el_desglose() -> None:
    una = una_externa(titulo="Obras de mejoramiento con software")
    puntaje = puntuar_oportunidad(una, un_criterios(), AHORA)
    assert puntaje.total == 0
    assert puntaje.descarte == "El título contiene «obras»"
    assert len(puntaje.componentes) == 4, "descartar no borra el desglose"


def test_palabra_excluida_solo_en_la_descripcion_no_descarta() -> None:
    una = una_externa(descripcion="Incluye sistema web y también obras menores")
    assert not puntuar_oportunidad(una, un_criterios(), AHORA).descartada


def test_excluida_de_varias_palabras_se_reconoce() -> None:
    una = una_externa(titulo="Arriendo de inmueble con sistema web")
    assert puntuar_oportunidad(una, un_criterios(), AHORA).descarte == (
        "El título contiene «arriendo de inmueble»"
    )


def test_cierre_ya_pasado_descarta() -> None:
    una = una_externa(cierra_en=AHORA - timedelta(hours=1))
    puntaje = puntuar_oportunidad(una, un_criterios(), AHORA)
    assert (puntaje.total, puntaje.descarte) == (0, "El plazo de cierre ya pasó")
    assert _por_nombre(puntaje, "plazo").puntos == 0


def test_tipo_no_permitido_descarta() -> None:
    puntaje = puntuar_oportunidad(una_externa(tipo="LP"), un_criterios(), AHORA)
    assert (puntaje.total, puntaje.descarte) == (0, "Tipo «LP» no permitido")


def test_tipo_permitido_se_compara_sin_distinguir_mayusculas() -> None:
    assert not puntuar_oportunidad(una_externa(tipo="le"), un_criterios(), AHORA).descartada
    assert not puntuar_oportunidad(una_externa(tipo="freelance"), un_criterios(), AHORA).descartada


def test_tipo_desconocido_no_descarta() -> None:
    assert not puntuar_oportunidad(una_externa(tipo=None), un_criterios(), AHORA).descartada


def test_el_puntaje_es_determinista() -> None:
    assert puntuar_oportunidad(una_externa(), un_criterios(), AHORA) == puntuar_oportunidad(
        una_externa(), un_criterios(), AHORA
    )


# --- invariantes ------------------------------------------------------------------------------


def test_los_pesos_deben_sumar_100() -> None:
    with pytest.raises(CriteriosOportunidadesInvalidosError, match="suman 90"):
        PesosOportunidades(palabras=40)
    with pytest.raises(CriteriosOportunidadesInvalidosError, match="negativos: monto"):
        PesosOportunidades(palabras=80, monto=-5, plazo=15, region=10)


def test_pesos_personalizados_que_suman_100_son_validos() -> None:
    pesos = PesosOportunidades(palabras=70, monto=10, plazo=10, region=10)
    puntaje = puntuar_oportunidad(una_externa(), un_criterios(pesos=pesos), AHORA)
    assert puntaje.total == 100


def test_rango_de_monto_invertido_es_invalido() -> None:
    with pytest.raises(CriteriosOportunidadesInvalidosError):
        RangoMonto(10, 5)
    with pytest.raises(CriteriosOportunidadesInvalidosError):
        RangoMonto(-1, 5)


def test_criterios_exigen_palabras_y_valores_validos() -> None:
    with pytest.raises(CriteriosOportunidadesInvalidosError, match="palabra clave"):
        CriteriosOportunidades(palabras=())
    with pytest.raises(CriteriosOportunidadesInvalidosError, match="saturacion"):
        CriteriosOportunidades(palabras=(Skill("x"),), saturacion_palabras=0)
    with pytest.raises(CriteriosOportunidadesInvalidosError, match="dias_minimos"):
        CriteriosOportunidades(palabras=(Skill("x"),), dias_minimos_preparacion=-1)
    with pytest.raises(CriteriosOportunidadesInvalidosError, match="multiplicador_titulo"):
        CriteriosOportunidades(palabras=(Skill("x"),), multiplicador_titulo=0)
    with pytest.raises(CriteriosOportunidadesInvalidosError, match="entre 1 y 10"):
        CriteriosOportunidades(palabras=(Skill("x"),), multiplicador_titulo=11)


def test_los_campos_existentes_conservan_su_posicion() -> None:
    # multiplicador_titulo se agregó AL FINAL: quien construía por posición no cambia de campo.
    criterios = CriteriosOportunidades((Skill("x"),), 8, ("obra",))
    assert criterios.saturacion_palabras == 8
    assert criterios.palabras_excluidas == ("obra",)
    assert criterios.multiplicador_titulo == 2


def test_construir_palabra_traduce_el_error_de_peso() -> None:
    assert construir_palabra("API", 2, ("apis",)).terminos == ("API", "apis")
    with pytest.raises(CriteriosOportunidadesInvalidosError, match="fuera de 1–3"):
        construir_palabra("API", 5, ())


def test_terminos_de_interes_reune_nombres_y_sinonimos() -> None:
    assert "software a medida" in un_criterios().terminos_de_interes()
    assert "API" in un_criterios().terminos_de_interes()


@pytest.mark.parametrize("campo", ["fuente", "id_externo", "titulo", "comprador", "url"])
def test_la_oportunidad_exige_sus_campos_obligatorios(campo: str) -> None:
    with pytest.raises(OportunidadExternaInvalidaError, match=campo):
        una_externa(**{campo: "  "})


def test_el_monto_no_puede_ser_negativo() -> None:
    with pytest.raises(OportunidadExternaInvalidaError, match="negativo"):
        una_externa(monto=-1.0)
