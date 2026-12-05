"""Casos de uso de las oportunidades externas: recolectar, consultar y llevar al embudo.

Congela: el candado, la fuente no configurada que no se ejecuta, la degradación por fuente, el
vencimiento solo con resultado completo, la idempotencia, y que «llevar al embudo» crea prospecto
y oportunidad una sola vez, no convierte monedas, deja el origen en la nota y conserva el vínculo
tras otra recolección. Nada de esto contacta a nadie (ADR 0003). Desde la 0.14.0, re-puntuar: lo
que una recolección no trajo se puntúa de nuevo con los criterios y el día actuales, solo el
puntaje, solo lo vigente y solo lo que cambió, bajo el mismo candado.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-05
"""

from __future__ import annotations

import logging
import threading
from datetime import timedelta

import pytest

from applyops.application.servicios.embudo import GestionarEmbudo
from applyops.application.servicios.oportunidades_externas import (
    ConsultarOportunidades,
    LlevarAlEmbudo,
    RecolectarOportunidades,
)
from applyops.domain.errores import (
    ApplyOpsError,
    OportunidadExternaNoEncontradaError,
    OportunidadExternaYaEnEmbudoError,
    RecoleccionOportunidadesEnCursoError,
)
from applyops.domain.servicios.embudo import Canal, Etapa
from applyops.domain.servicios.puertos import FiltroOportunidades
from tests.fakes import (
    AHORA,
    FuenteOportunidadesCaida,
    FuenteOportunidadesFalsa,
    RepoEmbudoEnMemoria,
    RepoOportunidadesEnMemoria,
    ids_secuenciales,
    un_criterios,
    una_externa,
)


def _gob(**cambios: object):  # type: ignore[no-untyped-def]
    base: dict[str, object] = {
        "fuente": "getonboard_freelance",
        "id_externo": "dev-ios-bc",
        "titulo": "Desarrollador API freelance",
        "comprador": "BC Tecnología",
        "tipo": "freelance",
        "monto": None,
        "moneda": None,
        "region": None,
        "cierra_en": None,
        "unidad": None,
        "url": "https://www.getonbrd.com/jobs/dev-ios-bc",
    }
    return una_externa(**{**base, **cambios})


def _recolector(
    fuentes: list,
    repo: RepoOportunidadesEnMemoria | None = None,  # type: ignore[type-arg]
) -> tuple[RecolectarOportunidades, RepoOportunidadesEnMemoria]:
    repo = repo if repo is not None else RepoOportunidadesEnMemoria()
    return RecolectarOportunidades(fuentes, repo, un_criterios(), reloj=lambda: AHORA), repo


# --- recolectar -------------------------------------------------------------------------------


def test_recolecta_puntua_y_guarda() -> None:
    fuente = FuenteOportunidadesFalsa("mercadopublico", [una_externa()])
    recolector, repo = _recolector([fuente])

    resumen = recolector.ejecutar()

    (resultado,) = resumen.resultados
    assert (resultado.estado, resultado.encontradas, resultado.nuevas) == ("ok", 1, 1)
    assert (resultado.actualizadas, resultado.vencidas, resultado.detalle) == (0, 0, "")
    guardada = repo.obtener("mercadopublico:1000-1-LE26")
    assert guardada.puntaje.total == 100
    assert guardada.vista_por_primera_vez == AHORA
    assert resumen.total_nuevas == 1


def test_una_fuente_no_configurada_no_se_ejecuta_ni_hace_ruido(
    caplog: pytest.LogCaptureFixture,
) -> None:
    sin_ticket = FuenteOportunidadesFalsa("mercadopublico", [una_externa()], configurada=False)
    recolector, repo = _recolector([sin_ticket])

    with caplog.at_level(logging.DEBUG):
        resumen = recolector.ejecutar()

    assert sin_ticket.llamadas == 0, "no se llama a la fuente"
    (resultado,) = resumen.resultados
    assert resultado.estado == "no_configurada"
    assert repo.filas == {}
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING], "sin error ni ruido"


