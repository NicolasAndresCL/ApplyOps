"""Adaptador de Mercado Público: licitaciones de ChileCompra por su API oficial con ticket personal.

Endpoint: `GET {base}/licitaciones.json?...&ticket=…`. Contrato tomado del diccionario de datos
oficial de ChileCompra («Diccionario de Datos – Licitaciones», api.mercadopublico.cl) y de lo
observado en vivo el 2026-12-02: sin ticket el servidor respondió HTTP 200 con
`{"Codigo": 10500, "Mensaje": "Lo sentimos. Hemos detectado que existen peticiones simultáneas."}`.
Los fixtures `tests/fixtures/mercadopublico_*_sintetico.json` son SINTÉTICOS, armados con ese
diccionario: se reemplazan por respuestas reales cuando llegue el ticket (`MERCADOPUBLICO_TICKET`).

Flujo (peticiones SECUENCIALES, nunca en paralelo: el servidor responde 10500 si hay simultáneas):
1. `?estado=activas` devuelve TODAS las licitaciones publicadas, solo con información básica
   (`CodigoExterno`, `Nombre`, `CodigoEstado`, `FechaCierre`).
2. Prefiltro barato por `Nombre`: solo siguen las que mencionan una palabra clave del perfil y
   ninguna excluida. Evita pedir miles de detalles para quedarse con decenas (límite de la API:
   10.000 peticiones diarias por ticket).
3. El detalle se pide por `?codigo=…`, de a uno y con una pausa configurable, hasta
   `max_detalles` (las de mayor peso de palabras primero).

Resultado `completa=False` si corta por el tope, si omite algún detalle por error o si la respuesta
trae un `Codigo` de error: con un resultado incompleto no se vence nada.

Errores: llegan como HTTP 200 con `Codigo`/`Mensaje` en vez de `Listado`. El 10500 es transitorio
(reintento con backoff exponencial y jitter); cualquier otro código es un error de la fuente y no
se reintenta. Tres detalles fallidos seguidos cortan el ciclo: si el ticket es inválido, no hay
por qué gastar 60 peticiones en descubrirlo.

Minimización de datos: del comprador solo se guardan organismo, unidad y región. `RutUsuario`,
`NombreUsuario`, `CargoUsuario` y `CodigoUsuario` (personas) NO se leen. Fechas: ChileCompra las
publica sin zona, en hora de Chile; se guardan con `America/Santiago`.

Secreto: el ticket es `SecretStr`, solo se usa para armar la petición y se elimina de cualquier
mensaje de error antes de salir. La URL que se loguea pasa por `redactar_url()`.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-02
"""

from __future__ import annotations

import logging
import random
import time
from collections.abc import Callable
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from pydantic import SecretStr

from applyops.adapters.outbound.http_resiliente import (
    BACKOFF_BASE_SEGUNDOS,
    BACKOFF_MAXIMO_SEGUNDOS,
    SECRETO_REDACTADO,
    ClienteHttpResiliente,
)
from applyops.domain.errores import FuenteNoDisponibleError, OportunidadExternaInvalidaError
from applyops.domain.scoring import menciona, normalizar
from applyops.domain.servicios.oportunidades_externas import (
    FUENTE_MERCADO_PUBLICO,
    CriteriosOportunidades,
    OportunidadExterna,
)
from applyops.domain.servicios.puertos import ResultadoBusquedaOportunidades

logger = logging.getLogger(__name__)

NOMBRE = FUENTE_MERCADO_PUBLICO
URL_BASE = "https://api.mercadopublico.cl/servicios/v1/publico/licitaciones.json"
URL_FICHA = "https://www.mercadopublico.cl/Procurement/Modules/RFB/DetailsAcquisition.aspx"
# Hora oficial de las fechas que publica ChileCompra (vienen sin zona).
ZONA_CHILE = ZoneInfo("America/Santiago")
# CodigoEstado 5 = «Publicada» (6 Cerrada, 7 Desierta, 8 Adjudicada, 18 Revocada, 19 Suspendida).
ESTADO_PUBLICADA = 5
# Código con que la API dice «hay peticiones simultáneas»: transitorio, se reintenta con backoff.
CODIGO_PETICIONES_SIMULTANEAS = 10500
# Cuántas veces se vuelve a pedir tras un 10500 antes de rendirse.
INTENTOS_TRANSITORIOS = 3
# Detalles fallidos seguidos tras los cuales se corta el ciclo (¿ticket inválido? ¿API caída?).
MAX_FALLOS_SEGUIDOS = 3
MAX_DETALLES_POR_DEFECTO = 60
PAUSA_MS_POR_DEFECTO = 300
MILISEGUNDOS_POR_SEGUNDO = 1000


