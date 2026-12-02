"""Carga `perfil/perfil.yaml` (los hechos del CV) y lo convierte en `PerfilCv` del dominio.

Implementa `FuentePerfilCv`. A diferencia de `perfil_yaml` (criterios de búsqueda), acá NO hay
archivo de ejemplo de respaldo: son datos personales, y un CV armado con los hechos de otra
persona sería peor que un error. Si el archivo no existe lanza `PerfilCvNoConfiguradoError`
solo al GENERAR (la app arranca sin él: CI y Docker no lo tienen) y el mensaje dice que
copie `perfil/perfil.example.yaml`.

Valida con Pydantic y reporta la ruta de cada campo malo («experiencias.0.logros.1.texto.es:
Field required»). Relee el archivo solo si cambió su fecha de modificación: editar el perfil
no exige reiniciar la API, y un CV no relee el disco en cada clic.

Un texto bilingüe se escribe `{es: …, en: …}` o, solo en español, como un string. Las fechas
de las experiencias son `AAAA-MM` o `AAAA-MM-DD`.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-01
"""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path
from typing import Annotated, Any

import yaml
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, ValidationError

from applyops.domain.cv import (
    Experiencia,
    GrupoHabilidades,
    Logro,
    PerfilCv,
    Persona,
    Proyecto,
    TextoBilingue,
)
from applyops.domain.errores import PerfilCvInvalidoError, PerfilCvNoConfiguradoError

_MES = re.compile(r"(\d{4})-(\d{2})")


def _a_fecha(valor: Any) -> Any:
    """«2026-03» (año y mes) → primer día del mes; el resto lo valida Pydantic."""
    if isinstance(valor, str) and (m := _MES.fullmatch(valor.strip())):
        return date(int(m.group(1)), int(m.group(2)), 1)
    return valor


Fecha = Annotated[date, BeforeValidator(_a_fecha)]


class _Esquema(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class _TextoYaml(_Esquema):
    es: str = Field(min_length=1)
    en: str = ""


Texto = _TextoYaml | str


class _PersonaYaml(_Esquema):
    nombre: str = Field(min_length=1)
    titular: Texto
    ubicacion: Texto
    email: str = ""
    telefono: str = ""
    enlaces: tuple[str, ...] = ()


class _LogroYaml(_Esquema):
    id: str = Field(min_length=1)
    texto: Texto
    tecnologias: tuple[str, ...] = ()
    etiquetas: tuple[str, ...] = ()
    grupo: Texto | None = None


class _ExperienciaYaml(_Esquema):
    id: str = Field(min_length=1)
    empresa: str = Field(min_length=1)
    cargo: Texto
    desde: Fecha
    hasta: Fecha | None = None
    contexto: Texto | None = None
    destacado: Texto | None = None
    stack: tuple[str, ...] = ()
    logros: tuple[_LogroYaml, ...] = ()


class _ProyectoYaml(_Esquema):
    id: str = Field(min_length=1)
    nombre: Texto
    descripcion: Texto | None = None
    url: str | None = None
    tecnologias: tuple[str, ...] = ()
    logros: tuple[_LogroYaml, ...] = ()


class _HabilidadesYaml(_Esquema):
    categoria: Texto
    items: tuple[Texto, ...] = Field(min_length=1)


class _PerfilCvYaml(_Esquema):
    persona: _PersonaYaml
    resumen: Texto
    experiencias: tuple[_ExperienciaYaml, ...] = Field(min_length=1)
    proyectos: tuple[_ProyectoYaml, ...] = ()
    habilidades: tuple[_HabilidadesYaml, ...] = ()
    formacion: tuple[Texto, ...] = ()
    idiomas: tuple[Texto, ...] = ()
    certificaciones: tuple[Texto, ...] = ()


def _bilingue(valor: _TextoYaml | str) -> TextoBilingue:
    if isinstance(valor, str):
        return TextoBilingue(valor)
    return TextoBilingue(valor.es, valor.en)


def _opcional(valor: _TextoYaml | str | None) -> TextoBilingue | None:
    return None if valor is None else _bilingue(valor)


def _logro(x: _LogroYaml) -> Logro:
    return Logro(x.id, _bilingue(x.texto), x.tecnologias, x.etiquetas, _opcional(x.grupo))


def _convertir(datos: _PerfilCvYaml) -> PerfilCv:
    p = datos.persona
    return PerfilCv(
        persona=Persona(
            nombre=p.nombre,
            titular=_bilingue(p.titular),
            ubicacion=_bilingue(p.ubicacion),
            email=p.email,
            telefono=p.telefono,
            enlaces=p.enlaces,
        ),
        resumen_base=_bilingue(datos.resumen),
        experiencias=tuple(
            Experiencia(
                id=e.id,
                empresa=e.empresa,
                cargo=_bilingue(e.cargo),
                desde=e.desde,
                hasta=e.hasta,
                logros=tuple(_logro(lg) for lg in e.logros),
                stack=e.stack,
                contexto=_opcional(e.contexto),
                destacado=_opcional(e.destacado),
            )
            for e in datos.experiencias
        ),
        proyectos=tuple(
            Proyecto(
                id=x.id,
                nombre=_bilingue(x.nombre),
                logros=tuple(_logro(lg) for lg in x.logros),
                tecnologias=x.tecnologias,
                descripcion=_opcional(x.descripcion),
                url=x.url,
            )
            for x in datos.proyectos
        ),
        habilidades=tuple(
            GrupoHabilidades(_bilingue(h.categoria), tuple(_bilingue(i) for i in h.items))
            for h in datos.habilidades
        ),
        formacion=tuple(_bilingue(t) for t in datos.formacion),
        idiomas=tuple(_bilingue(t) for t in datos.idiomas),
        certificaciones=tuple(_bilingue(t) for t in datos.certificaciones),
    )


def _describir(error: ValidationError) -> str:
    """Una línea por campo malo, con su ruta: «experiencias.0.cargo: Field required»."""
    return "; ".join(
        f"{'.'.join(str(x) for x in e['loc']) or 'perfil'}: {e['msg']}" for e in error.errors()
    )


class FuentePerfilCvYaml:
    """Lee `perfil.yaml`; relee solo si cambió (fecha de modificación)."""

    def __init__(self, ruta: Path) -> None:
        self._ruta = ruta
        self._cache: tuple[int, PerfilCv] | None = None

    def cargar(self) -> PerfilCv:
        if not self._ruta.is_file():
            raise PerfilCvNoConfiguradoError(str(self._ruta))
        modificado = self._ruta.stat().st_mtime_ns
        if self._cache is not None and self._cache[0] == modificado:
            return self._cache[1]
        try:
            crudo = yaml.safe_load(self._ruta.read_text(encoding="utf-8"))
            perfil = _convertir(_PerfilCvYaml.model_validate(crudo))
        except yaml.YAMLError as error:
            raise PerfilCvInvalidoError(f"{self._ruta}: YAML mal formado: {error}") from error
        except ValidationError as error:
            raise PerfilCvInvalidoError(f"{self._ruta}: {_describir(error)}") from error
        except PerfilCvInvalidoError as error:
            raise PerfilCvInvalidoError(f"{self._ruta}: {error}") from error
        self._cache = (modificado, perfil)
        return perfil
