"""Contenedor de dependencias que los routers reciben por `Depends`.

El composition root (`main.py`) lo arma con las clases concretas y lo deja en
`app.state`; los tests lo arman con fakes. Los routers nunca instancian nada.
Desde la 0.5.0 lleva también el caso de uso del embudo comercial, y desde la
0.6.0 el cotizador, desde la 0.7.0 el seguimiento de postulaciones, desde la 0.8.0 los
contratos de mantención y desde la 0.9.0 la generación del CV y la carta adaptados.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-01
"""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import Request

from applyops.application.consultar import ConsultarOfertas
from applyops.application.documentos import GenerarDocumentos
from applyops.application.postulaciones import SeguirPostulaciones
from applyops.application.recolectar import RecolectarOfertas
from applyops.application.registrar_manual import RegistrarOfertaManual
from applyops.application.servicios.contratos import GestionarContratos
from applyops.application.servicios.cotizador import Cotizador
from applyops.application.servicios.embudo import GestionarEmbudo
from applyops.domain.puertos import RepoOfertas


@dataclass(frozen=True, slots=True)
class Contenedor:
    recolectar: RecolectarOfertas
    consultar: ConsultarOfertas
    registrar: RegistrarOfertaManual
    repo: RepoOfertas
    embudo: GestionarEmbudo
    cotizador: Cotizador
    postulaciones: SeguirPostulaciones
    contratos: GestionarContratos
    documentos: GenerarDocumentos


def obtener_contenedor(request: Request) -> Contenedor:
    contenedor: Contenedor = request.app.state.contenedor
    return contenedor
