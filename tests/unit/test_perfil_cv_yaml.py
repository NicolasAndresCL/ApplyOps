"""Carga y validación de perfil/perfil.yaml (los hechos del CV).

Congela: el ejemplo versionado es válido, el error dice la RUTA del campo malo, no hay archivo
de respaldo (un CV con datos ajenos sería peor que un error) y el archivo se relee solo si
cambió.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-01
"""

from __future__ import annotations

import os
from datetime import date
from pathlib import Path

import pytest

from applyops.adapters.outbound.perfil_cv_yaml import FuentePerfilCvYaml
from applyops.domain.cv import Idioma
from applyops.domain.errores import PerfilCvInvalidoError, PerfilCvNoConfiguradoError

EJEMPLO = Path(__file__).parents[2] / "perfil" / "perfil.example.yaml"

MINIMO = """\
persona:
  nombre: Ada
  titular: Ingeniera
  ubicacion: Chile
resumen: Resumen
experiencias:
  - id: e1
    empresa: Acme
    cargo: Dev
    desde: "2024-01"
    logros:
      - { id: l1, texto: Hice algo }
"""


def _fuente(tmp_path: Path, contenido: str) -> FuentePerfilCvYaml:
    ruta = tmp_path / "perfil.yaml"
    ruta.write_text(contenido, encoding="utf-8")
    return FuentePerfilCvYaml(ruta)


def test_el_ejemplo_versionado_es_valido_y_bilingue() -> None:
    perfil = FuentePerfilCvYaml(EJEMPLO).cargar()
    assert perfil.persona.nombre == "Ada Ejemplo"
    assert perfil.persona.titular.texto(Idioma.EN) == "Backend engineer · Python and Docker"
    acme, beta = perfil.experiencias
    assert (acme.desde, acme.hasta) == (date(2024, 1, 1), None)
    assert (beta.desde, beta.hasta) == (date(2021, 3, 1), date(2023, 12, 1))
    assert acme.logros[3].grupo is not None
    assert len(perfil.proyectos) == 4
    assert perfil.habilidades[0].items[-1].texto(Idioma.ES) == "Docker (multi-stage, no-root)"
    assert perfil.habilidades[0].items[-1].texto(Idioma.EN) == "Docker (multi-stage, no-root)"
    assert perfil.certificaciones[0].texto(Idioma.EN).startswith("Docker — Example")


def test_el_ejemplo_no_trae_datos_reales() -> None:
    contenido = EJEMPLO.read_text(encoding="utf-8")
    assert "ada@ejemplo.cl" in contenido
    assert "gmail" not in contenido


def test_un_texto_solo_en_espanol_se_usa_tambien_en_ingles(tmp_path: Path) -> None:
    perfil = _fuente(tmp_path, MINIMO).cargar()
    assert perfil.persona.titular.texto(Idioma.EN) == "Ingeniera"
    assert perfil.experiencias[0].desde == date(2024, 1, 1)
    assert perfil.experiencias[0].hasta is None
    assert perfil.proyectos == ()


def test_las_fechas_aceptan_dia_completo(tmp_path: Path) -> None:
    contenido = MINIMO.replace('desde: "2024-01"', "desde: 2024-01-15\n    hasta: 2025-02-01")
    e = _fuente(tmp_path, contenido).cargar().experiencias[0]
    assert (e.desde, e.hasta) == (date(2024, 1, 15), date(2025, 2, 1))


def test_sin_archivo_dice_que_copie_el_ejemplo(tmp_path: Path) -> None:
    fuente = FuentePerfilCvYaml(tmp_path / "perfil.yaml")
    with pytest.raises(PerfilCvNoConfiguradoError, match=r"perfil\.example\.yaml"):
        fuente.cargar()


@pytest.mark.parametrize(
    ("contenido", "mensaje"),
    [
        ("persona: [", "YAML mal formado"),
        ("- una lista", "perfil:"),
        (MINIMO.replace("  nombre: Ada\n", ""), "persona.nombre: Field required"),
        (MINIMO.replace("  nombre: Ada", "  nombre: ''"), "persona.nombre"),
        (
            MINIMO.replace("      - { id: l1, texto: Hice algo }", "      - { id: l1 }"),
            "logros.0.texto",
        ),
        (MINIMO.replace('"2024-01"', '"enero"'), "experiencias.0.desde"),
        (MINIMO + "campo_nuevo: 1\n", "campo_nuevo"),
        (MINIMO.replace("experiencias:", "experiencias: []\nx:"), "experiencias"),
        (MINIMO.replace("id: l1", "id: e1"), "repetido"),
    ],
)
def test_perfil_invalido_dice_la_ruta_del_campo(
    tmp_path: Path, contenido: str, mensaje: str
) -> None:
    with pytest.raises(PerfilCvInvalidoError, match=mensaje) as error:
        _fuente(tmp_path, contenido).cargar()
    assert "perfil.yaml" in str(error.value)


def test_relee_solo_si_el_archivo_cambio(tmp_path: Path) -> None:
    ruta = tmp_path / "perfil.yaml"
    ruta.write_text(MINIMO, encoding="utf-8")
    fuente = FuentePerfilCvYaml(ruta)
    primero = fuente.cargar()
    assert fuente.cargar() is primero  # sin cambios: el mismo objeto, no relee el disco
    ruta.write_text(MINIMO.replace("nombre: Ada", "nombre: Grace"), encoding="utf-8")
    ahora = ruta.stat().st_mtime_ns
    os.utime(ruta, ns=(ahora + 5_000_000_000, ahora + 5_000_000_000))
    assert fuente.cargar().persona.nombre == "Grace"


def test_un_perfil_roto_no_deja_una_cache_envenenada(tmp_path: Path) -> None:
    ruta = tmp_path / "perfil.yaml"
    ruta.write_text(MINIMO, encoding="utf-8")
    fuente = FuentePerfilCvYaml(ruta)
    fuente.cargar()
    ruta.write_text("persona: [", encoding="utf-8")
    ahora = ruta.stat().st_mtime_ns
    os.utime(ruta, ns=(ahora + 5_000_000_000, ahora + 5_000_000_000))
    with pytest.raises(PerfilCvInvalidoError):
        fuente.cargar()
