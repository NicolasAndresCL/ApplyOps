"""Resumen diario: qué cambió desde ayer y qué hay que hacer hoy (0.12.0, ADR 0009).

Es lo que un flujo de n8n LEE (`GET /avisos/diario`) para mandarlo por Telegram. La app no envía
nada: el aviso sale de n8n, que es quien tiene la credencial del bot (ADR 0001 y 0003 siguen
intactos: ApplyOps no contacta a nadie). Aquí solo se decide QUÉ entra y cómo se lee:

- **Ofertas nuevas**: vistas por primera vez en la ventana (`horas`), con puntaje ≥ `min_puntaje`,
  no descartadas; de mayor a menor puntaje.
- **Licitaciones y encargos nuevos**: la misma regla sobre la bandeja de oportunidades.
- **Seguimientos pendientes**: postulaciones que ya pasaron los 7 días sin novedad; la más
  olvidada primero. No dependen de la ventana: siguen ahí hasta que se atiendan.

Cada sección muestra a lo más `tope` elementos y dice cuántos había en total. El texto es plano
(sin Markdown): Telegram no rompe con un guion bajo o un asterisco de un título de oferta.

Revisión Sourcery (PR #16): título, empresa y URL vienen de fuentes externas; en el texto cada campo
queda en UNA línea (saltos y caracteres de control → espacio) y solo se enlazan URL `http(s)` sin
espacios, para que una oferta no pueda inyectar un aviso falso. Las licitaciones con `cierra_en`
ya pasado no entran aunque la última recolección las viera abiertas. Sin novedades, el texto nombra
la ventana pedida (no siempre «desde ayer»).

Refactor: Nicolás Cano Leal / Fecha: 2026-12-05
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from applyops.domain.errores import AvisoInvalidoError
from applyops.domain.postulaciones import Postulacion
from applyops.domain.scoring import OfertaPuntuada
from applyops.domain.servicios.oportunidades_externas import OportunidadPuntuada

HORAS_POR_DEFECTO = 24
MIN_PUNTAJE_POR_DEFECTO = 60
TOPE_POR_DEFECTO = 5
PUNTAJE_MAXIMO = 100
SEGUNDOS_POR_HORA = 3600
ENLACE_OMITIDO = "(enlace omitido: no es http/https)"
# Espacios y caracteres de control (incluye \n, \r, \t y los separadores de línea Unicode).
_NO_IMPRIMIBLE = re.compile(r"[\s\x00-\x1f\x7f-\x9f  ]+")
_URL_SEGURA = re.compile(r"^https?://[^\s\x00-\x1f\x7f-\x9f  ]+$", re.IGNORECASE)


def en_una_linea(texto: str) -> str:
    """El texto sin saltos ni caracteres de control: un campo externo no puede abrir otra línea."""
    return _NO_IMPRIMIBLE.sub(" ", texto).strip()


def url_segura(url: str) -> str:
    """La URL si es http(s) y no trae espacios ni controles; si no, un aviso en su lugar."""
    limpia = url.strip()
    return limpia if _URL_SEGURA.match(limpia) else ENLACE_OMITIDO


@dataclass(frozen=True, slots=True)
class ElementoAviso:
    """Una línea del resumen: algo que mirar, con su enlace."""

    referencia: str  # clave de la oferta u oportunidad, o id de la postulación
    titulo: str
    origen: str  # empresa, comprador u organismo
    url: str
    puntaje: int | None = None
    desde: datetime | None = None  # seguimiento: última actividad


@dataclass(frozen=True, slots=True)
class SeccionAviso:
    """Una sección: los primeros `tope` elementos y cuántos había en total."""

    clave: str
    titulo: str
    elementos: tuple[ElementoAviso, ...]
    total: int


@dataclass(frozen=True, slots=True)
class ResumenDiario:
    generado_en: datetime
    desde: datetime
    secciones: tuple[SeccionAviso, ...]
    zona: ZoneInfo

    @property
    def hay_novedades(self) -> bool:
        return any(s.total for s in self.secciones)

    def seccion(self, clave: str) -> SeccionAviso:
        return next(s for s in self.secciones if s.clave == clave)

    def texto(self) -> str:
        """El mensaje listo para Telegram. Sin novedades, lo dice en una línea."""
        fecha = self.generado_en.astimezone(self.zona).date().isoformat()
        lineas = [f"ApplyOps · resumen del {fecha}"]
        if not self.hay_novedades:
            return f"{lineas[0]}\nSin novedades en {self._ventana()}."
        for seccion in (s for s in self.secciones if s.total):
            mostrados = len(seccion.elementos)
            cuenta = f"{mostrados} de {seccion.total}" if seccion.total > mostrados else mostrados
            lineas += ["", f"{seccion.titulo} ({cuenta}):"]
            lineas += [self._linea(e) for e in seccion.elementos]
        return "\n".join(lineas)

    def _ventana(self) -> str:
        horas = round((self.generado_en - self.desde).total_seconds() / SEGUNDOS_POR_HORA)
        return f"las últimas {horas} horas"

    def _linea(self, e: ElementoAviso) -> str:
        titulo, origen = en_una_linea(e.titulo), en_una_linea(e.origen)
        if e.puntaje is not None:
            cabeza = f"• {e.puntaje} · {titulo} — {origen}"
        else:
            dia = e.desde.astimezone(self.zona).date().isoformat() if e.desde else "?"
            cabeza = f"• {titulo} — {origen} (sin novedades desde {dia})"
        return f"{cabeza}\n  {url_segura(e.url)}"


def _seccion(clave: str, titulo: str, todos: list[ElementoAviso], tope: int) -> SeccionAviso:
    return SeccionAviso(clave, titulo, tuple(todos[:tope]), len(todos))


def armar_resumen_diario(
    ofertas: Sequence[OfertaPuntuada],
    oportunidades: Sequence[OportunidadPuntuada],
    seguimientos: Sequence[Postulacion],
    ahora: datetime,
    zona: ZoneInfo,
    horas: int = HORAS_POR_DEFECTO,
    min_puntaje: int = MIN_PUNTAJE_POR_DEFECTO,
    tope: int = TOPE_POR_DEFECTO,
) -> ResumenDiario:
    """Arma el resumen con lo recibido; no consulta nada (los filtros de ventana van aquí)."""
    if horas < 1 or tope < 1 or not 0 <= min_puntaje <= PUNTAJE_MAXIMO:
        raise AvisoInvalidoError("horas y tope deben ser ≥ 1 y min_puntaje estar entre 0 y 100")
    desde = ahora - timedelta(hours=horas)
    nuevas_ofertas = sorted(
        (
            o
            for o in ofertas
            if o.vista_en >= desde and not o.puntaje.descartada and o.puntaje.total >= min_puntaje
        ),
        key=lambda o: (-o.puntaje.total, o.oferta.clave),
    )
    nuevas_oportunidades = sorted(
        (
            o
            for o in oportunidades
            if o.vista_por_primera_vez >= desde
            and (o.oportunidad.cierra_en is None or o.oportunidad.cierra_en > ahora)
            and not o.puntaje.descartada
            and o.puntaje.total >= min_puntaje
        ),
        key=lambda o: (-o.puntaje.total, o.oportunidad.clave),
    )
    pendientes = sorted(seguimientos, key=lambda p: (p.actualizada_en, p.id))
    secciones = (
        _seccion(
            "ofertas",
            "Ofertas nuevas",
            [
                ElementoAviso(
                    o.oferta.clave, o.oferta.titulo, o.oferta.empresa, o.oferta.url, o.puntaje.total
                )
                for o in nuevas_ofertas
            ],
            tope,
        ),
        _seccion(
            "seguimientos",
            "Postulaciones para hacer seguimiento",
            [
                ElementoAviso(p.id, p.titulo, p.empresa, p.url, desde=p.actualizada_en)
                for p in pendientes
            ],
            tope,
        ),
        _seccion(
            "oportunidades",
            "Licitaciones y encargos nuevos",
            [
                ElementoAviso(
                    o.oportunidad.clave,
                    o.oportunidad.titulo,
                    o.oportunidad.comprador,
                    o.oportunidad.url,
                    o.puntaje.total,
                )
                for o in nuevas_oportunidades
            ],
            tope,
        ),
    )
    return ResumenDiario(generado_en=ahora, desde=desde, secciones=secciones, zona=zona)
