"""Dominio del seguimiento de postulaciones: transiciones, notas, plazos y resumen semanal.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-01
"""

from __future__ import annotations

from dataclasses import FrozenInstanceError, replace
from datetime import UTC, datetime, timedelta

import pytest

from applyops.domain.errores import PostulacionInvalidaError, TransicionInvalidaError
from applyops.domain.postulaciones import (
    DIAS_SEGUIMIENTO,
    ESTADOS_ABIERTOS_SEGUIMIENTO,
    TRANSICIONES,
    EstadoPostulacion,
    Postulacion,
    proximo_seguimiento,
    resumir_semana,
    toca_seguimiento,
)
from tests.fakes import AHORA

E = EstadoPostulacion
LUNES = datetime(2026, 11, 23, tzinfo=UTC)
PROXIMO_LUNES = LUNES + timedelta(days=7)


def _postulacion(**cambios: object) -> Postulacion:
    datos: dict[str, object] = {
        "id": "po1",
        "oferta_clave": "falsa:1",
        "titulo": "Backend Python",
        "empresa": "ACME",
        "url": "https://ejemplo.cl/1",
        "creada_en": AHORA,
        "actualizada_en": AHORA,
    }
    datos.update(cambios)
    return Postulacion(**datos)  # type: ignore[arg-type]


def _en(estado: EstadoPostulacion) -> Postulacion:
    return _postulacion(estado=estado)


def _llevada_a(*pasos: EstadoPostulacion, desde: datetime = AHORA) -> Postulacion:
    p = _postulacion(creada_en=desde, actualizada_en=desde)
    for i, destino in enumerate(pasos, start=1):
        p = p.avanzar(destino, desde + timedelta(hours=i))
    return p


@pytest.mark.parametrize(
    ("origen", "destino"),
    [(o, d) for o in E for d in E],
    ids=lambda e: e.value,
)
def test_transiciones_validas_e_invalidas(origen: E, destino: E) -> None:
    p = _en(origen)
    momento = AHORA + timedelta(days=1)
    if destino in TRANSICIONES[origen]:
        movida = p.avanzar(destino, momento, nota=" llamada ")
        assert movida.estado is destino
        assert movida.actualizada_en == momento
        assert movida.historial[-1].desde is origen
        assert movida.historial[-1].hacia is destino
        assert movida.historial[-1].nota == "llamada"
    else:
        with pytest.raises(TransicionInvalidaError):
            p.avanzar(destino, momento)


def test_tabla_de_transiciones_decidida() -> None:
    assert TRANSICIONES[E.GUARDADA] == {E.POSTULADA, E.RETIRADA}
    assert TRANSICIONES[E.POSTULADA] == {E.ENTREVISTA, E.OFERTA, E.RECHAZADA, E.RETIRADA}
    assert TRANSICIONES[E.ENTREVISTA] == {E.OFERTA, E.RECHAZADA, E.RETIRADA}
    assert TRANSICIONES[E.OFERTA] == {E.ACEPTADA, E.RECHAZADA, E.RETIRADA}
    for terminal in (E.ACEPTADA, E.RECHAZADA, E.RETIRADA):
        assert _en(terminal).cerrada
        assert _en(terminal).siguientes == frozenset()
    assert not _en(E.GUARDADA).cerrada


def test_postulada_en_se_fija_solo_la_primera_vez() -> None:
    p = _postulacion()
    assert p.postulada_en is None
    postulada = p.avanzar(E.POSTULADA, AHORA + timedelta(days=1))
    assert postulada.postulada_en == AHORA + timedelta(days=1)
    avanzada = postulada.avanzar(E.ENTREVISTA, AHORA + timedelta(days=5))
    assert avanzada.postulada_en == AHORA + timedelta(days=1)


def test_saltar_de_guardada_a_retirada_deja_postulada_en_vacia() -> None:
    p = _postulacion().avanzar(E.RETIRADA, AHORA + timedelta(days=1))
    assert p.postulada_en is None
    assert p.cerrada


def test_motivo_es_opcional_y_solo_se_guarda_al_rechazar_o_retirar() -> None:
    sin_motivo = _en(E.POSTULADA).avanzar(E.RECHAZADA, AHORA)
    assert sin_motivo.motivo_cierre is None
    con_motivo = _en(E.POSTULADA).avanzar(E.RECHAZADA, AHORA, motivo="  Buscan más senior ")
    assert con_motivo.motivo_cierre == "Buscan más senior"
    retirada = _en(E.OFERTA).avanzar(E.RETIRADA, AHORA, motivo="Sueldo bajo")
    assert retirada.motivo_cierre == "Sueldo bajo"
    # Un motivo en un paso que no cierra se descarta.
    assert _en(E.POSTULADA).avanzar(E.ENTREVISTA, AHORA, motivo="x").motivo_cierre is None


