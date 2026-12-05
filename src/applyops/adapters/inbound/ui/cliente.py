"""Cliente HTTP de la UI hacia la API de ApplyOps.

La UI es un adaptador de entrada más: consume la API por HTTP como lo haría n8n
o cualquier otro cliente, y no importa casos de uso por atajo. Así el backend
sigue siendo reutilizable y la UI, reemplazable.

Asíncrono (`httpx.AsyncClient`) para no bloquear el event loop de NiceGUI, con
timeout en toda llamada. Los errores salen tipados:
- `ApiNoDisponibleError`: no hubo respuesta (red, timeout, 5xx). La UI ofrece reintentar.
- `ApiRechazoError`: la API respondió con su contrato de error (`codigo`, `mensaje`).

Desde la 0.5.0 cubre también el embudo comercial (prospectos y oportunidades) y
desde la 0.6.0 el cotizador (catálogo, simular, guardar y propuesta en Markdown) y
desde la 0.7.0 el seguimiento de postulaciones (alta, estado, notas, resumen semanal) y
desde la 0.8.0 los contratos de mantención (alta, estado, plan, horas), las métricas de
la semana y la serie de MRR y desde la 0.9.0 la generación y descarga del CV y la carta
(estado del redactor, versiones, generar con timeout de 2 minutos y bajar los PDF) y desde la
0.10.0 las licitaciones y encargos freelance (bandeja, fuentes, detalle, recolectar y llevar al
embudo) y desde la 0.11.0 el estado de las fuentes de ofertas (`GET /fuentes`). Desde la 0.12.0, si
se le da `token`, lo manda en `Authorization: Bearer` en toda llamada (la API lo exige cuando
`API_TOKEN` está definido); un 401 o un 429 llegan como `ApiRechazoError` con su mensaje.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-04
"""

from __future__ import annotations

import re
from typing import Any

import httpx

from applyops import __version__

# Una recolección con una fuente tarda ~7 s; con más fuentes, más. El resto es instantáneo.
TIMEOUT_SEGUNDOS = 10.0
TIMEOUT_RECOLECCION_SEGUNDOS = 120.0
# Generar el CV y la carta con Claude: hasta 60 s por intento de la API más sus reintentos.
TIMEOUT_DOCUMENTOS_SEGUNDOS = 120.0
# Código con que la API dice «esta oferta aún no se sigue» (no es un fallo para la UI).
CODIGO_POSTULACION_AUSENTE = "postulacion_no_encontrada"


class ApiNoDisponibleError(Exception):
    """La API no respondió o falló del lado del servidor."""


class ApiRechazoError(Exception):
    """La API respondió con un error de su contrato (`{"error": {"codigo", "mensaje"}}`)."""

    def __init__(self, estado: int, codigo: str, mensaje: str) -> None:
        super().__init__(mensaje)
        self.estado = estado
        self.codigo = codigo
        self.mensaje = mensaje


