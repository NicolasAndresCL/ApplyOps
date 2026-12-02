"""API del CV y la carta con el contenedor de fakes: contrato, errores y cabeceras del PDF.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-01
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from applyops.domain.cv import Redaccion
from applyops.domain.errores import PerfilCvInvalidoError, PerfilCvNoConfiguradoError
from applyops.main import crear_app
from tests.fakes import (
    FuentePerfilCvFalsa,
    RedactorFalso,
    RepoEnMemoria,
    contenedor_de_prueba,
    una_puntuada,
)

CLAUDE_OK = Redaccion(
    "Ingeniera backend en Python.", ("Uno.", "Dos con FastAPI.", "Tres."), ("a1",)
)


def _cliente(**kwargs: Any) -> Iterator[TestClient]:
    repo = RepoEnMemoria()
    repo.guardar([una_puntuada(), una_puntuada(id_externo="2", idioma="en", empresa="Beta Inc.")])
    app = crear_app(contenedor_de_prueba(repo, **kwargs))
    with TestClient(app, raise_server_exceptions=False) as c:
        assert c.post("/postulaciones", json={"oferta_clave": "falsa:1"}).status_code == 201
        assert c.post("/postulaciones", json={"oferta_clave": "falsa:2"}).status_code == 201
        yield c


@pytest.fixture
def cliente() -> Iterator[TestClient]:
    yield from _cliente()


def _generar(c: TestClient, pid: str = "po1", **cuerpo: Any) -> dict[str, Any]:
    r = c.post(f"/postulaciones/{pid}/documentos", json=cuerpo)
    assert r.status_code == 201, r.text
    datos: dict[str, Any] = r.json()
    return datos


def test_generar_sin_cuerpo_devuelve_201_con_el_contenido_y_sin_bytes(cliente: TestClient) -> None:
    r = cliente.post("/postulaciones/po1/documentos")
    assert r.status_code == 201
    d = r.json()
    assert d["id"] == "doc1"
    assert d["postulacion_id"] == "po1"
    assert d["idioma"] == "es"
    assert d["origen"] == "plantilla"
    assert d["modelo"] is None
    assert d["motivo_respaldo"] == "Claude no está configurado (sin ANTHROPIC_API_KEY)"
    assert d["hechos_citados"]
    assert d["creado_en"].startswith("2026-11-25")
    c = d["contenido"]
    assert c["nombre"] == "Ada Ejemplo"
    assert c["carta"]["saludo"] == "Estimado equipo de ACME:"
    assert c["experiencias"][0]["periodo"] == "ene. 2024 – presente"
    assert c["experiencias"][0]["logros"][0] == {
        "id": "a1",
        "texto": "Reduje un reporte de 30 min a menos de 5 min con una API en FastAPI.",
        "grupo": None,
    }
    assert c["habilidades"][0]["categoria"] == "Uso en producción"
    assert "cv_pdf" not in d
    assert "carta_pdf" not in d


def test_generar_con_idioma_explicito_y_sin_claude(cliente: TestClient) -> None:
    d = _generar(cliente, idioma="en", usar_claude=False)
    assert d["idioma"] == "en"
    assert d["contenido"]["carta"]["saludo"] == "Dear ACME team,"
    assert d["contenido"]["titular"] == "Backend engineer · Python and Docker"


def test_idioma_automatico_toma_el_de_la_oferta(cliente: TestClient) -> None:
    assert _generar(cliente, "po2")["idioma"] == "en"
    assert _generar(cliente, "po2", idioma=None)["idioma"] == "en"


def test_con_claude_ok_el_documento_dice_origen_claude_y_modelo() -> None:
    redactor = RedactorFalso(CLAUDE_OK, modelo="claude-opus-5-5")
    c = next(_cliente(redactor=redactor))
    d = _generar(c)
    assert (d["origen"], d["modelo"], d["motivo_respaldo"]) == ("claude", "claude-opus-5-5", None)
    assert d["contenido"]["resumen"] == "Ingeniera backend en Python."


def test_si_claude_falla_la_respuesta_sigue_siendo_201_con_el_motivo() -> None:
    c = next(_cliente(redactor=RedactorFalso(motivo_error="HTTP 529")))
    d = _generar(c)
    assert d["origen"] == "plantilla"
    assert d["motivo_respaldo"] == "Claude no respondió: HTTP 529"


def test_errores_de_generar(cliente: TestClient) -> None:
    r = cliente.post("/postulaciones/nada/documentos")
    assert (r.status_code, r.json()["error"]["codigo"]) == (404, "postulacion_no_encontrada")
    r = cliente.post("/postulaciones/po1/documentos", json={"idioma": "fr"})
    assert (r.status_code, r.json()["error"]["codigo"]) == (422, "entrada_invalida")
    r = cliente.post("/postulaciones/po1/documentos", json={"usar_claude": "quizá"})
    assert r.status_code == 422


def test_perfil_cv_no_configurado_es_409_con_el_paso_a_seguir() -> None:
    fuente = FuentePerfilCvFalsa(error=PerfilCvNoConfiguradoError("perfil/perfil.yaml"))
    c = next(_cliente(fuente_perfil_cv=fuente))
    r = c.post("/postulaciones/po1/documentos")
    assert r.status_code == 409
    error = r.json()["error"]
    assert error["codigo"] == "perfil_cv_no_configurado"
    assert "perfil/perfil.example.yaml" in error["mensaje"]
    assert "perfil/perfil.yaml" in error["mensaje"]
    assert c.get("/postulaciones/po1/documentos").json() == []


def test_perfil_cv_invalido_es_422_con_la_ruta_del_campo() -> None:
    fuente = FuentePerfilCvFalsa(error=PerfilCvInvalidoError("perfil.yaml: persona.nombre: falta"))
    c = next(_cliente(fuente_perfil_cv=fuente))
    r = c.post("/postulaciones/po1/documentos")
    assert r.status_code == 422
    assert r.json()["error"] == {
        "codigo": "perfil_cv_invalido",
        "mensaje": "perfil.yaml: persona.nombre: falta",
    }


def test_listar_las_versiones_mas_nuevas_primero(cliente: TestClient) -> None:
    primero, segundo = _generar(cliente), _generar(cliente)
    _generar(cliente, "po2")
    lista = cliente.get("/postulaciones/po1/documentos").json()
    assert [d["id"] for d in lista] == [segundo["id"], primero["id"]]
    assert cliente.get("/postulaciones/po2/documentos").json()[0]["postulacion_id"] == "po2"
    r = cliente.get("/postulaciones/nada/documentos")
    assert (r.status_code, r.json()["error"]["codigo"]) == (404, "postulacion_no_encontrada")


def test_obtener_un_documento(cliente: TestClient) -> None:
    creado = _generar(cliente)
    assert cliente.get(f"/documentos/{creado['id']}").json() == creado
    r = cliente.get("/documentos/nada")
    assert (r.status_code, r.json()["error"]["codigo"]) == (404, "documento_no_encontrado")


def test_los_pdf_salen_como_adjunto_con_el_nombre_de_la_empresa_y_la_fecha(
    cliente: TestClient,
) -> None:
    d = _generar(cliente)
    cv = cliente.get(f"/documentos/{d['id']}/cv.pdf")
    assert cv.status_code == 200
    assert cv.headers["content-type"] == "application/pdf"
    assert cv.headers["content-disposition"] == 'attachment; filename="CV_ACME_2026-11-25.pdf"'
    assert cv.content.startswith(b"%PDF-falso CV Ada Ejemplo")
    carta = cliente.get(f"/documentos/{d['id']}/carta.pdf")
    assert carta.headers["content-type"] == "application/pdf"
    assert carta.headers["content-disposition"] == (
        'attachment; filename="Carta_ACME_2026-11-25.pdf"'
    )
    assert carta.content.startswith(b"%PDF-falso CARTA ACME")


def test_el_nombre_del_pdf_se_sanea(cliente: TestClient) -> None:
    d = _generar(cliente, "po2")  # «Beta Inc.»
    cv = cliente.get(f"/documentos/{d['id']}/cv.pdf")
    assert 'filename="CV_Beta_Inc_2026-11-25.pdf"' in cv.headers["content-disposition"]


def test_pdf_de_un_documento_inexistente_es_404(cliente: TestClient) -> None:
    for ruta in ("cv.pdf", "carta.pdf"):
        r = cliente.get(f"/documentos/nada/{ruta}")
        assert (r.status_code, r.json()["error"]["codigo"]) == (404, "documento_no_encontrado")


def test_estado_del_redactor_sin_y_con_claude(cliente: TestClient) -> None:
    assert cliente.get("/documentos/redactor").json() == {
        "perfil_configurado": True,
        "redactor": "plantilla",
        "modelo": None,
        "problema": None,
    }
    c = next(_cliente(redactor=RedactorFalso(CLAUDE_OK, modelo="claude-opus-5-5")))
    estado = c.get("/documentos/redactor").json()
    assert (estado["redactor"], estado["modelo"]) == ("claude", "claude-opus-5-5")


def test_estado_del_redactor_con_perfil_faltante() -> None:
    fuente = FuentePerfilCvFalsa(error=PerfilCvNoConfiguradoError("perfil/perfil.yaml"))
    c = next(_cliente(fuente_perfil_cv=fuente))
    estado = c.get("/documentos/redactor")
    assert estado.status_code == 200  # no es un error: la tarjeta de la UI lo muestra
    assert estado.json()["perfil_configurado"] is False
    assert "perfil.example.yaml" in estado.json()["problema"]


def test_borrar_la_postulacion_borra_sus_documentos(cliente: TestClient) -> None:
    d = _generar(cliente)
    assert cliente.delete("/postulaciones/po1").status_code == 204
    assert cliente.get(f"/documentos/{d['id']}").status_code == 404


def test_redactor_no_se_confunde_con_un_id(cliente: TestClient) -> None:
    """Regresión de orden de rutas: `/documentos/redactor` se declara antes de `/{id}`."""
    r = cliente.get("/documentos/redactor")
    assert r.status_code == 200
    assert "perfil_configurado" in r.json()