def test_una_fuente_caida_degrada_y_la_otra_sigue() -> None:
    caida = FuenteOportunidadesCaida("mercadopublico", "10500 tras 3 intentos")
    sana = FuenteOportunidadesFalsa("getonboard_freelance", [_gob()])
    recolector, repo = _recolector([caida, sana])

    resumen = recolector.ejecutar()

    assert [(r.fuente, r.estado) for r in resumen.resultados] == [
        ("mercadopublico", "error"),
        ("getonboard_freelance", "ok"),
    ]
    assert resumen.resultados[0].detalle == "10500 tras 3 intentos"
    assert set(repo.filas) == {"getonboard_freelance:dev-ios-bc"}


def test_un_resultado_parcial_se_guarda_pero_no_vence_nada() -> None:
    primera = FuenteOportunidadesFalsa(
        "mercadopublico", [una_externa(), una_externa(id_externo="2")]
    )
    recolector, repo = _recolector([primera])
    recolector.ejecutar()

    primera.oportunidades = [una_externa()]  # la 2 ya no vino…
    primera.completa = False  # …pero el resultado quedó cortado por un tope
    primera.motivo = "cortada por el tope de detalles"
    resumen = recolector.ejecutar()

    (resultado,) = resumen.resultados
    assert (resultado.estado, resultado.vencidas) == ("parcial", 0)
    assert resultado.detalle == "cortada por el tope de detalles"
    assert repo.obtener("mercadopublico:2").vencida_en is None, "faltar no prueba que cerró"


def test_un_resultado_completo_vence_lo_que_ya_no_vino_y_reaparece_vigente() -> None:
    fuente = FuenteOportunidadesFalsa(
        "mercadopublico", [una_externa(), una_externa(id_externo="2")]
    )
    recolector, repo = _recolector([fuente])
    recolector.ejecutar()

    fuente.oportunidades = [una_externa()]
    resumen = recolector.ejecutar()
    assert resumen.resultados[0].vencidas == 1
    assert repo.obtener("mercadopublico:2").vencida

    fuente.oportunidades = [una_externa(), una_externa(id_externo="2")]
    recolector.ejecutar()
    assert not repo.obtener("mercadopublico:2").vencida


def test_el_vencimiento_es_por_fuente() -> None:
    mp = FuenteOportunidadesFalsa("mercadopublico", [una_externa()])
    gob = FuenteOportunidadesFalsa("getonboard_freelance", [_gob()])
    recolector, repo = _recolector([mp, gob])
    recolector.ejecutar()

    mp.oportunidades = []  # Mercado Público ya no trae nada; Get on Board sí
    recolector.ejecutar()
    assert repo.obtener("mercadopublico:1000-1-LE26").vencida
    assert not repo.obtener("getonboard_freelance:dev-ios-bc").vencida


def test_recolectar_dos_veces_es_idempotente_y_conserva_la_primera_vez_vista() -> None:
    reloj = [AHORA]
    fuente = FuenteOportunidadesFalsa("mercadopublico", [una_externa()])
    repo = RepoOportunidadesEnMemoria()
    recolector = RecolectarOportunidades([fuente], repo, un_criterios(), reloj=lambda: reloj[0])
    recolector.ejecutar()
    reloj[0] = AHORA + timedelta(days=1)
    resumen = recolector.ejecutar()

    assert (resumen.resultados[0].nuevas, resumen.resultados[0].actualizadas) == (0, 1)
    guardada = repo.obtener("mercadopublico:1000-1-LE26")
    assert guardada.vista_por_primera_vez == AHORA
    assert guardada.vista_por_ultima_vez == AHORA + timedelta(days=1)
    assert len(repo.filas) == 1


def test_duplicados_dentro_de_una_misma_fuente_se_unen() -> None:
    fuente = FuenteOportunidadesFalsa("mercadopublico", [una_externa(), una_externa()])
    recolector, repo = _recolector([fuente])
    resumen = recolector.ejecutar()
    assert resumen.resultados[0].encontradas == 1
    assert len(repo.filas) == 1


