"""Endpoints del CV y la carta adaptados a una postulación (hito 3, 0.9.0).

Generan, listan y entregan las versiones; ninguno envía ni postula nada: el PDF se descarga
y el clic es humano (ADR 0001). Cero lógica de negocio: qué hechos mostrar, qué redacta
Claude y qué valida lo decide el caso de uso. `POST /postulaciones/{id}/documentos` es `def`
y no `async` a propósito: llama a Claude (hasta ~60 s) y a fpdf2, y corre en el threadpool
sin bloquear el event loop. `/documentos/redactor` se declara antes de `/documentos/{id}` para
que no la capture. Los PDF salen como adjunto con el nombre `CV_<Empresa>_<fecha>.pdf`.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-01
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Body, Depends, Response

from applyops.adapters.inbound.api.contenedor import Contenedor, obtener_contenedor
from applyops.adapters.inbound.api.esquemas import (
    DocumentoSalida,
    EstadoRedactorSalida,
    GenerarDocumentosEntrada,
    RespuestaError,
)
from applyops.domain.cv import Idioma

router = APIRouter(tags=["documentos"])

ContenedorDep = Annotated[Contenedor, Depends(obtener_contenedor)]

PDF = "application/pdf"


@router.post(
    "/postulaciones/{id}/documentos",
    status_code=201,
    responses={
        404: {"model": RespuestaError},
        409: {"model": RespuestaError},
        422: {"model": RespuestaError},
    },
)
def generar_documentos(
    id: str,
    contenedor: ContenedorDep,
    entrada: Annotated[GenerarDocumentosEntrada | None, Body()] = None,
) -> DocumentoSalida:
    """Genera una versión nueva del CV y la carta. 409 si falta `perfil/perfil.yaml`.

    Si Claude falla o el validador rechaza su texto, la versión sale con plantilla y
    `motivo_respaldo` dice por qué (no es un error).
    """
    entrada = entrada or GenerarDocumentosEntrada()
    idioma = Idioma(entrada.idioma) if entrada.idioma else None
    return DocumentoSalida.desde(
        contenedor.documentos.generar(id, idioma=idioma, usar_claude=entrada.usar_claude)
    )


@router.get("/postulaciones/{id}/documentos", responses={404: {"model": RespuestaError}})
def listar_documentos(id: str, contenedor: ContenedorDep) -> list[DocumentoSalida]:
    """Las versiones generadas de esa postulación, la más nueva primero."""
    return [DocumentoSalida.desde(d) for d in contenedor.documentos.listar(id)]


@router.get("/documentos/redactor")
def estado_redactor(contenedor: ContenedorDep) -> EstadoRedactorSalida:
    """Si el perfil del CV existe y si redactaría Claude (con qué modelo) o la plantilla."""
    return EstadoRedactorSalida.desde(contenedor.documentos.estado_redactor())


@router.get("/documentos/{id}", responses={404: {"model": RespuestaError}})
def obtener_documento(id: str, contenedor: ContenedorDep) -> DocumentoSalida:
    return DocumentoSalida.desde(contenedor.documentos.obtener(id))


@router.get(
    "/documentos/{id}/cv.pdf",
    response_class=Response,
    responses={200: {"content": {PDF: {}}}, 404: {"model": RespuestaError}},
)
def descargar_cv(id: str, contenedor: ContenedorDep) -> Response:
    """El PDF del CV tal como se generó."""
    documento = contenedor.documentos.obtener(id)
    return _pdf(documento.cv_pdf, contenedor.documentos.nombre_pdf(documento, "CV"))


@router.get(
    "/documentos/{id}/carta.pdf",
    response_class=Response,
    responses={200: {"content": {PDF: {}}}, 404: {"model": RespuestaError}},
)
def descargar_carta(id: str, contenedor: ContenedorDep) -> Response:
    """El PDF de la carta tal como se generó."""
    documento = contenedor.documentos.obtener(id)
    return _pdf(documento.carta_pdf, contenedor.documentos.nombre_pdf(documento, "Carta"))


def _pdf(contenido: bytes, nombre: str) -> Response:
    return Response(
        content=contenido,
        media_type=PDF,
        headers={"Content-Disposition": f'attachment; filename="{nombre}"'},
    )
