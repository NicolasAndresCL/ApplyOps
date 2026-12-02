"""Carga y validación de perfil/empresas_objetivo.yaml, y el armado de las fuentes en `main`.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-02
"""

from __future__ import annotations

import logging
import shutil
from pathlib import Path

import pytest

from applyops.adapters.outbound.empresas_objetivo_yaml import MAX_EMPRESAS, cargar_empresas
from applyops.domain.empresas import EmpresaObjetivo, ProveedorAts
from applyops.domain.errores import EmpresasObjetivoInvalidasError
from applyops.infra.settings import Settings
from applyops.main import construir_contenedor

RAIZ = Path(__file__).parents[2]
EJEMPLO = RAIZ / "perfil" / "empresas_objetivo.example.yaml"


def test_el_ejemplo_versionado_es_valido() -> None:
    assert cargar_empresas(EJEMPLO) == (
        EmpresaObjetivo("GitLab", ProveedorAts.GREENHOUSE, "gitlab"),
        EmpresaObjetivo("Spotify", ProveedorAts.LEVER, "spotify"),
        EmpresaObjetivo("Ramp", ProveedorAts.ASHBY, "ramp"),
    )


def test_sin_archivo_real_usa_el_ejemplo_y_avisa(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    shutil.copy(EJEMPLO, tmp_path / "empresas_objetivo.example.yaml")
    with caplog.at_level(logging.WARNING):
        empresas = cargar_empresas(tmp_path / "empresas_objetivo.yaml")
    assert len(empresas) == 3
    assert "se usa el ejemplo" in caplog.text


def test_sin_ningun_archivo_falla(tmp_path: Path) -> None:
    with pytest.raises(EmpresasObjetivoInvalidasError, match="No existe"):
        cargar_empresas(tmp_path / "empresas_objetivo.yaml")


def test_acepta_la_lista_sin_la_clave_empresas(tmp_path: Path) -> None:
    ruta = tmp_path / "empresas_objetivo.yaml"
    ruta.write_text("- {nombre: Acme, ats: lever, slug: acme}\n", encoding="utf-8")
    assert cargar_empresas(ruta) == (EmpresaObjetivo("Acme", ProveedorAts.LEVER, "acme"),)


def test_archivo_vacio_de_empresas_es_valido(tmp_path: Path) -> None:
    ruta = tmp_path / "empresas_objetivo.yaml"
    ruta.write_text("empresas: []\n", encoding="utf-8")
    assert cargar_empresas(ruta) == ()


@pytest.mark.parametrize(
    ("contenido", "mensaje"),
    [
        ("empresas: [{nombre: A, ats: workday, slug: a}]\n", "ats"),
        ("empresas: [{nombre: A, ats: lever}]\n", "slug"),
        ("empresas: [{nombre: A, ats: lever, slug: 'a/b'}]\n", "slug"),
        ("empresas: [{nombre: A, ats: lever, slug: 'a b'}]\n", "slug"),
        ("empresas: [{nombre: A, ats: lever, slug: 'a?x=1'}]\n", "slug"),
        ("empresas: [{nombre: '', ats: lever, slug: a}]\n", "nombre"),
        ("empresas: [{nombre: A, ats: lever, slug: a, extra: 1}]\n", "extra"),
        ("compañias: []\n", "empresas"),
        ("empresas: [{nombre: A, ats: lever, slug: a\n", "YAML mal formado"),
        (
            "empresas: [{nombre: A, ats: lever, slug: acme},"
            " {nombre: B, ats: lever, slug: ACME}]\n",
            "repetida",
        ),
    ],
)
def test_archivo_invalido_da_mensaje_claro(tmp_path: Path, contenido: str, mensaje: str) -> None:
    ruta = tmp_path / "empresas_objetivo.yaml"
    ruta.write_text(contenido, encoding="utf-8")
    with pytest.raises(EmpresasObjetivoInvalidasError, match=mensaje):
        cargar_empresas(ruta)


def test_el_mismo_slug_en_proveedores_distintos_es_valido(tmp_path: Path) -> None:
    ruta = tmp_path / "empresas_objetivo.yaml"
    ruta.write_text(
        "empresas: [{nombre: A, ats: lever, slug: acme}, {nombre: B, ats: ashby, slug: acme}]\n",
        encoding="utf-8",
    )
    assert len(cargar_empresas(ruta)) == 2


def test_tope_de_empresas(tmp_path: Path) -> None:
    ruta = tmp_path / "empresas_objetivo.yaml"
    filas = "\n".join(
        f"  - {{nombre: E{i}, ats: lever, slug: e{i}}}" for i in range(MAX_EMPRESAS + 1)
    )
    ruta.write_text(f"empresas:\n{filas}\n", encoding="utf-8")
    with pytest.raises(EmpresasObjetivoInvalidasError, match="empresas"):
        cargar_empresas(ruta)


# ---------------------------------------------------------------------------------------------
# Composition root: qué fuentes se registran según la configuración
# ---------------------------------------------------------------------------------------------


def _settings(tmp_path: Path, **cambios: object) -> Settings:
    valores: dict[str, object] = {
        "database_url": f"sqlite+pysqlite:///{(tmp_path / 'app.db').as_posix()}",
        "perfil_busqueda_path": RAIZ / "perfil" / "busqueda.example.yaml",
        "catalogo_servicios_path": RAIZ / "perfil" / "catalogo_servicios.example.yaml",
        "perfil_cv_path": tmp_path / "no-existe" / "perfil.yaml",
        "empresas_objetivo_path": EJEMPLO,
    } | cambios
    return Settings(_env_file=None, **valores)  # type: ignore[call-arg,arg-type]


def _estado(tmp_path: Path, **cambios: object) -> dict[str, bool]:
    contenedor, liberar = construir_contenedor(_settings(tmp_path, **cambios))
    try:
        return {e.nombre: e.habilitada for e in contenedor.recolectar.estado_fuentes()}
    finally:
        liberar()


def test_por_defecto_corren_todas_las_fuentes_de_ofertas(tmp_path: Path) -> None:
    assert _estado(tmp_path) == {
        "getonboard": True,
        "remotive": True,
        "himalayas": True,
        "greenhouse": True,
        "lever": True,
        "ashby": True,
    }


def test_remotive_y_himalayas_se_apagan_por_configuracion(tmp_path: Path) -> None:
    estado = _estado(tmp_path, remotive_habilitada=False, himalayas_habilitada=False)
    assert estado["remotive"] is False
    assert estado["himalayas"] is False
    assert estado["getonboard"] is True


def test_un_ats_sin_empresas_queda_deshabilitado(tmp_path: Path) -> None:
    ruta = tmp_path / "empresas_objetivo.yaml"
    ruta.write_text("empresas: [{nombre: Acme, ats: lever, slug: acme}]\n", encoding="utf-8")
    estado = _estado(tmp_path, empresas_objetivo_path=ruta)
    assert (estado["lever"], estado["greenhouse"], estado["ashby"]) == (True, False, False)


def test_el_intervalo_de_remotive_tiene_minimo_de_6_horas(tmp_path: Path) -> None:
    assert _settings(tmp_path).remotive_intervalo_horas == 6
    with pytest.raises(ValueError, match="remotive_intervalo_horas"):
        _settings(tmp_path, remotive_intervalo_horas=5)
    with pytest.raises(ValueError, match="himalayas_max_paginas"):
        _settings(tmp_path, himalayas_max_paginas=0)
