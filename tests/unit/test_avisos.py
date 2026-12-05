"""Resumen diario para n8n: reglas del dominio, caso de uso y `GET /avisos/diario`.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-04
"""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from applyops.domain.avisos import armar_resumen_diario
from applyops.domain.errores import AvisoInvalidoError
from applyops.domain.postulaciones import EstadoPostulacion, Postulacion
from applyops.domain.scoring import OfertaPuntuada, Puntaje
from applyops.domain.servicios.oportunidades_externas import OportunidadPuntuada
from applyops.main import crear_app
from tests.fakes import (
    AHORA,
    RepoEnMemoria,
    RepoOportunidadesEnMemoria,
    RepoPostulacionesEnMemoria,
    contenedor_de_prueba,
    una_externa,
    una_puntuada,
)

ZONA = ZoneInfo("America/Santiago")


def _oferta(
    id_externo: str, puntaje: int, horas_atras: float = 1, **cambios: object
) -> OfertaPuntuada:
    base = una_puntuada(id_externo=id_externo, titulo=f"Backend {id_externo}", **cambios)
    return replace(
        base,
        puntaje=Puntaje(total=puntaje, componentes=()),
        vista_en=AHORA - timedelta(hours=horas_atras),
    )


def _oportunidad(id_externo: str, puntaje: int, horas_atras: float = 1) -> OportunidadPuntuada:
    vista = AHORA - timedelta(hours=horas_atras)
    return OportunidadPuntuada(
        oportunidad=una_externa(id_externo=id_externo),
        puntaje=Puntaje(total=puntaje, componentes=()),
        vista_por_primera_vez=vista,
        vista_por_ultima_vez=vista,
    )


def _postulacion(id: str, dias_sin_novedad: int) -> Postulacion:
    momento = AHORA - timedelta(days=dias_sin_novedad)
    return Postulacion(
        id=id,
        oferta_clave=f"falsa:{id}",
        titulo=f"Data Engineer {id}",
        empresa="Foo",
        url=f"https://ejemplo.cl/{id}",
        creada_en=momento,
        actualizada_en=momento,
        estado=EstadoPostulacion.POSTULADA,
    )


class TestDominio:
    def test_solo_entran_las_nuevas_de_la_ventana_sobre_el_umbral_y_no_descartadas(self) -> None:
        ofertas = [
            _oferta("nueva", 85),
            _oferta("vieja", 95, horas_atras=30),  # fuera de la ventana de 24 h
            _oferta("baja", 40),  # bajo el umbral
            replace(
                _oferta("descartada", 90),
                puntaje=Puntaje(total=90, componentes=(), descarte="excluida"),
            ),
        ]
        resumen = armar_resumen_diario(ofertas, [], [], AHORA, ZONA)

        assert [e.referencia for e in resumen.seccion("ofertas").elementos] == ["falsa:nueva"]

    def test_ordena_por_puntaje_y_recorta_al_tope_informando_el_total(self) -> None:
        ofertas = [_oferta(str(i), 60 + i) for i in range(7)]
        resumen = armar_resumen_diario(ofertas, [], [], AHORA, ZONA, tope=3)

        seccion = resumen.seccion("ofertas")
        assert [e.puntaje for e in seccion.elementos] == [66, 65, 64]
        assert seccion.total == 7
        assert "Ofertas nuevas (3 de 7):" in resumen.texto()

    def test_seguimientos_no_dependen_de_la_ventana_y_sale_primero_el_mas_olvidado(self) -> None:
        resumen = armar_resumen_diario(
            [], [], [_postulacion("a", 8), _postulacion("b", 20)], AHORA, ZONA
        )

        assert [e.referencia for e in resumen.seccion("seguimientos").elementos] == ["b", "a"]
        assert "sin novedades desde 2026-11-05" in resumen.texto()

    def test_oportunidades_con_la_misma_regla(self) -> None:
        resumen = armar_resumen_diario(
            [], [_oportunidad("x", 70), _oportunidad("y", 90, horas_atras=48)], [], AHORA, ZONA
        )

        assert resumen.seccion("oportunidades").total == 1

    def test_sin_novedades_lo_dice_en_una_linea(self) -> None:
        resumen = armar_resumen_diario([], [], [], AHORA, ZONA)

        assert not resumen.hay_novedades
        assert resumen.texto() == "ApplyOps · resumen del 2026-11-25\nSin novedades desde ayer."

    def test_el_texto_trae_puntaje_titulo_origen_y_enlace(self) -> None:
        texto = armar_resumen_diario([_oferta("1", 80)], [], [], AHORA, ZONA).texto()

        assert "• 80 · Backend 1 — ACME\n  https://ejemplo.cl/ofertas/1" in texto

    @pytest.mark.parametrize(
        "parametros", [{"horas": 0}, {"tope": 0}, {"min_puntaje": -1}, {"min_puntaje": 101}]
    )
    def test_parametros_fuera_de_rango(self, parametros: dict[str, int]) -> None:
        with pytest.raises(AvisoInvalidoError):
            armar_resumen_diario([], [], [], AHORA, ZONA, **parametros)


class TestApi:
    def test_resumen_con_ofertas_seguimientos_y_oportunidades(self) -> None:
        repo = RepoEnMemoria()
        repo.guardar([_oferta("1", 80)])
        postulaciones = RepoPostulacionesEnMemoria()
        postulaciones.guardar(_postulacion("po1", 10))
        oportunidades = RepoOportunidadesEnMemoria()
        oportunidades.guardar([_oportunidad("op", 75)])
        app = crear_app(
            contenedor_de_prueba(
                repo, repo_postulaciones=postulaciones, repo_oportunidades=oportunidades
            )
        )

        with TestClient(app) as cliente:
            cuerpo = cliente.get("/avisos/diario").json()

        assert cuerpo["hay_novedades"] is True
        totales = {s["clave"]: s["total"] for s in cuerpo["secciones"]}
        assert totales == {"ofertas": 1, "seguimientos": 1, "oportunidades": 1}
        assert cuerpo["texto"].startswith("ApplyOps · resumen del 2026-11-25")

    def test_parametro_invalido_responde_422_con_el_contrato(self) -> None:
        with TestClient(crear_app(contenedor_de_prueba(RepoEnMemoria()))) as cliente:
            respuesta = cliente.get("/avisos/diario", params={"horas": 0})

        assert respuesta.status_code == 422
        assert respuesta.json()["error"]["codigo"] == "entrada_invalida"