def test_una_descartada_se_guarda_con_su_motivo() -> None:
    fuente = FuenteOportunidadesFalsa("mercadopublico", [una_externa(titulo="Obras de software")])
    recolector, repo = _recolector([fuente])
    recolector.ejecutar()
    guardada = repo.obtener("mercadopublico:1000-1-LE26")
    assert guardada.puntaje.total == 0
    assert guardada.descartada_motivo == "El título contiene «obras»"


def test_el_candado_impide_dos_recolecciones_simultaneas() -> None:
    entro, soltar = threading.Event(), threading.Event()

    class Bloqueada(FuenteOportunidadesFalsa):
        def buscar(self):  # type: ignore[no-untyped-def]
            entro.set()
            soltar.wait(timeout=5)
            return super().buscar()

    recolector, _ = _recolector([Bloqueada("mercadopublico", [una_externa()])])
    hilo = threading.Thread(target=recolector.ejecutar)
    hilo.start()
    assert entro.wait(timeout=5)
    with pytest.raises(RecoleccionOportunidadesEnCursoError):
        recolector.ejecutar()
    soltar.set()
    hilo.join(timeout=5)
    recolector.ejecutar()  # el candado se soltó


def test_estado_de_las_fuentes_antes_y_despues_de_recolectar() -> None:
    recolector, _ = _recolector(
        [
            FuenteOportunidadesFalsa("mercadopublico", configurada=False),
            FuenteOportunidadesFalsa("getonboard_freelance", [_gob()]),
        ]
    )
    antes = recolector.estado_fuentes()
    assert [(e.nombre, e.configurada, e.ultima) for e in antes] == [
        ("mercadopublico", False, None),
        ("getonboard_freelance", True, None),
    ]
    recolector.ejecutar()
    despues = {e.nombre: e for e in recolector.estado_fuentes()}
    assert despues["mercadopublico"].ultima is not None
    assert despues["mercadopublico"].ultima.estado == "no_configurada"
    assert despues["getonboard_freelance"].ultima is not None
    assert despues["getonboard_freelance"].ultima.estado == "ok"
    assert despues["getonboard_freelance"].ultima_en == AHORA


# --- re-puntuar --------------------------------------------------------------------------------


class _RepoQueAnota(RepoOportunidadesEnMemoria):
    """Anota qué claves se re-puntuaron en cada llamada a `actualizar_puntajes`."""

    def __init__(self) -> None:
        super().__init__()
        self.repuntuadas: list[set[str]] = []

    def actualizar_puntajes(self, puntajes):  # type: ignore[no-untyped-def]
        self.repuntuadas.append(set(puntajes))
        return super().actualizar_puntajes(puntajes)


def _guardar_con(repo: RepoOportunidadesEnMemoria, *externas) -> None:  # type: ignore[no-untyped-def]
    """Deja las externas guardadas y puntuadas con los criterios de prueba de siempre."""
    RecolectarOportunidades(
        [FuenteOportunidadesFalsa("mercadopublico", list(externas))],
        repo,
        un_criterios(),
        reloj=lambda: AHORA,
    ).ejecutar()


def test_una_recoleccion_re_puntua_lo_que_su_fuente_no_trajo() -> None:
    # El caso de Sourcery (PR #23): con criterios nuevos, una fuente sin configurar (o parcial, o
    # caída) no trae su oportunidad, y antes quedaba con el puntaje de los criterios viejos.
    repo = RepoOportunidadesEnMemoria()
    _guardar_con(repo, una_externa())
    assert repo.obtener("mercadopublico:1000-1-LE26").puntaje.total == 100

    nuevos = un_criterios(palabras_excluidas=("software",))
    sin_ticket = FuenteOportunidadesFalsa("mercadopublico", configurada=False)
    RecolectarOportunidades([sin_ticket], repo, nuevos, reloj=lambda: AHORA).ejecutar()

    guardada = repo.obtener("mercadopublico:1000-1-LE26")
    assert guardada.puntaje.total == 0
    assert guardada.descartada_motivo == "El título contiene «software»"


