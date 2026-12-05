"""Carga `perfil/oportunidades.yaml` y lo convierte en `CriteriosOportunidades` del dominio.

Igual que `perfil_yaml.py`: el esquema se valida con Pydantic al arrancar, así un criterio mal
escrito (peso fuera de 1–3, rango invertido, pesos que no suman 100, clave mal tipeada) detiene el
arranque con un mensaje claro en vez de producir puntajes raros en silencio.

Si el archivo real no existe se usa `oportunidades.example.yaml` (versionado) y se avisa en el
log: la app arranca en un clon limpio (CI, Docker) sin los criterios personales.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-02
"""

from __future__ import annotations

import logging
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from applyops.domain.errores import CriteriosOportunidadesInvalidosError
from applyops.domain.servicios.oportunidades_externas import (
    MULTIPLICADOR_TITULO_MAXIMO,
    CriteriosOportunidades,
    PesosOportunidades,
    RangoMonto,
    construir_palabra,
)

logger = logging.getLogger(__name__)

ARCHIVO_EJEMPLO = "oportunidades.example.yaml"


class _Esquema(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class _PalabraYaml(_Esquema):
    nombre: str = Field(min_length=1)
    peso: int = Field(default=1, ge=1, le=3)
    sinonimos: tuple[str, ...] = ()


class _PesosYaml(_Esquema):
    palabras: int = Field(default=50, ge=0)
    monto: int = Field(default=25, ge=0)
    plazo: int = Field(default=15, ge=0)
    region: int = Field(default=10, ge=0)


class _CriteriosYaml(_Esquema):
    palabras: tuple[_PalabraYaml, ...] = Field(min_length=1)
    saturacion_palabras: int = Field(default=10, ge=1)
    multiplicador_titulo: int = Field(default=2, ge=1, le=MULTIPLICADOR_TITULO_MAXIMO)
    palabras_excluidas: tuple[str, ...] = ()
    montos: dict[str, tuple[int, int]] = Field(default_factory=dict)
    tipos_permitidos: tuple[str, ...] = ("L1", "LE", "freelance")
    dias_minimos_preparacion: int = Field(default=5, ge=0)
    regiones: tuple[str, ...] = ()
    pesos: _PesosYaml = _PesosYaml()


def resolver_ruta(ruta: Path) -> Path:
    """La ruta pedida si existe; si no, el ejemplo de la misma carpeta (con aviso)."""
    if ruta.is_file():
        return ruta
    ejemplo = ruta.with_name(ARCHIVO_EJEMPLO)
    if ejemplo.is_file():
        logger.warning(
            "No existen los criterios de oportunidades reales; se usa el ejemplo versionado",
            extra={"pedido": str(ruta), "usado": str(ejemplo)},
        )
        return ejemplo
    raise CriteriosOportunidadesInvalidosError(f"No existe {ruta} ni {ejemplo}")


def cargar_criterios(ruta: Path) -> CriteriosOportunidades:
    """Lee, valida y convierte los criterios. Lanza `CriteriosOportunidadesInvalidosError`."""
    archivo = resolver_ruta(ruta)
    try:
        crudo = yaml.safe_load(archivo.read_text(encoding="utf-8"))
        datos = _CriteriosYaml.model_validate(crudo)
    except yaml.YAMLError as error:
        raise CriteriosOportunidadesInvalidosError(
            f"{archivo}: YAML mal formado: {error}"
        ) from error
    except ValidationError as error:
        raise CriteriosOportunidadesInvalidosError(f"{archivo}: {error}") from error
    return CriteriosOportunidades(
        palabras=tuple(construir_palabra(p.nombre, p.peso, p.sinonimos) for p in datos.palabras),
        saturacion_palabras=datos.saturacion_palabras,
        multiplicador_titulo=datos.multiplicador_titulo,
        palabras_excluidas=datos.palabras_excluidas,
        montos={
            moneda.upper(): RangoMonto(minimo, maximo)
            for moneda, (minimo, maximo) in datos.montos.items()
        },
        tipos_permitidos=datos.tipos_permitidos,
        dias_minimos_preparacion=datos.dias_minimos_preparacion,
        regiones=datos.regiones,
        pesos=PesosOportunidades(**datos.pesos.model_dump()),
    )