def test_anotar_suma_un_evento_sin_cambiar_de_estado_y_corre_el_reloj() -> None:
    p = _en(E.ENTREVISTA)
    despues = AHORA + timedelta(days=3)
    anotada = p.anotar("  Ronda técnica el jueves ", despues)
    assert anotada.estado is E.ENTREVISTA
    assert anotada.actualizada_en == despues
    evento = anotada.historial[-1]
    assert (evento.desde, evento.hacia) == (E.ENTREVISTA, E.ENTREVISTA)
    assert evento.nota == "Ronda técnica el jueves"
    assert not evento.cambia_estado
    assert proximo_seguimiento(anotada) == despues + timedelta(days=DIAS_SEGUIMIENTO)


@pytest.mark.parametrize("texto", ["", "   ", "\n"])
def test_anotar_vacio_falla(texto: str) -> None:
    with pytest.raises(PostulacionInvalidaError):
        _postulacion().anotar(texto, AHORA)


def test_anotar_se_permite_en_una_postulacion_cerrada() -> None:
    cerrada = _en(E.RECHAZADA).anotar("Me escribieron para agradecer", AHORA)
    assert cerrada.estado is E.RECHAZADA
    assert len(cerrada.historial) == 1


@pytest.mark.parametrize("campo", ["titulo", "url"])
def test_exige_titulo_y_url(campo: str) -> None:
    with pytest.raises(PostulacionInvalidaError):
        _postulacion(**{campo: "  "})


def test_inmutabilidad() -> None:
    p = _postulacion()
    movida = p.avanzar(E.POSTULADA, AHORA)
    anotada = p.anotar("hola", AHORA)
    assert p.estado is E.GUARDADA
    assert p.historial == ()
    assert movida is not p
    assert anotada is not p
    with pytest.raises(FrozenInstanceError):
        p.estado = E.POSTULADA  # type: ignore[misc]


def test_seguimiento_solo_en_estados_abiertos() -> None:
    for estado in E:
        p = _en(estado)
        esperado = (
            AHORA + timedelta(days=DIAS_SEGUIMIENTO)
            if estado in ESTADOS_ABIERTOS_SEGUIMIENTO
            else None
        )
        assert proximo_seguimiento(p) == esperado
    assert {E.POSTULADA, E.ENTREVISTA, E.OFERTA} == ESTADOS_ABIERTOS_SEGUIMIENTO


def test_toca_seguimiento_en_el_borde_exacto_de_siete_dias() -> None:
    p = _en(E.POSTULADA)
    limite = AHORA + timedelta(days=DIAS_SEGUIMIENTO)
    assert not toca_seguimiento(p, limite - timedelta(microseconds=1))
    assert toca_seguimiento(p, limite)
    assert toca_seguimiento(p, limite + timedelta(days=30))
    # Las cerradas y las guardadas nunca tocan, por viejas que sean.
    assert not toca_seguimiento(_en(E.GUARDADA), limite + timedelta(days=365))
    assert not toca_seguimiento(_en(E.RECHAZADA), limite + timedelta(days=365))


def test_resumen_cuenta_eventos_dentro_de_la_semana() -> None:
    # Postulada el miércoles y entrevista el viernes de la misma semana.
    p1 = _llevada_a(E.POSTULADA, E.ENTREVISTA, desde=LUNES + timedelta(days=2))
    # Postulada la semana anterior: no cuenta como postulada de esta semana, pero su oferta sí.
    p2 = (
        _postulacion(id="po2", oferta_clave="falsa:2")
        .avanzar(E.POSTULADA, LUNES - timedelta(days=3))
        .avanzar(E.OFERTA, LUNES + timedelta(days=1))
    )
    resumen = resumir_semana([p1, p2], LUNES, PROXIMO_LUNES, ahora=LUNES + timedelta(days=4))
    assert resumen.postuladas == 1
    assert resumen.entrevistas == 1
    assert resumen.ofertas == 1
    assert (resumen.rechazos, resumen.retiradas, resumen.aceptadas) == (0, 0, 0)
    assert resumen.activas == 2


def test_resumen_respeta_los_bordes_inicio_incluido_fin_excluido() -> None:
    en_inicio = _postulacion(id="a", oferta_clave="x:a").avanzar(E.POSTULADA, LUNES)
    en_fin = _postulacion(id="b", oferta_clave="x:b").avanzar(E.POSTULADA, PROXIMO_LUNES)
    justo_antes = _postulacion(id="c", oferta_clave="x:c").avanzar(
        E.POSTULADA, LUNES - timedelta(microseconds=1)
    )
    resumen = resumir_semana([en_inicio, en_fin, justo_antes], LUNES, PROXIMO_LUNES, ahora=LUNES)
    assert resumen.postuladas == 1