def test_re_puntuar_solo_cambia_el_puntaje() -> None:
    repo = RepoOportunidadesEnMemoria()
    _guardar_con(repo, una_externa())
    repo.marcar_en_embudo("mercadopublico:1000-1-LE26", "op-1")
    antes = repo.obtener("mercadopublico:1000-1-LE26")

    despues_de = AHORA + timedelta(days=8)  # quedan 2 días de los 10: el plazo baja
    recolector = RecolectarOportunidades([], repo, un_criterios(), reloj=lambda: despues_de)
    assert recolector.repuntuar() == 1

    ahora = repo.obtener("mercadopublico:1000-1-LE26")
    assert ahora.puntaje.total < antes.puntaje.total
    assert (ahora.vista_por_primera_vez, ahora.vista_por_ultima_vez) == (
        antes.vista_por_primera_vez,
        antes.vista_por_ultima_vez,
    )
    assert (ahora.oportunidad_embudo_id, ahora.vencida_en) == ("op-1", None)


def test_re_puntuar_no_escribe_lo_que_no_cambio_ni_lo_vencido() -> None:
    repo = _RepoQueAnota()
    _guardar_con(repo, una_externa(), una_externa(id_externo="2"))
    repo.marcar_vencidas("mercadopublico", ["mercadopublico:1000-1-LE26"], AHORA)

    recolector = RecolectarOportunidades(
        [], repo, un_criterios(palabras_excluidas=("software",)), reloj=lambda: AHORA
    )
    assert recolector.repuntuar() == 1
    assert repo.repuntuadas[-1] == {"mercadopublico:1000-1-LE26"}, "la vencida no se toca"
    assert repo.obtener("mercadopublico:2").puntaje.total == 100, "la vencida conserva el suyo"

    assert recolector.repuntuar() == 0, "con los mismos criterios y día, nada cambia"


def test_lo_que_trajo_el_ciclo_no_se_re_puntua_otra_vez() -> None:
    # El reloj avanza 6 días por llamada: si el final del ciclo re-puntuara lo recién traído, su
    # plazo (cierra en 10 días) habría cambiado y aparecería entre las re-puntuadas. Así el test
    # falla si se ignora la exclusión, no solo si cambian los criterios (Sourcery, PR #24).
    repo = _RepoQueAnota()
    llamadas = iter(range(100))
    reloj = lambda: AHORA + timedelta(days=6 * next(llamadas))  # noqa: E731
    fuente = FuenteOportunidadesFalsa("mercadopublico", [una_externa(id_externo="nueva")])

    RecolectarOportunidades([fuente], repo, un_criterios(), reloj=reloj).ejecutar()

    assert repo.repuntuadas == [], "lo traído en el ciclo ya salió puntuado con ese día"


def test_lo_que_no_trajo_el_ciclo_si_se_re_puntua_con_el_dia_que_avanzo() -> None:
    repo = _RepoQueAnota()
    _guardar_con(repo, una_externa(id_externo="vieja"))
    llamadas = iter(range(100))
    reloj = lambda: AHORA + timedelta(days=6 * next(llamadas))  # noqa: E731
    fuente = FuenteOportunidadesFalsa("getonboard_freelance", [_gob()])

    RecolectarOportunidades([fuente], repo, un_criterios(), reloj=reloj).ejecutar()

    assert repo.repuntuadas == [{"mercadopublico:vieja"}]


def test_si_re_puntuar_falla_la_recoleccion_igual_informa_lo_guardado(
    caplog: pytest.LogCaptureFixture,
) -> None:
    class RepoQueFallaAlListar(RepoOportunidadesEnMemoria):
        def listar(self, filtro):  # type: ignore[no-untyped-def]
            raise ConnectionError("se cortó la base justo después de guardar")

    repo = RepoQueFallaAlListar()
    fuente = FuenteOportunidadesFalsa("mercadopublico", [una_externa()])
    recolector = RecolectarOportunidades([fuente], repo, un_criterios(), reloj=lambda: AHORA)

    with caplog.at_level(logging.WARNING):
        resumen = recolector.ejecutar()

    assert (resumen.resultados[0].estado, resumen.total_nuevas) == ("ok", 1)
    assert "mercadopublico:1000-1-LE26" in repo.filas, "lo de la fuente quedó guardado"
    assert "No se pudo re-puntuar al final de la recolección" in caplog.text