class FuenteMercadoPublico:
    """Implementa el puerto `FuenteOportunidades` para las licitaciones de Mercado Público."""

    nombre = NOMBRE

    def __init__(
        self,
        http: ClienteHttpResiliente,
        criterios: CriteriosOportunidades,
        ticket: SecretStr | None,
        url_base: str = URL_BASE,
        max_detalles: int = MAX_DETALLES_POR_DEFECTO,
        pausa_ms: int = PAUSA_MS_POR_DEFECTO,
        dormir: Callable[[float], None] = time.sleep,
        azar: Callable[[], float] = random.random,
    ) -> None:
        self._http = http
        self._criterios = criterios
        self._ticket = ticket
        self._url = url_base
        self._max_detalles = max_detalles
        self._pausa_s = pausa_ms / MILISEGUNDOS_POR_SEGUNDO
        self._dormir = dormir
        self._azar = azar

    @property
    def configurada(self) -> bool:
        """Hay un ticket no vacío. Sin él la fuente no se ejecuta (ni error ni ruido)."""
        return self._ticket is not None and bool(self._ticket.get_secret_value().strip())

    def buscar(self) -> ResultadoBusquedaOportunidades:
        """Lista las activas, prefiltra y pide el detalle de a una. Ver el docstring del módulo."""
        listado = self._pedir({"estado": "activas"})
        candidatas = self._prefiltrar(_items(listado))
        motivos: list[str] = []
        if len(candidatas) > self._max_detalles:
            motivos.append(
                f"{len(candidatas)} candidatas, solo se leyeron {self._max_detalles} (tope)"
            )
            candidatas = candidatas[: self._max_detalles]
        oportunidades: list[OportunidadExterna] = []
        omitidas = 0
        fallos_seguidos = 0
        for i, codigo in enumerate(candidatas):
            if i and self._pausa_s > 0:
                self._dormir(self._pausa_s)
            try:
                oportunidad = _mapear(_primero(_items(self._pedir({"codigo": codigo}))))
            except FuenteNoDisponibleError as error:
                fallos_seguidos += 1
                omitidas += 1
                logger.warning(
                    "Detalle de licitación no disponible, se omite",
                    extra={"fuente": NOMBRE, "codigo": codigo, "motivo": error.motivo},
                )
                if fallos_seguidos >= MAX_FALLOS_SEGUIDOS:
                    motivos.append(f"se cortó tras {fallos_seguidos} detalles fallidos seguidos")
                    break
                continue
            except (KeyError, TypeError, ValueError, OportunidadExternaInvalidaError) as error:
                omitidas += 1
                logger.warning(
                    "Licitación con forma inesperada, se omite",
                    extra={"fuente": NOMBRE, "codigo": codigo, "error": repr(error)},
                )
                continue
            fallos_seguidos = 0
            if oportunidad is not None:
                oportunidades.append(oportunidad)
        if candidatas and not oportunidades and omitidas:
            raise FuenteNoDisponibleError(
                NOMBRE, "no se pudo leer el detalle de ninguna licitación"
            )
        if omitidas:
            motivos.append(f"{omitidas} detalles omitidos")
        return ResultadoBusquedaOportunidades(
            oportunidades, completa=not motivos, motivo="; ".join(motivos)
        )

    def _prefiltrar(self, items: list[dict[str, Any]]) -> list[str]:
        """Códigos de las activas cuyo nombre calza con las palabras clave (más peso primero)."""
        puntuadas: list[tuple[int, str]] = []
        for item in items:
            codigo, nombre = item.get("CodigoExterno"), item.get("Nombre")
            if not isinstance(codigo, str) or not codigo.strip() or not isinstance(nombre, str):
                continue
            texto = normalizar(nombre)
            if any(menciona(texto, excluida) for excluida in self._criterios.palabras_excluidas):
                continue
            peso = sum(
                p.peso
                for p in self._criterios.palabras
                if any(menciona(texto, termino) for termino in p.terminos)
            )
            if peso:
                puntuadas.append((peso, codigo.strip()))
        puntuadas.sort(key=lambda par: (-par[0], par[1]))
        return [codigo for _, codigo in puntuadas]

    def _pedir(self, params: dict[str, str | int]) -> dict[str, Any]:
        """Una petición con el ticket. Reintenta el 10500; cualquier otro `Codigo` es error."""
        cuerpo: Any = None
        for intento in range(1, INTENTOS_TRANSITORIOS + 1):
            cuerpo = self._http.get_json(self._url, params={**params, "ticket": self._secreto()})
            if not isinstance(cuerpo, dict):
                raise FuenteNoDisponibleError(NOMBRE, "respuesta que no es un objeto JSON")
            codigo = cuerpo.get("Codigo")
            if "Listado" in cuerpo or codigo is None:
                return cuerpo
            if codigo != CODIGO_PETICIONES_SIMULTANEAS:
                mensaje = self._sin_secreto(str(cuerpo.get("Mensaje", "")))
                raise FuenteNoDisponibleError(NOMBRE, f"error {codigo} de la API: {mensaje}")
            if intento < INTENTOS_TRANSITORIOS:
                espera = BACKOFF_BASE_SEGUNDOS * 2.0 ** (intento - 1)
                espera = min(BACKOFF_MAXIMO_SEGUNDOS, espera) * self._azar()
                logger.warning(
                    "Peticiones simultáneas (10500), se reintenta",
                    extra={"fuente": NOMBRE, "intento": intento, "espera_s": round(espera, 2)},
                )
                self._dormir(espera)
        raise FuenteNoDisponibleError(
            NOMBRE,
            f"peticiones simultáneas (10500) tras {INTENTOS_TRANSITORIOS} intentos",
        )

    def _secreto(self) -> str:
        return self._ticket.get_secret_value().strip() if self._ticket is not None else ""

    def _sin_secreto(self, texto: str) -> str:
        """Quita el ticket de un mensaje antes de que salga de este módulo."""
        secreto = self._secreto()
        return texto.replace(secreto, SECRETO_REDACTADO) if secreto else texto