def test_resumen_no_cuenta_las_notas_como_cambios() -> None:
    p = _llevada_a(E.POSTULADA, desde=LUNES).anotar(
        "Escribí al reclutador", LUNES + timedelta(days=2)
    )
    assert resumir_semana([p], LUNES, PROXIMO_LUNES, ahora=PROXIMO_LUNES).postuladas == 1


def test_resumen_cuenta_cierres() -> None:
    rechazada = _llevada_a(E.POSTULADA, E.RECHAZADA, desde=LUNES)
    retirada = replace(_llevada_a(E.RETIRADA, desde=LUNES), id="po2", oferta_clave="x:2")
    aceptada = replace(
        _llevada_a(E.POSTULADA, E.OFERTA, E.ACEPTADA, desde=LUNES), id="po3", oferta_clave="x:3"
    )
    resumen = resumir_semana(
        [rechazada, retirada, aceptada], LUNES, PROXIMO_LUNES, ahora=PROXIMO_LUNES
    )
    assert (resumen.rechazos, resumen.retiradas, resumen.aceptadas) == (1, 1, 1)
    assert resumen.activas == 0


def test_meta_semanal() -> None:
    def postuladas(n: int) -> list[Postulacion]:
        return [
            _postulacion(id=f"p{i}", oferta_clave=f"x:{i}").avanzar(E.POSTULADA, LUNES)
            for i in range(n)
        ]

    ahora = LUNES + timedelta(days=1)
    cuatro = resumir_semana(postuladas(4), LUNES, PROXIMO_LUNES, ahora)
    cinco = resumir_semana(postuladas(5), LUNES, PROXIMO_LUNES, ahora)
    assert (cuatro.en_meta, cinco.en_meta) == (False, True)
    assert (cinco.meta_min, cinco.meta_max) == (5, 10)
    custom = resumir_semana(postuladas(2), LUNES, PROXIMO_LUNES, ahora, meta_min=2, meta_max=3)
    assert custom.en_meta
    assert (custom.meta_min, custom.meta_max) == (2, 3)


def test_tasa_de_respuesta_es_none_sin_datos_y_usa_todo_el_historico() -> None:
    sin_postular = [_postulacion()]
    assert resumir_semana([], LUNES, PROXIMO_LUNES, LUNES).tasa_respuesta is None
    assert resumir_semana(sin_postular, LUNES, PROXIMO_LUNES, LUNES).tasa_respuesta is None

    # Cuatro postuladas de hace meses (fuera de la semana): una con entrevista, una rechazada,
    # una retirada por mí (no es respuesta) y una sin novedades.
    antes = LUNES - timedelta(days=90)

    def vieja(id: str, *pasos: EstadoPostulacion) -> Postulacion:
        return replace(_llevada_a(*pasos, desde=antes), id=id, oferta_clave=f"x:{id}")

    historico = [
        vieja("a", E.POSTULADA, E.ENTREVISTA),
        vieja("b", E.POSTULADA, E.RECHAZADA),
        vieja("c", E.POSTULADA, E.RETIRADA),
        vieja("d", E.POSTULADA),
    ]
    resumen = resumir_semana(historico, LUNES, PROXIMO_LUNES, LUNES)
    assert resumen.postuladas == 0
    assert resumen.tasa_respuesta == pytest.approx(0.5)
    # Una postulación guardada y retirada sin postular no entra en el denominador.
    solo_guardada = replace(_llevada_a(E.RETIRADA, desde=antes), id="e", oferta_clave="x:e")
    otra = resumir_semana([*historico, solo_guardada], LUNES, PROXIMO_LUNES, LUNES)
    assert otra.tasa_respuesta == pytest.approx(0.5)


def test_tasa_cero_es_cero_y_no_none() -> None:
    sin_respuesta = _llevada_a(E.POSTULADA, desde=LUNES)
    assert resumir_semana([sin_respuesta], LUNES, PROXIMO_LUNES, LUNES).tasa_respuesta == 0.0


def test_pendientes_de_seguimiento_en_el_resumen() -> None:
    vieja = _llevada_a(E.POSTULADA, desde=LUNES - timedelta(days=20))
    reciente = replace(
        _llevada_a(E.POSTULADA, desde=LUNES + timedelta(days=1)), id="po2", oferta_clave="x:2"
    )
    ahora = LUNES + timedelta(days=3)
    assert (
        resumir_semana([vieja, reciente], LUNES, PROXIMO_LUNES, ahora).pendientes_seguimiento == 1
    )