def test_re_puntuar_respeta_el_candado_de_la_recoleccion() -> None:
    entro, soltar = threading.Event(), threading.Event()

    class Bloqueada(FuenteOportunidadesFalsa):
        def buscar(self):  # type: ignore[no-untyped-def]
            entro.set()
            soltar.wait(timeout=5)
            return super().buscar()

    recolector, _ = _recolector([Bloqueada("mercadopublico", [una_externa()])])
    hilo = threading.Thread(target=recolector.ejecutar)
    hilo.start()
    assert entro.wait(timeout=5)
    with pytest.raises(RecoleccionOportunidadesEnCursoError):
        recolector.repuntuar()
    soltar.set()
    hilo.join(timeout=5)
    assert recolector.repuntuar() == 0  # el candado se soltó


# --- consultar --------------------------------------------------------------------------------


def _repo_con_dos() -> RepoOportunidadesEnMemoria:
    fuente = FuenteOportunidadesFalsa("mercadopublico", [una_externa()])
    gob = FuenteOportunidadesFalsa("getonboard_freelance", [_gob()])
    recolector, repo = _recolector([fuente, gob])
    recolector.ejecutar()
    return repo


def test_consultar_calcula_los_dias_al_cierre_con_el_reloj() -> None:
    consultar = ConsultarOportunidades(_repo_con_dos(), reloj=lambda: AHORA)
    por_clave = {x.puntuada.oportunidad.clave: x for x in consultar.listar(FiltroOportunidades())}
    assert por_clave["mercadopublico:1000-1-LE26"].dias_al_cierre == 10
    assert por_clave["getonboard_freelance:dev-ios-bc"].dias_al_cierre is None
    tarde = ConsultarOportunidades(_repo_con_dos(), reloj=lambda: AHORA + timedelta(days=12))
    assert tarde.obtener("mercadopublico:1000-1-LE26").dias_al_cierre == -2


def test_consultar_filtra_por_fuente_y_puntaje() -> None:
    consultar = ConsultarOportunidades(_repo_con_dos(), reloj=lambda: AHORA)
    solo_mp = consultar.listar(FiltroOportunidades(fuente="mercadopublico"))
    assert [x.puntuada.oportunidad.fuente for x in solo_mp] == ["mercadopublico"]
    assert consultar.listar(FiltroOportunidades(min_puntaje=100))[0].puntuada.puntaje.total == 100


def test_consultar_oculta_descartadas_y_vencidas_salvo_que_se_pidan() -> None:
    repo = RepoOportunidadesEnMemoria()
    fuente = FuenteOportunidadesFalsa(
        "mercadopublico", [una_externa(), una_externa(id_externo="2", titulo="Obras")]
    )
    recolector, _ = _recolector([fuente], repo)
    recolector.ejecutar()
    fuente.oportunidades = [una_externa(id_externo="2", titulo="Obras")]
    recolector.ejecutar()  # la 1 vence
    consultar = ConsultarOportunidades(repo, reloj=lambda: AHORA)

    assert consultar.listar(FiltroOportunidades()) == []
    claves = {
        x.puntuada.oportunidad.id_externo
        for x in consultar.listar(
            FiltroOportunidades(incluir_descartadas=True, incluir_vencidas=True)
        )
    }
    assert claves == {"1000-1-LE26", "2"}


def test_consultar_una_inexistente_lanza_no_encontrada() -> None:
    consultar = ConsultarOportunidades(RepoOportunidadesEnMemoria(), reloj=lambda: AHORA)
    with pytest.raises(OportunidadExternaNoEncontradaError):
        consultar.obtener("mercadopublico:no-existe")


# --- llevar al embudo -------------------------------------------------------------------------