def _items(cuerpo: dict[str, Any]) -> list[dict[str, Any]]:
    listado = cuerpo.get("Listado")
    if not isinstance(listado, list):
        raise FuenteNoDisponibleError(NOMBRE, "respuesta sin 'Listado': ¿cambió el contrato?")
    return [i for i in listado if isinstance(i, dict)]


def _primero(items: list[dict[str, Any]]) -> dict[str, Any]:
    """El detalle pedido por código trae una sola licitación; vacío es una respuesta rota."""
    if not items:
        raise ValueError("el detalle vino sin la licitación")
    return items[0]


def _mapear(item: dict[str, Any]) -> OportunidadExterna | None:
    """Traduce el detalle de una licitación al dominio. Pura: testeable con el fixture.

    Devuelve None si la licitación ya no está publicada. Solo lee campos del diccionario de datos;
    de `Comprador` solo organismo, unidad y región (nada de las personas).
    """
    estado = item.get("CodigoEstado")
    if isinstance(estado, int) and estado != ESTADO_PUBLICADA:
        return None
    codigo = str(item["CodigoExterno"]).strip()
    comprador = _objeto(item.get("Comprador"))
    fechas = _objeto(item.get("Fechas"))
    organismo = _texto(comprador.get("NombreOrganismo")) or _texto(comprador.get("NombreUnidad"))
    if organismo is None:
        raise ValueError("licitación sin organismo comprador")
    return OportunidadExterna(
        fuente=NOMBRE,
        id_externo=codigo,
        titulo=str(item["Nombre"]).strip(),
        comprador=organismo,
        url=f"{URL_FICHA}?idlicitacion={codigo}",
        descripcion=_descripcion(item),
        unidad=_texto(comprador.get("NombreUnidad")),
        region=_texto(comprador.get("RegionUnidad")),
        tipo=_texto(item.get("Tipo")),
        monto=_monto(item.get("MontoEstimado")),
        moneda=_texto(item.get("Moneda")),
        publicada_en=_fecha(fechas.get("FechaPublicacion")),
        cierra_en=_fecha(fechas.get("FechaCierre") or item.get("FechaCierre")),
    )


def _objeto(valor: Any) -> dict[str, Any]:
    """El sub-objeto si lo es; si falta o viene con otra forma, uno vacío (parseo tolerante)."""
    return valor if isinstance(valor, dict) else {}


def _descripcion(item: dict[str, Any]) -> str:
    """Descripción más los nombres y categorías de los ítems: ahí suele decir «software»."""
    partes = [_texto(item.get("Descripcion")) or ""]
    items = item.get("Items")
    listado = items.get("Listado") if isinstance(items, dict) else None
    for producto in listado if isinstance(listado, list) else []:
        if isinstance(producto, dict):
            partes += [
                _texto(producto.get("NombreProducto")) or "",
                _texto(producto.get("Categoria")) or "",
            ]
    unicas = dict.fromkeys(p for p in partes if p)
    return " ".join(unicas)


def _texto(valor: Any) -> str | None:
    return valor.strip() or None if isinstance(valor, str) else None


def _monto(valor: Any) -> float | None:
    """`MontoEstimado` viene 0, null o ausente cuando no se publica: eso es «sin dato», no cero."""
    if isinstance(valor, bool) or not isinstance(valor, int | float):
        return None
    return float(valor) if valor > 0 else None


def _fecha(valor: Any) -> datetime | None:
    """Fecha ISO de ChileCompra (sin zona, hora de Chile) → con zona; None si falta o no se lee."""
    if not isinstance(valor, str) or not valor.strip():
        return None
    try:
        fecha = datetime.fromisoformat(valor.strip())
    except ValueError:
        return None
    return fecha if fecha.tzinfo else fecha.replace(tzinfo=ZONA_CHILE)
