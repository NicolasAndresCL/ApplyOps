"""Caso de uso: consultar la bandeja de ofertas priorizada, con la misma vacante agrupada.

Desde la 0.11.0 la bandeja «agrupa y muestra una» (`domain.dedupe`): la misma vacante publicada
en varias fuentes sale una sola vez, con sus otras publicaciones en `tambien_en`. Se agrupa ANTES
de aplicar el límite: si se recortara primero, un grupo podría quedar partido (el representante
fuera del tope y una hermana adentro) y el límite contaría duplicados. Por eso se le pide al
repositorio un tope alto con nombre (`TOPE_ANTES_DE_AGRUPAR`), se agrupa y recién ahí se recorta
al límite del filtro. El detalle de una oferta también trae sus hermanas.

Expiración declarada por la fuente (`Oferta.vence_en`, p. ej. Himalayas `expiryDate`): una oferta
con `vence_en` <= ahora no se muestra en la bandeja, no puede ser representante de un grupo ni
aparecer en `tambien_en`. Se filtra ANTES de agrupar, con el reloj inyectado. El detalle por
clave sigue respondiendo, pero la marca vencida igual que a las vencidas por recolección.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-02
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import datetime

from applyops.domain.dedupe import OfertaAgrupada, OtraPublicacion, agrupar
from applyops.domain.puertos import FiltroOfertas, RepoOfertas
from applyops.domain.scoring import OfertaPuntuada

# Cuántas ofertas filtradas se traen para agrupar antes de recortar al límite del filtro.
TOPE_ANTES_DE_AGRUPAR = 2000


class ConsultarOfertas:
    """Lectura de ofertas puntuadas, con duplicados entre fuentes agrupados."""

    def __init__(self, repo: RepoOfertas, reloj: Callable[[], datetime]) -> None:
        self._repo = repo
        self._reloj = reloj

    def listar(self, filtro: FiltroOfertas) -> list[OfertaAgrupada]:
        """Bandeja agrupada: un representante por vacante, de mayor a menor puntaje."""
        limite = filtro.limite
        ampliado = replace(
            filtro, limite=None if limite is None else max(limite, TOPE_ANTES_DE_AGRUPAR)
        )
        ahora = self._reloj()
        candidatas = self._repo.listar(ampliado)
        if not filtro.incluir_vencidas:
            candidatas = [p for p in candidatas if not _expirada(p, ahora)]
        return agrupar(candidatas)[: filtro.limite]

    def obtener(self, clave: str) -> OfertaAgrupada:
        """La oferta pedida (aunque no sea el representante de su grupo) y sus hermanas vigentes."""
        ahora = self._reloj()
        oferta = self._repo.obtener(clave)
        if oferta.vencida_en is None and _expirada(oferta, ahora):
            oferta = replace(oferta, vencida_en=oferta.oferta.vence_en)
        hermanas = [h for h in self._repo.otras_del_grupo(oferta) if not _expirada(h, ahora)]
        return OfertaAgrupada(
            oferta,
            tuple(OtraPublicacion(h.oferta.fuente, h.oferta.clave, h.oferta.url) for h in hermanas),
        )


def _expirada(p: OfertaPuntuada, ahora: datetime) -> bool:
    """La fuente declaró que la oferta expira y esa fecha ya pasó."""
    return p.oferta.vence_en is not None and p.oferta.vence_en <= ahora