class ClienteApi:
    """Operaciones que la UI necesita de la API."""

    def __init__(
        self,
        url_base: str,
        transporte: httpx.AsyncBaseTransport | None = None,
        token: str | None = None,
    ) -> None:
        cabeceras = {"User-Agent": f"ApplyOps-UI/{__version__}"}
        if token:
            cabeceras["Authorization"] = f"Bearer {token}"
        self._http = httpx.AsyncClient(
            base_url=url_base.rstrip("/"),
            transport=transporte,
            timeout=TIMEOUT_SEGUNDOS,
            headers=cabeceras,
        )

    async def cerrar(self) -> None:
        await self._http.aclose()

    async def listar_ofertas(
        self,
        min_puntaje: int = 0,
        incluir_descartadas: bool = False,
        limite: int = 500,
        idioma: str | None = None,
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {
            "min_puntaje": min_puntaje,
            "incluir_descartadas": str(incluir_descartadas).lower(),
            "limite": limite,
        }
        if idioma:
            params["idioma"] = idioma
        datos: list[dict[str, Any]] = await self._pedir("GET", "/ofertas", params=params)
        return datos

    async def obtener_oferta(self, clave: str) -> dict[str, Any]:
        datos: dict[str, Any] = await self._pedir("GET", f"/ofertas/{clave}")
        return datos

    async def registrar_oferta(self, entrada: dict[str, Any]) -> dict[str, Any]:
        datos: dict[str, Any] = await self._pedir("POST", "/ofertas", json=entrada)
        return datos

    async def listar_fuentes(self) -> list[dict[str, Any]]:
        """Estado de cada fuente de ofertas: habilitada, última recolección y circuito."""
        datos: list[dict[str, Any]] = await self._pedir("GET", "/fuentes")
        return datos

    async def recolectar(self) -> dict[str, Any]:
        datos: dict[str, Any] = await self._pedir(
            "POST", "/recolecciones", timeout=TIMEOUT_RECOLECCION_SEGUNDOS
        )
        return datos

    async def listar_oportunidades(self, etapa: str | None = None) -> list[dict[str, Any]]:
        params = {"etapa": etapa} if etapa else None
        datos: list[dict[str, Any]] = await self._pedir("GET", "/oportunidades", params=params)
        return datos

    async def obtener_oportunidad(self, id: str) -> dict[str, Any]:
        datos: dict[str, Any] = await self._pedir("GET", f"/oportunidades/{id}")
        return datos

    async def registrar_prospecto(self, entrada: dict[str, Any]) -> dict[str, Any]:
        datos: dict[str, Any] = await self._pedir("POST", "/prospectos", json=entrada)
        return datos

    async def abrir_oportunidad(self, entrada: dict[str, Any]) -> dict[str, Any]:
        datos: dict[str, Any] = await self._pedir("POST", "/oportunidades", json=entrada)
        return datos

    async def mover_oportunidad(
        self, id: str, etapa: str, motivo: str | None = None, nota: str = ""
    ) -> dict[str, Any]:
        cuerpo = {"etapa": etapa, "motivo": motivo, "nota": nota}
        datos: dict[str, Any] = await self._pedir(
            "PATCH", f"/oportunidades/{id}/etapa", json=cuerpo
        )
        return datos

    async def borrar_prospecto(self, id: str) -> None:
        await self._pedir("DELETE", f"/prospectos/{id}")

    async def catalogo(self) -> dict[str, Any]:
        datos: dict[str, Any] = await self._pedir("GET", "/catalogo")
        return datos

    async def simular_cotizacion(self, seleccion: dict[str, Any]) -> dict[str, Any]:
        datos: dict[str, Any] = await self._pedir("POST", "/cotizaciones/simular", json=seleccion)
        return datos

    async def guardar_cotizacion(self, id: str, seleccion: dict[str, Any]) -> dict[str, Any]:
        datos: dict[str, Any] = await self._pedir(
            "PUT", f"/oportunidades/{id}/cotizacion", json=seleccion
        )
        return datos

    async def propuesta(self, id: str) -> str:
        """Borrador en Markdown de la cotización guardada."""
        texto: str = await self._pedir("GET", f"/oportunidades/{id}/propuesta", como_texto=True)
        return texto

    async def crear_postulacion(self, oferta_clave: str, nota: str = "") -> dict[str, Any]:
        cuerpo = {"oferta_clave": oferta_clave, "nota": nota}
        datos: dict[str, Any] = await self._pedir("POST", "/postulaciones", json=cuerpo)
        return datos

    async def listar_postulaciones(
        self, estado: str | None = None, seguimiento: bool = False
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"seguimiento": str(seguimiento).lower()}
        if estado:
            params["estado"] = estado
        datos: list[dict[str, Any]] = await self._pedir("GET", "/postulaciones", params=params)
        return datos

    async def resumen_semanal(self, semana: str | None = None) -> dict[str, Any]:
        params = {"semana": semana} if semana else None
        datos: dict[str, Any] = await self._pedir(
            "GET", "/postulaciones/resumen-semanal", params=params
        )
        return datos

    async def obtener_postulacion(self, id: str) -> dict[str, Any]:
        datos: dict[str, Any] = await self._pedir("GET", f"/postulaciones/{id}")
        return datos

    async def postulacion_de_oferta(self, clave: str) -> dict[str, Any] | None:
        """La postulación que sigue esa oferta, o None si aún no se sigue."""
        try:
            datos: dict[str, Any] = await self._pedir("GET", f"/ofertas/{clave}/postulacion")
        except ApiRechazoError as error:
            if error.codigo == CODIGO_POSTULACION_AUSENTE:
                return None
            raise
        return datos

    async def mover_postulacion(
        self, id: str, destino: str, nota: str = "", motivo: str | None = None
    ) -> dict[str, Any]:
        cuerpo = {"destino": destino, "nota": nota, "motivo": motivo}
        datos: dict[str, Any] = await self._pedir(
            "POST", f"/postulaciones/{id}/estado", json=cuerpo
        )
        return datos

    async def anotar_postulacion(self, id: str, texto: str) -> dict[str, Any]:
        datos: dict[str, Any] = await self._pedir(
            "POST", f"/postulaciones/{id}/notas", json={"texto": texto}
        )
        return datos

    async def borrar_postulacion(self, id: str) -> None:
        await self._pedir("DELETE", f"/postulaciones/{id}")

    async def abrir_contrato(
        self, oportunidad_id: str, plan: str | None = None, inicio: str | None = None
    ) -> dict[str, Any]:
        cuerpo = {"oportunidad_id": oportunidad_id, "plan": plan, "inicio": inicio}
        datos: dict[str, Any] = await self._pedir("POST", "/contratos", json=cuerpo)
        return datos

    async def listar_contratos(self, estado: str | None = None) -> list[dict[str, Any]]:
        params = {"estado": estado} if estado else None
        datos: list[dict[str, Any]] = await self._pedir("GET", "/contratos", params=params)
        return datos

    async def obtener_contrato(self, id: str) -> dict[str, Any]:
        datos: dict[str, Any] = await self._pedir("GET", f"/contratos/{id}")
        return datos

    async def contratos_de_oportunidad(self, oportunidad_id: str) -> list[dict[str, Any]]:
        datos: list[dict[str, Any]] = await self._pedir(
            "GET", f"/oportunidades/{oportunidad_id}/contratos"
        )
        return datos

    async def cambiar_estado_contrato(
        self,
        id: str,
        destino: str,
        motivo: str | None = None,
        nota: str = "",
        fecha: str | None = None,
    ) -> dict[str, Any]:
        cuerpo = {"destino": destino, "motivo": motivo, "nota": nota, "fecha": fecha}
        datos: dict[str, Any] = await self._pedir("POST", f"/contratos/{id}/estado", json=cuerpo)
        return datos

    async def cambiar_plan_contrato(
        self, id: str, plan: str, nota: str = "", fecha: str | None = None
    ) -> dict[str, Any]:
        cuerpo = {"plan": plan, "nota": nota, "fecha": fecha}
        datos: dict[str, Any] = await self._pedir("POST", f"/contratos/{id}/plan", json=cuerpo)
        return datos

    async def registrar_horas_contrato(
        self, id: str, horas: float, nota: str = "", fecha: str | None = None
    ) -> dict[str, Any]:
        cuerpo = {"horas": horas, "nota": nota, "fecha": fecha}
        datos: dict[str, Any] = await self._pedir("POST", f"/contratos/{id}/horas", json=cuerpo)
        return datos

    async def metricas_servicios(self, semana: str | None = None) -> dict[str, Any]:
        params = {"semana": semana} if semana else None
        datos: dict[str, Any] = await self._pedir("GET", "/metricas/servicios", params=params)
        return datos

    async def serie_mrr(self, meses: int = 12) -> list[dict[str, Any]]:
        datos: list[dict[str, Any]] = await self._pedir(
            "GET", "/metricas/mrr", params={"meses": meses}
        )
        return datos

    async def estado_redactor(self) -> dict[str, Any]:
        """Si existe el perfil del CV y quién redactaría (Claude con su modelo, o la plantilla)."""
        datos: dict[str, Any] = await self._pedir("GET", "/documentos/redactor")
        return datos

    async def listar_documentos(self, postulacion_id: str) -> list[dict[str, Any]]:
        datos: list[dict[str, Any]] = await self._pedir(
            "GET", f"/postulaciones/{postulacion_id}/documentos"
        )
        return datos

    async def generar_documentos(
        self, postulacion_id: str, idioma: str | None = None, usar_claude: bool = True
    ) -> dict[str, Any]:
        """Genera el CV y la carta. Con Claude puede tardar: timeout propio de 2 minutos."""
        cuerpo = {"idioma": idioma, "usar_claude": usar_claude}
        datos: dict[str, Any] = await self._pedir(
            "POST",
            f"/postulaciones/{postulacion_id}/documentos",
            json=cuerpo,
            timeout=TIMEOUT_DOCUMENTOS_SEGUNDOS,
        )
        return datos

    async def descargar_pdf(self, documento_id: str, tipo: str) -> tuple[bytes, str]:
        """Los bytes del PDF (`tipo` = «cv» o «carta») y el nombre de archivo que propone la API."""
        respuesta: httpx.Response = await self._pedir(
            "GET", f"/documentos/{documento_id}/{tipo}.pdf", como_respuesta=True
        )
        propuesto = re.search(
            r'filename="([^"]+)"', respuesta.headers.get("content-disposition", "")
        )
        return respuesta.content, propuesto.group(1) if propuesto else f"{tipo}.pdf"

    async def listar_oportunidades_externas(
        self,
        min_puntaje: int = 0,
        fuente: str | None = None,
        incluir_descartadas: bool = False,
        limite: int = 500,
    ) -> list[dict[str, Any]]:
        """Bandeja de licitaciones y encargos freelance (`/oportunidades-externas`)."""
        params: dict[str, Any] = {
            "min_puntaje": min_puntaje,
            "incluir_descartadas": str(incluir_descartadas).lower(),
            "limite": limite,
        }
        if fuente:
            params["fuente"] = fuente
        datos: list[dict[str, Any]] = await self._pedir(
            "GET", "/oportunidades-externas", params=params
        )
        return datos

    async def fuentes_oportunidades(self) -> list[dict[str, Any]]:
        datos: list[dict[str, Any]] = await self._pedir("GET", "/oportunidades-externas/fuentes")
        return datos

    async def obtener_oportunidad_externa(self, clave: str) -> dict[str, Any]:
        datos: dict[str, Any] = await self._pedir("GET", f"/oportunidades-externas/{clave}")
        return datos

    async def recolectar_oportunidades(self) -> dict[str, Any]:
        """Recolecta licitaciones y encargos; con varias peticiones pausadas puede tardar."""
        datos: dict[str, Any] = await self._pedir(
            "POST", "/recolecciones/oportunidades", timeout=TIMEOUT_RECOLECCION_SEGUNDOS
        )
        return datos

    async def llevar_al_embudo(self, clave: str) -> dict[str, Any]:
        """Crea prospecto y oportunidad «identificado»; no contacta a nadie (ADR 0003)."""
        datos: dict[str, Any] = await self._pedir("POST", f"/oportunidades-externas/{clave}/embudo")
        return datos

    async def estado(self) -> dict[str, Any]:
        """Versión de la API (`/health`) y si su base responde (`/ready`), sin lanzar."""
        try:
            salud = await self._http.get("/health")
            listo = await self._http.get("/ready")
        except httpx.HTTPError:
            return {"api": False, "base_de_datos": False, "version": None}
        return {
            "api": salud.status_code == 200,
            "base_de_datos": listo.status_code == 200,
            "version": salud.json().get("version") if salud.status_code == 200 else None,
        }

    async def _pedir(
        self,
        metodo: str,
        ruta: str,
        como_texto: bool = False,
        como_respuesta: bool = False,
        **kwargs: Any,
    ) -> Any:
        try:
            respuesta = await self._http.request(metodo, ruta, **kwargs)
        except httpx.TimeoutException as error:
            raise ApiNoDisponibleError("La API no respondió a tiempo") from error
        except httpx.HTTPError as error:
            raise ApiNoDisponibleError(
                f"No se pudo conectar con la API ({type(error).__name__})"
            ) from error
        if respuesta.status_code >= 500:
            raise ApiNoDisponibleError(f"La API falló (HTTP {respuesta.status_code})")
        if respuesta.is_error:
            raise _rechazo(respuesta)
        if respuesta.status_code == 204:
            return None
        if como_respuesta:  # los PDF: hacen falta los bytes y la cabecera del nombre
            return respuesta
        return respuesta.text if como_texto else respuesta.json()


def _rechazo(respuesta: httpx.Response) -> ApiRechazoError:
    try:
        error = respuesta.json()["error"]
        return ApiRechazoError(respuesta.status_code, str(error["codigo"]), str(error["mensaje"]))
    except ValueError, KeyError, TypeError:
        return ApiRechazoError(
            respuesta.status_code, "desconocido", f"HTTP {respuesta.status_code}"
        )
