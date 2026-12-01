"""Endpoints del seguimiento de postulaciones.

Registran lo que la persona hizo con una oferta (guardó, postuló, tuvo entrevista,
recibió respuesta); ninguno postula por ella (ADR 0001). Cero lógica de negocio:
los estados permitidos los decide el dominio y salen en `siguientes`. La ruta fija
`/postulaciones/resumen-semanal` se declara antes de `/{id}` para que no la capture.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-01
"""

from __future__ import annotations

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Response

from applyops.adapters.inbound.api.contenedor import Contenedor, obtener_contenedor
from applyops.adapters.inbound.api.esquemas import (
    CambioEstadoEntrada,
    NotaEntrada,
    PostulacionEntrada,
    PostulacionSalida,
    RespuestaError,
    ResumenSemanalSalida,
)
from applyops.domain.errores import PostulacionNoEncontradaError
from applyops.domain.postulaciones import EstadoPostulacion

router = APIRouter(tags=["postulaciones"])

ContenedorDep = Annotated[Contenedor, Depends(obtener_contenedor)]


@router.post(
    "/postulaciones",
    status_code=201,
    responses={
        404: {"model": RespuestaError},
        409: {"model": RespuestaError},
        422: {"model": RespuestaError},
    },
)
def crear_postulacion(entrada: PostulacionEntrada, contenedor: ContenedorDep) -> PostulacionSalida:
    """Empieza a seguir una oferta (nace «guardada»). 409 si ya se sigue."""
    return PostulacionSalida.desde(
        contenedor.postulaciones.crear(entrada.oferta_clave, entrada.nota)
    )


@router.get("/postulaciones")
def listar_postulaciones(
    contenedor: ContenedorDep, estado: EstadoPostulacion | None = None, seguimiento: bool = False
) -> list[PostulacionSalida]:
    """Las de actividad más reciente primero; `seguimiento=true` deja las que ya toca retomar."""
    return [
        PostulacionSalida.desde(x)
        for x in contenedor.postulaciones.listar(estado, solo_seguimiento=seguimiento)
    ]


@router.get("/postulaciones/resumen-semanal")
def resumen_semanal(contenedor: ContenedorDep, semana: date | None = None) -> ResumenSemanalSalida:
    """Semana (lunes a lunes, hora de Chile) que contiene `semana`; por defecto, la de hoy."""
    return ResumenSemanalSalida.desde(contenedor.postulaciones.resumen_semanal(semana))


@router.get("/postulaciones/{id}", responses={404: {"model": RespuestaError}})
def obtener_postulacion(id: str, contenedor: ContenedorDep) -> PostulacionSalida:
    return PostulacionSalida.desde(contenedor.postulaciones.obtener(id))


@router.delete("/postulaciones/{id}", status_code=204, responses={404: {"model": RespuestaError}})
def borrar_postulacion(id: str, contenedor: ContenedorDep) -> Response:
    contenedor.postulaciones.borrar(id)
    return Response(status_code=204)


@router.post(
    "/postulaciones/{id}/estado",
    responses={404: {"model": RespuestaError}, 409: {"model": RespuestaError}},
)
def mover_postulacion(
    id: str, entrada: CambioEstadoEntrada, contenedor: ContenedorDep
) -> PostulacionSalida:
    """Registra el paso a otro estado. 409 si no está permitido desde el actual."""
    return PostulacionSalida.desde(
        contenedor.postulaciones.mover(
            id, entrada.destino, nota=entrada.nota, motivo=entrada.motivo
        )
    )


@router.post(
    "/postulaciones/{id}/notas",
    responses={404: {"model": RespuestaError}, 422: {"model": RespuestaError}},
)
def anotar_postulacion(
    id: str, entrada: NotaEntrada, contenedor: ContenedorDep
) -> PostulacionSalida:
    """Suma una nota al historial, también en una postulación cerrada."""
    return PostulacionSalida.desde(contenedor.postulaciones.anotar(id, entrada.texto))


@router.get("/ofertas/{clave}/postulacion", responses={404: {"model": RespuestaError}})
def postulacion_de_oferta(clave: str, contenedor: ContenedorDep) -> PostulacionSalida:
    """La postulación de esa oferta; 404 si no se sigue (el detalle decide qué botón mostrar)."""
    encontrada = contenedor.postulaciones.obtener_por_oferta(clave)
    if encontrada is None:
        raise PostulacionNoEncontradaError(clave, por_oferta=True)
    return PostulacionSalida.desde(encontrada)
