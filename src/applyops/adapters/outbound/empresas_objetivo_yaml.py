"""Carga `perfil/empresas_objetivo.yaml`: las empresas cuyo tablero de empleo se sigue directo.

Formato (la lista puede ir sola o bajo la clave `empresas`):

    empresas:
      - {nombre: GitLab, ats: greenhouse, slug: gitlab}
      - {nombre: Spotify, ats: lever, slug: spotify}
      - {nombre: Ramp, ats: ashby, slug: ramp}

El esquema se valida con Pydantic al arrancar. Un `slug` solo admite letras, dígitos, punto,
guion y guion bajo: se interpola en la URL del proveedor y no puede traer `/`, `?` ni espacios que
cambien a dónde se hace la petición. Repetir un mismo (ats, slug) es un error (se descargaría dos
veces el mismo tablero con dos nombres).

Si el archivo real no existe se usa el ejemplo versionado (`empresas_objetivo.example.yaml`, en la
misma carpeta) y se avisa en el log, igual que `perfil_yaml.py`: así la app arranca en un clon
limpio sin datos personales.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-02
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from applyops.domain.empresas import EmpresaObjetivo, ProveedorAts
from applyops.domain.errores import EmpresasObjetivoInvalidasError

logger = logging.getLogger(__name__)

# Tope para no martillar a los proveedores por un YAML mal copiado.
MAX_EMPRESAS = 200


class _Esquema(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class _EmpresaYaml(_Esquema):
    nombre: str = Field(min_length=1, max_length=100)
    ats: ProveedorAts
    slug: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9._-]+$")


class _ArchivoYaml(_Esquema):
    empresas: tuple[_EmpresaYaml, ...] = Field(max_length=MAX_EMPRESAS)


def resolver_ruta(ruta: Path) -> Path:
    """La ruta pedida si existe; si no, el ejemplo de la misma carpeta (con aviso)."""
    if ruta.is_file():
        return ruta
    ejemplo = ruta.with_name(f"{ruta.stem}.example{ruta.suffix}")
    if ejemplo.is_file():
        logger.warning(
            "No existe el archivo de empresas objetivo; se usa el ejemplo versionado",
            extra={"pedido": str(ruta), "usado": str(ejemplo)},
        )
        return ejemplo
    raise EmpresasObjetivoInvalidasError(f"No existe {ruta} ni {ejemplo}")


def cargar_empresas(ruta: Path) -> tuple[EmpresaObjetivo, ...]:
    """Lee, valida y convierte las empresas. Lanza `EmpresasObjetivoInvalidasError` si falla."""
    archivo = resolver_ruta(ruta)
    try:
        crudo: Any = yaml.safe_load(archivo.read_text(encoding="utf-8"))
        if isinstance(crudo, list):
            crudo = {"empresas": crudo}
        datos = _ArchivoYaml.model_validate(crudo)
    except yaml.YAMLError as error:
        raise EmpresasObjetivoInvalidasError(f"{archivo}: YAML mal formado: {error}") from error
    except ValidationError as error:
        raise EmpresasObjetivoInvalidasError(f"{archivo}: {error}") from error
    vistas: set[tuple[ProveedorAts, str]] = set()
    for e in datos.empresas:
        clave = (e.ats, e.slug.lower())
        if clave in vistas:
            raise EmpresasObjetivoInvalidasError(
                f"{archivo}: «{e.slug}» está repetida en {e.ats.value}"
            )
        vistas.add(clave)
    return tuple(EmpresaObjetivo(e.nombre, e.ats, e.slug) for e in datos.empresas)
