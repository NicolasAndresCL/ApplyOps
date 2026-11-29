"""Carga `perfil/catalogo_servicios.yaml` y lo convierte en `Catalogo` del dominio.

Mismo patrón que `perfil_yaml.py`: esquema Pydantic estricto que detiene el
arranque si el archivo está mal escrito, y si el archivo real no existe se usa
el ejemplo versionado (`catalogo_servicios.example.yaml`) con un aviso. Así un
clon limpio (CI, Docker) arranca sin los precios reales de nadie.

Refactor: Nicolás Cano Leal / Fecha: 2026-11-29
"""

from __future__ import annotations

import logging
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from applyops.domain.errores import CotizacionInvalidaError
from applyops.domain.servicios.cotizacion import Catalogo, Extra, Hito, Paquete, PlanMantencion

logger = logging.getLogger(__name__)


class _Esquema(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class _PaqueteYaml(_Esquema):
    clave: str = Field(min_length=1, max_length=40)
    nombre: str = Field(min_length=1)
    precio_usd: int = Field(gt=0)
    horas_min: int = Field(gt=0)
    horas_max: int = Field(gt=0)
    semanas: str = ""
    incluye: tuple[str, ...] = ()


class _ExtraYaml(_Esquema):
    clave: str = Field(min_length=1, max_length=40)
    nombre: str = Field(min_length=1)
    precio_usd: int = Field(gt=0)
    horas: int = Field(ge=0)


class _PlanYaml(_Esquema):
    clave: str = Field(min_length=1, max_length=40)
    nombre: str = Field(min_length=1)
    precio_mensual_usd: int = Field(gt=0)
    horas_mes: float = Field(ge=0)
    incluye: tuple[str, ...] = ()


class _HitoYaml(_Esquema):
    nombre: str = Field(min_length=1)
    porcentaje: int = Field(gt=0, le=100)


class _CatalogoYaml(_Esquema):
    tarifa_hora_usd: int = Field(gt=0)
    tarifa_minima_usd: int = Field(gt=0)
    hitos: tuple[_HitoYaml, ...] = Field(min_length=1)
    paquetes: tuple[_PaqueteYaml, ...] = Field(min_length=1)
    extras: tuple[_ExtraYaml, ...] = ()
    planes: tuple[_PlanYaml, ...] = ()


def ruta_ejemplo(ruta: Path) -> Path:
    """`x.yaml` → `x.example.yaml` en la misma carpeta."""
    return ruta.with_name(f"{ruta.stem}.example{ruta.suffix}")


def cargar_catalogo(ruta: Path) -> Catalogo:
    """Lee, valida y convierte el catálogo. Lanza `CotizacionInvalidaError` con el detalle."""
    archivo = ruta
    if not ruta.is_file():
        archivo = ruta_ejemplo(ruta)
        if not archivo.is_file():
            raise CotizacionInvalidaError(f"No existe {ruta} ni {archivo}")
        logger.warning(
            "No existe el catálogo real; se usa el ejemplo versionado",
            extra={"pedido": str(ruta), "usado": str(archivo)},
        )
    try:
        datos = _CatalogoYaml.model_validate(yaml.safe_load(archivo.read_text(encoding="utf-8")))
    except yaml.YAMLError as error:
        raise CotizacionInvalidaError(f"{archivo}: YAML mal formado: {error}") from error
    except ValidationError as error:
        raise CotizacionInvalidaError(f"{archivo}: {error}") from error
    return Catalogo(
        paquetes=tuple(Paquete(**p.model_dump()) for p in datos.paquetes),
        extras=tuple(Extra(**e.model_dump()) for e in datos.extras),
        planes=tuple(PlanMantencion(**p.model_dump()) for p in datos.planes),
        hitos=tuple(Hito(**h.model_dump()) for h in datos.hitos),
        tarifa_hora_usd=datos.tarifa_hora_usd,
        tarifa_minima_usd=datos.tarifa_minima_usd,
    )
