"""Caso de uso: generar el CV y la carta adaptados a una postulación (hito 3, 0.9.0).

Toma la oferta de la postulación (o, si ya no está en la bandeja, el título y la empresa de su
foto), elige con `seleccionar()` qué hechos del perfil mostrar y redacta el resumen y la carta:
con Claude si hay `ANTHROPIC_API_KEY`, y con la plantilla si no hay o si Claude falla. Un texto
de Claude solo se acepta si `validar_redaccion()` no encuentra cifras ni tecnologías ajenas al
perfil; si las encuentra se usa la plantilla y el motivo queda anotado en la versión
(`motivo_respaldo`), porque inventar en un CV no se puede degradar «un poco». Cada generación
se guarda como una versión nueva con los bytes de ambos PDF: así se vuelve a bajar exactamente
lo que se envió. Nada se envía ni postula (ADR 0001).

Al log solo van el origen, el modelo, el idioma y la cantidad de hallazgos: nunca el texto
redactado ni datos personales. Es código SÍNCRONO a propósito (Claude y fpdf2 bloquean):
el router lo corre en el threadpool de FastAPI.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-01
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

from applyops.domain.cv import (
    DocumentoGenerado,
    Idioma,
    OrigenRedaccion,
    PerfilCv,
    Redaccion,
    Seleccion,
    armar_contenido,
    construir_contexto,
    nombre_archivo,
    seleccionar,
)
from applyops.domain.cv_redaccion import (
    redactar_con_plantilla,
    tecnologias_en_texto,
    validar_redaccion,
)
from applyops.domain.errores import (
    OfertaNoEncontradaError,
    PerfilCvInvalidoError,
    PerfilCvNoConfiguradoError,
    RedaccionNoDisponibleError,
)
from applyops.domain.oferta import Oferta
from applyops.domain.puertos import (
    FuentePerfilCv,
    GeneradorPdf,
    RedactorCv,
    RepoDocumentos,
    RepoOfertas,
    RepoPostulaciones,
)

logger = logging.getLogger(__name__)

LARGO_ID = 16
ZONA_DEFECTO = "America/Santiago"
# Cuántos motivos del validador se escriben en el aviso: más es ruido, y el resto va al log.
MAX_MOTIVOS_VISIBLES = 3
MOTIVO_SIN_CLAUDE = "Claude no está configurado (sin ANTHROPIC_API_KEY)"
MOTIVO_DESACTIVADO = "La redacción con Claude estaba desactivada en esta generación"


def _id_aleatorio() -> str:
    return uuid.uuid4().hex[:LARGO_ID]


@dataclass(frozen=True, slots=True)
class EstadoRedactor:
    """Qué se usaría hoy al generar: si hay perfil y quién redacta."""

    perfil_configurado: bool
    redactor: str  # «claude» o «plantilla»
    modelo: str | None
    problema: str | None = None  # por qué el perfil no sirve, si no sirve


@dataclass(frozen=True, slots=True)
class _Redactado:
    redaccion: Redaccion
    origen: OrigenRedaccion
    modelo: str | None
    motivo: str | None
    hallazgos: int


class GenerarDocumentos:
    """Genera, lista y entrega las versiones del CV y la carta de cada postulación."""

    def __init__(
        self,
        repo_postulaciones: RepoPostulaciones,
        repo_ofertas: RepoOfertas,
        fuente_perfil: FuentePerfilCv,
        redactor: RedactorCv | None,
        generador_pdf: GeneradorPdf,
        repo_documentos: RepoDocumentos,
        reloj: Callable[[], datetime],
        generar_id: Callable[[], str] = _id_aleatorio,
        zona: ZoneInfo | None = None,
    ) -> None:
        self._postulaciones = repo_postulaciones
        self._ofertas = repo_ofertas
        self._fuente_perfil = fuente_perfil
        self._redactor = redactor
        self._pdf = generador_pdf
        self._documentos = repo_documentos
        self._reloj = reloj
        self._generar_id = generar_id
        self._zona = zona if zona is not None else ZoneInfo(ZONA_DEFECTO)

    def _oferta_de(self, oferta_clave: str) -> Oferta | None:
        try:
            return self._ofertas.obtener(oferta_clave).oferta
        except OfertaNoEncontradaError:
            return None

    def generar(
        self, postulacion_id: str, idioma: Idioma | None = None, usar_claude: bool = True
    ) -> DocumentoGenerado:
        """Crea una versión nueva. Sin `idioma`: el de la oferta si es inglés, si no español.

        Lanza `PostulacionNoEncontradaError`, `PerfilCvNoConfiguradoError` o
        `PerfilCvInvalidoError`. Un fallo de Claude NO lanza: cae a la plantilla.
        """
        postulacion = self._postulaciones.obtener(postulacion_id)
        perfil = self._fuente_perfil.cargar()
        oferta = self._oferta_de(postulacion.oferta_clave)
        titulo = oferta.titulo if oferta else postulacion.titulo
        empresa = oferta.empresa if oferta else postulacion.empresa
        descripcion = oferta.descripcion if oferta else ""
        if idioma is None:
            idioma = Idioma.EN if oferta is not None and oferta.idioma == "en" else Idioma.ES

        texto_oferta = f"{titulo}\n{descripcion}"
        seleccion = seleccionar(
            perfil, texto_oferta, tecnologias_en_texto(perfil, texto_oferta), idioma
        )
        redactado = self._redactar(perfil, seleccion, titulo, empresa, descripcion, usar_claude)
        ahora = self._reloj()
        contenido = armar_contenido(
            perfil,
            seleccion,
            redactado.redaccion,
            titulo,
            empresa,
            ahora.astimezone(self._zona).date(),
        )
        documento = DocumentoGenerado(
            id=self._generar_id(),
            postulacion_id=postulacion.id,
            creado_en=ahora,
            idioma=idioma,
            origen=redactado.origen,
            modelo=redactado.modelo,
            motivo_respaldo=redactado.motivo,
            contenido=contenido,
            hechos_citados=redactado.redaccion.hechos_citados,
            cv_pdf=self._pdf.cv(contenido),
            carta_pdf=self._pdf.carta(contenido),
        )
        self._documentos.guardar(documento)
        logger.info(
            "Documentos generados",
            extra={
                "postulacion_id": postulacion.id,
                "documento_id": documento.id,
                "origen": documento.origen.value,
                "modelo": documento.modelo,
                "idioma": idioma.value,
                "hallazgos": redactado.hallazgos,
            },
        )
        return documento

    def _redactar(
        self,
        perfil: PerfilCv,
        seleccion: Seleccion,
        titulo: str,
        empresa: str,
        descripcion: str,
        usar_claude: bool,
    ) -> _Redactado:
        """Claude si hay, está pedido y su texto pasa el validador; si no, la plantilla + motivo."""
        idioma = seleccion.idioma
        if self._redactor is None:
            return self._plantilla(perfil, seleccion, titulo, empresa, MOTIVO_SIN_CLAUDE, 0)
        if not usar_claude:
            return self._plantilla(perfil, seleccion, titulo, empresa, MOTIVO_DESACTIVADO, 0)
        contexto = construir_contexto(perfil, seleccion, titulo, empresa, descripcion)
        try:
            redaccion = self._redactor.redactar(contexto)
        except RedaccionNoDisponibleError as error:
            motivo = f"Claude no respondió: {error.motivo}"
            return self._plantilla(perfil, seleccion, titulo, empresa, motivo, 0)
        hallazgos = validar_redaccion(redaccion, perfil, empresa, titulo)
        if hallazgos:
            detalles = "; ".join(h.detalle for h in hallazgos[:MAX_MOTIVOS_VISIBLES])
            motivo = f"El validador rechazó el texto: {detalles}"
            logger.warning(
                "Texto de Claude rechazado por el validador",
                extra={"hallazgos": len(hallazgos), "tipos": sorted({h.tipo for h in hallazgos}),
                       "idioma": idioma.value},
            )  # fmt: skip
            return self._plantilla(perfil, seleccion, titulo, empresa, motivo, len(hallazgos))
        return _Redactado(redaccion, OrigenRedaccion.CLAUDE, self._redactor.modelo, None, 0)

    @staticmethod
    def _plantilla(
        perfil: PerfilCv,
        seleccion: Seleccion,
        titulo: str,
        empresa: str,
        motivo: str,
        hallazgos: int,
    ) -> _Redactado:
        redaccion = redactar_con_plantilla(perfil, seleccion, titulo, empresa, seleccion.idioma)
        return _Redactado(redaccion, OrigenRedaccion.PLANTILLA, None, motivo, hallazgos)

    def listar(self, postulacion_id: str) -> list[DocumentoGenerado]:
        """Las versiones de la postulación, la más nueva primero (404 si ella no existe)."""
        self._postulaciones.obtener(postulacion_id)
        return self._documentos.listar_por_postulacion(postulacion_id)

    def obtener(self, documento_id: str) -> DocumentoGenerado:
        """Lanza `DocumentoNoEncontradoError` si no existe."""
        return self._documentos.obtener(documento_id)

    def nombre_pdf(self, documento: DocumentoGenerado, prefijo: str) -> str:
        """`CV_<Empresa>_<AAAA-MM-DD>.pdf` con la fecha local en que se generó."""
        dia = documento.creado_en.astimezone(self._zona).date()
        return nombre_archivo(prefijo, documento.contenido.carta.empresa, dia)

    def estado_redactor(self) -> EstadoRedactor:
        """Si el perfil del CV sirve y quién redactaría hoy (sin generar nada)."""
        redactor = "claude" if self._redactor is not None else "plantilla"
        modelo = self._redactor.modelo if self._redactor is not None else None
        try:
            self._fuente_perfil.cargar()
        except (PerfilCvNoConfiguradoError, PerfilCvInvalidoError) as error:
            return EstadoRedactor(False, redactor, modelo, str(error))
        return EstadoRedactor(True, redactor, modelo)
