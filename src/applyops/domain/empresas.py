"""Empresas objetivo: las que se siguen directo en el ATS (Greenhouse, Lever o Ashby) de cada una.

Los portales agregadores (Remotive, Himalayas, Get on Board) muestran lo que cada uno recoge; el
tablero público del ATS de una empresa que te interesa muestra TODAS sus vacantes y casi sin
retraso. Cada empresa objetivo es un nombre legible, el proveedor de su ATS y el `slug` con que
ese proveedor la identifica (la parte de la URL de su tablero de empleo, p. ej.
`boards.greenhouse.io/<slug>`).

Es dominio puro: solo el dato. Leerlo de `perfil/empresas_objetivo.yaml` es trabajo del adaptador
(`empresas_objetivo_yaml.py`) y consultar el ATS es de `ats.py`.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-02
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class ProveedorAts(StrEnum):
    """Proveedores de ATS con API pública de tableros de empleo, sin credenciales."""

    GREENHOUSE = "greenhouse"
    LEVER = "lever"
    ASHBY = "ashby"


@dataclass(frozen=True, slots=True)
class EmpresaObjetivo:
    """Una empresa a seguir: nombre legible, su ATS y su identificador en él."""

    nombre: str
    ats: ProveedorAts
    slug: str