def _llevar(
    externa=None,
    repo_embudo: RepoEmbudoEnMemoria | None = None,  # type: ignore[no-untyped-def]
) -> tuple[
    LlevarAlEmbudo, RepoOportunidadesEnMemoria, RepoEmbudoEnMemoria, RecolectarOportunidades
]:
    repo = RepoOportunidadesEnMemoria()
    embudo_repo = repo_embudo if repo_embudo is not None else RepoEmbudoEnMemoria()
    gestionar = GestionarEmbudo(embudo_repo, reloj=lambda: AHORA, generar_id=ids_secuenciales())
    fuente = FuenteOportunidadesFalsa("mercadopublico", [externa or una_externa()])
    recolector, _ = _recolector([fuente], repo)
    recolector.ejecutar()
    return LlevarAlEmbudo(repo, gestionar), repo, embudo_repo, recolector


def test_llevar_crea_prospecto_y_oportunidad_en_identificado() -> None:
    llevar, repo, embudo, _ = _llevar()

    llevada = llevar.ejecutar("mercadopublico:1000-1-LE26")

    prospecto = embudo.obtener_prospecto(llevada.prospecto_id)
    oportunidad = embudo.obtener_oportunidad(llevada.oportunidad_id)
    assert prospecto.empresa == "Municipalidad de Ejemplo"
    assert prospecto.canal is Canal.MERCADO_PUBLICO
    assert prospecto.rubro == "Sector público"
    assert prospecto.pais == "Chile"
    assert oportunidad.titulo == "Desarrollo de software para gestión de solicitudes"
    assert oportunidad.etapa is Etapa.IDENTIFICADO
    assert oportunidad.prospecto_id == prospecto.id
    assert repo.obtener("mercadopublico:1000-1-LE26").oportunidad_embudo_id == oportunidad.id


def test_la_nota_trae_origen_codigo_url_monto_y_cierre_sin_convertir() -> None:
    llevar, _, embudo, _ = _llevar()
    notas = embudo.obtener_prospecto(
        llevar.ejecutar("mercadopublico:1000-1-LE26").prospecto_id
    ).notas
    assert "Origen: mercadopublico, código 1000-1-LE26" in notas
    assert "idlicitacion=1000-1-LE26" in notas
    assert "Unidad compradora: Dirección de Tecnología" in notas
    assert "Monto estimado: CLP 8000000 (sin convertir)" in notas, (
        "ni notación científica ni conversión"
    )
    assert "Cierre: 2026-12-05T12:00+00:00" in notas


def test_el_monto_del_embudo_es_usd_y_en_otra_moneda_queda_vacio() -> None:
    en_clp, _, embudo, _ = _llevar(una_externa(monto=8_000_000.0, moneda="CLP"))
    id_clp = en_clp.ejecutar("mercadopublico:1000-1-LE26").oportunidad_id
    assert embudo.obtener_oportunidad(id_clp).monto_estimado_usd is None

    en_uf, _, embudo_uf, _ = _llevar(una_externa(monto=1500.5, moneda="CLF"))
    id_uf = en_uf.ejecutar("mercadopublico:1000-1-LE26").oportunidad_id
    assert embudo_uf.obtener_oportunidad(id_uf).monto_estimado_usd is None

    en_usd, _, embudo_usd, _ = _llevar(una_externa(monto=5000.4, moneda="USD"))
    id_usd = en_usd.ejecutar("mercadopublico:1000-1-LE26").oportunidad_id
    assert embudo_usd.obtener_oportunidad(id_usd).monto_estimado_usd == 5000


def test_un_encargo_de_getonboard_va_por_su_canal_y_sin_monto() -> None:
    repo = RepoOportunidadesEnMemoria()
    embudo = RepoEmbudoEnMemoria()
    gestionar = GestionarEmbudo(embudo, reloj=lambda: AHORA, generar_id=ids_secuenciales())
    recolector, _ = _recolector(
        [FuenteOportunidadesFalsa("getonboard_freelance", [_gob(monto=2500.0, moneda="USD")])], repo
    )
    recolector.ejecutar()

    llevada = LlevarAlEmbudo(repo, gestionar).ejecutar("getonboard_freelance:dev-ios-bc")

    prospecto = embudo.obtener_prospecto(llevada.prospecto_id)
    assert prospecto.canal is Canal.GETONBOARD
    assert prospecto.rubro == "" and prospecto.pais == ""
    # El sueldo mensual de un encargo no es el valor del proyecto: el monto del embudo queda vacío.
    assert embudo.obtener_oportunidad(llevada.oportunidad_id).monto_estimado_usd is None
    assert "Monto estimado: USD 2500 (sin convertir)" in prospecto.notas


