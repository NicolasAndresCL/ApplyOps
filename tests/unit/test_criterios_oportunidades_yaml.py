"""Carga de `perfil/oportunidades.yaml`: validación, valores por defecto y caída al ejemplo.

El ejemplo versionado (`perfil/oportunidades.example.yaml`) debe cargar siempre: es lo que usan el
CI, Docker y un clon limpio. Y debe puntuar de forma útil: una licitación de software a medida
sube y una de aseo se descarta.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-02
"""

from __future__ import annotations

import logging
import shutil
from datetime import timedelta
from pathlib import Path

import pytest

from applyops.adapters.outbound.criterios_oportunidades_yaml import cargar_criterios
from applyops.domain.errores import CriteriosOportunidadesInvalidosError
from applyops.domain.servicios.oportunidades_externas import puntuar_oportunidad
from tests.fakes import AHORA, una_externa

RAIZ = Path(__file__).resolve().parents[2]
EJEMPLO = RAIZ / "perfil" / "oportunidades.example.yaml"

MINIMO = """
palabras:
  - { nombre: software, peso: 2 }
"""


def _escribir(ruta: Path, contenido: str) -> Path:
    ruta.write_text(contenido, encoding="utf-8")
    return ruta


def test_el_ejemplo_versionado_carga_y_es_coherente() -> None:
    criterios = cargar_criterios(EJEMPLO)
    assert len(criterios.palabras) >= 10
    assert set(criterios.montos) == {"CLP", "USD"}
    assert criterios.montos["CLP"].minimo == 1_000_000
    assert criterios.montos["CLP"].maximo == 25_000_000
    assert set(criterios.tipos_permitidos) == {"L1", "LE", "freelance"}
    assert criterios.dias_minimos_preparacion == 5
    assert criterios.regiones == ()
    assert (criterios.pesos.palabras, criterios.pesos.monto) == (50, 25)
    assert "obra" in criterios.palabras_excluidas


def test_el_ejemplo_puntua_bien_software_y_descarta_aseo() -> None:
    criterios = cargar_criterios(EJEMPLO)
    software = una_externa(
        titulo="Desarrollo de sistema web y aplicación móvil",
        descripcion="Plataforma con API, integración y dashboard. Mantención de sistemas incluida.",
    )
    aseo = una_externa(titulo="Servicio de aseo de dependencias", descripcion="Limpieza")
    assert puntuar_oportunidad(software, criterios, AHORA).total >= 90
    descartada = puntuar_oportunidad(aseo, criterios, AHORA)
    assert descartada.total == 0
    assert descartada.descarte is not None
    # Un cierre en el pasado también descarta con el ejemplo.
    vencida = una_externa(cierra_en=AHORA - timedelta(days=1))
    assert puntuar_oportunidad(vencida, criterios, AHORA).descarte == "El plazo de cierre ya pasó"


def test_valores_por_defecto(tmp_path: Path) -> None:
    criterios = cargar_criterios(_escribir(tmp_path / "o.yaml", MINIMO))
    assert criterios.saturacion_palabras == 10
    assert criterios.multiplicador_titulo == 2
    assert criterios.palabras_excluidas == ()
    assert criterios.montos == {}
    assert criterios.tipos_permitidos == ("L1", "LE", "freelance")
    assert criterios.dias_minimos_preparacion == 5
    assert criterios.pesos.region == 10


def test_las_monedas_se_normalizan_a_mayusculas(tmp_path: Path) -> None:
    ruta = _escribir(tmp_path / "o.yaml", MINIMO + "montos:\n  clp: [10, 20]\n")
    assert set(cargar_criterios(ruta).montos) == {"CLP"}


@pytest.mark.parametrize(
    ("extra", "fragmento"),
    [
        ("pesos: { palabras: 40, monto: 25, plazo: 15, region: 10 }", "suman 90"),
        ("montos:\n  CLP: [100, 10]", "Rango de montos inválido"),
        ("saturacion_palabras: 0", "saturacion_palabras"),
        ("multiplicador_titulo: 0", "multiplicador_titulo"),
        ("multiplicador_titulo: 1000000", "multiplicador_titulo"),
        ("dias_minimos_preparacion: -1", "dias_minimos_preparacion"),
        ("clave_mal_tipeada: 1", "clave_mal_tipeada"),
        ("pesos: { palabras: -10, monto: 60, plazo: 30, region: 20 }", "palabras"),
    ],
)
def test_criterios_invalidos_dicen_cual_es_el_problema(
    tmp_path: Path, extra: str, fragmento: str
) -> None:
    ruta = _escribir(tmp_path / "o.yaml", MINIMO + extra + "\n")
    with pytest.raises(CriteriosOportunidadesInvalidosError, match=fragmento):
        cargar_criterios(ruta)


def test_peso_de_palabra_fuera_de_rango(tmp_path: Path) -> None:
    ruta = _escribir(tmp_path / "o.yaml", "palabras:\n  - { nombre: x, peso: 9 }\n")
    with pytest.raises(CriteriosOportunidadesInvalidosError, match="peso"):
        cargar_criterios(ruta)


def test_sin_palabras_es_invalido(tmp_path: Path) -> None:
    with pytest.raises(CriteriosOportunidadesInvalidosError):
        cargar_criterios(_escribir(tmp_path / "o.yaml", "palabras: []\n"))


def test_yaml_mal_formado(tmp_path: Path) -> None:
    with pytest.raises(CriteriosOportunidadesInvalidosError, match="YAML mal formado"):
        cargar_criterios(_escribir(tmp_path / "o.yaml", "palabras: [unclosed\n"))


def test_si_falta_el_real_usa_el_ejemplo_y_lo_avisa(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    shutil.copy(EJEMPLO, tmp_path / "oportunidades.example.yaml")
    with caplog.at_level(logging.WARNING):
        criterios = cargar_criterios(tmp_path / "oportunidades.yaml")
    assert len(criterios.palabras) >= 10
    assert "se usa el ejemplo versionado" in caplog.text


def test_si_no_hay_ni_real_ni_ejemplo_falla_con_claridad(tmp_path: Path) -> None:
    with pytest.raises(CriteriosOportunidadesInvalidosError, match="No existe"):
        cargar_criterios(tmp_path / "oportunidades.yaml")