def test_llevarla_por_segunda_vez_es_409_con_el_id_de_la_existente() -> None:
    llevar, _, embudo, _ = _llevar()
    primera = llevar.ejecutar("mercadopublico:1000-1-LE26")

    with pytest.raises(OportunidadExternaYaEnEmbudoError) as info:
        llevar.ejecutar("mercadopublico:1000-1-LE26")

    assert info.value.oportunidad_id == primera.oportunidad_id
    assert primera.oportunidad_id in str(info.value)
    assert len(embudo.prospectos) == 1, "no se duplicó el prospecto"


def test_el_vinculo_sobrevive_a_otra_recoleccion() -> None:
    llevar, repo, _, recolector = _llevar()
    llevada = llevar.ejecutar("mercadopublico:1000-1-LE26")

    recolector.ejecutar()  # vuelve a traer y a puntuar la misma licitación

    assert (
        repo.obtener("mercadopublico:1000-1-LE26").oportunidad_embudo_id == llevada.oportunidad_id
    )
    with pytest.raises(OportunidadExternaYaEnEmbudoError):
        llevar.ejecutar("mercadopublico:1000-1-LE26")


def test_si_la_oportunidad_del_embudo_se_borro_se_puede_llevar_de_nuevo() -> None:
    llevar, repo, embudo, _ = _llevar()
    primera = llevar.ejecutar("mercadopublico:1000-1-LE26")
    embudo.borrar_prospecto(primera.prospecto_id)  # supresión del prospecto (ADR 0003)

    segunda = llevar.ejecutar("mercadopublico:1000-1-LE26")

    assert segunda.oportunidad_id != primera.oportunidad_id
    assert (
        repo.obtener("mercadopublico:1000-1-LE26").oportunidad_embudo_id == segunda.oportunidad_id
    )


def test_llevar_una_inexistente_lanza_no_encontrada() -> None:
    llevar, _, _, _ = _llevar()
    with pytest.raises(OportunidadExternaNoEncontradaError):
        llevar.ejecutar("mercadopublico:no-existe")


def test_textos_largos_se_recortan_al_largo_de_las_columnas() -> None:
    externa = una_externa(comprador="C" * 400, titulo="T" * 600)
    llevar, _, embudo, _ = _llevar(externa)
    llevada = llevar.ejecutar(externa.clave)
    assert len(embudo.obtener_prospecto(llevada.prospecto_id).empresa) == 200
    assert len(embudo.obtener_oportunidad(llevada.oportunidad_id).titulo) == 300


def test_si_abrir_la_oportunidad_falla_no_queda_un_prospecto_huerfano() -> None:
    class EmbudoQueFalla(RepoEmbudoEnMemoria):
        def guardar_oportunidad(self, oportunidad):  # type: ignore[no-untyped-def]
            raise ApplyOpsError("falla simulada")

    llevar, repo, embudo, _ = _llevar(repo_embudo=EmbudoQueFalla())
    with pytest.raises(ApplyOpsError, match="falla simulada"):
        llevar.ejecutar("mercadopublico:1000-1-LE26")
    assert embudo.prospectos == {}, "se deshizo el prospecto"
    assert repo.obtener("mercadopublico:1000-1-LE26").oportunidad_embudo_id is None


def test_dos_clics_simultaneos_crean_un_solo_prospecto() -> None:
    llevar, _, embudo, _ = _llevar()
    resultados: list[str] = []

    def clic() -> None:
        try:
            llevar.ejecutar("mercadopublico:1000-1-LE26")
            resultados.append("ok")
        except OportunidadExternaYaEnEmbudoError:
            resultados.append("409")

    hilos = [threading.Thread(target=clic) for _ in range(4)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join(timeout=5)
    assert sorted(resultados) == ["409", "409", "409", "ok"]
    assert len(embudo.prospectos) == 1
