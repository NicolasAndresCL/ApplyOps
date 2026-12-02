"""Contract test de Mercado Público contra fixtures SINTÉTICOS armados con el diccionario oficial.

Los fixtures (`tests/fixtures/mercadopublico_*_sintetico.json`) NO son respuestas reales: se armaron
con el diccionario de datos de ChileCompra mientras no hay ticket. Cuando llegue
`MERCADOPUBLICO_TICKET`, se capturan respuestas reales y se reemplazan. Lo único real es la forma
del error 10500 (observado el 2026-12-02 llamando sin ticket: HTTP 200 con `Codigo`/`Mensaje`).

Congela: el flujo activas → prefiltro → detalle de a uno con pausa, el tope de detalles, el 10500
como transitorio y cualquier otro `Codigo` como error sin reintento, la minimización de datos (nada
de RUT, nombre ni cargo de las personas) y que el ticket no aparece en mensajes de error.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-02
"""

from __future__ import annotations

import copy
import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import pytest
from pydantic import SecretStr

from applyops.adapters.outbound.http_resiliente import ClienteHttpResiliente
from applyops.adapters.outbound.mercadopublico import (
    URL_BASE,
    FuenteMercadoPublico,
    _mapear,
)
from applyops.domain.errores import FuenteNoDisponibleError
from applyops.domain.perfil import Skill
from tests.fakes import un_criterios

FIXTURES = Path(__file__).parents[1] / "fixtures"
TICKET = "ticket-secreto-12345"


def _cargar(nombre: str) -> dict[str, Any]:
    datos: dict[str, Any] = json.loads((FIXTURES / nombre).read_text(encoding="utf-8"))
    return datos


@pytest.fixture
def activas() -> dict[str, Any]:
    return _cargar("mercadopublico_activas_sintetico.json")


@pytest.fixture
def detalle() -> dict[str, Any]:
    return _cargar("mercadopublico_detalle_sintetico.json")


@pytest.fixture
def error_10500() -> dict[str, Any]:
    return _cargar("mercadopublico_error_10500_sintetico.json")


@pytest.fixture
def error_ticket() -> dict[str, Any]:
    return _cargar("mercadopublico_error_ticket_sintetico.json")


def _detalle_de(base: dict[str, Any], codigo: str, nombre: str) -> dict[str, Any]:
    """El detalle sintético con otro código y nombre (la API devuelve uno por petición)."""
    copia = copy.deepcopy(base)
    copia["Listado"][0]["CodigoExterno"] = codigo
    copia["Listado"][0]["Nombre"] = nombre
    return copia


class ServidorFalso:
    """Un «api.mercadopublico.cl» en memoria: lista las activas y devuelve el detalle por código."""

    def __init__(self, activas: dict[str, Any], detalle: dict[str, Any]) -> None:
        self.activas = activas
        self.detalle = detalle
        self.pedidos: list[httpx.Request] = []
        # codigo → respuesta fija (para simular errores por licitación)
        self.especiales: dict[str, Any] = {}
        # Respuestas que se entregan primero al listado (para simular 10500 y luego éxito).
        self.cola_listado: list[Any] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.pedidos.append(request)
        params = request.url.params
        assert params["ticket"] == TICKET, "toda petición lleva el ticket"
        if "estado" in params:
            if self.cola_listado:
                return httpx.Response(200, json=self.cola_listado.pop(0))
            return httpx.Response(200, json=self.activas)
        codigo = params["codigo"]
        if codigo in self.especiales:
            return httpx.Response(200, json=self.especiales[codigo])
        nombre = next(
            i["Nombre"]
            for i in self.activas["Listado"]
            if isinstance(i, dict) and i.get("CodigoExterno") == codigo
        )
        return httpx.Response(200, json=_detalle_de(self.detalle, codigo, nombre))

    @property
    def codigos_pedidos(self) -> list[str]:
        return [p.url.params["codigo"] for p in self.pedidos if "codigo" in p.url.params]


def _fuente(
    servidor: ServidorFalso,
    ticket: str | None = TICKET,
    max_detalles: int = 60,
    pausa_ms: int = 300,
    criterios: Any = None,
) -> tuple[FuenteMercadoPublico, list[float]]:
    esperas: list[float] = []
    http = ClienteHttpResiliente(
        httpx.Client(transport=httpx.MockTransport(servidor)),
        "mercadopublico",
        dormir=esperas.append,
    )
    fuente = FuenteMercadoPublico(
        http,
        criterios
        or un_criterios(palabras=(*un_criterios().palabras, Skill("mantención de sistemas", 2))),
        SecretStr(ticket) if ticket is not None else None,
        max_detalles=max_detalles,
        pausa_ms=pausa_ms,
        dormir=esperas.append,
        azar=lambda: 1.0,
    )
    return fuente, esperas


# --- configuración ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("ticket", "configurada"), [(None, False), ("", False), ("  ", False), ("x", True)]
)
def test_configurada_solo_con_un_ticket_no_vacio(
    activas: dict[str, Any], detalle: dict[str, Any], ticket: str | None, configurada: bool
) -> None:
    fuente, _ = _fuente(ServidorFalso(activas, detalle), ticket=ticket)
    assert fuente.configurada is configurada
    assert fuente.nombre == "mercadopublico"


def test_el_ticket_no_sale_en_el_repr_de_la_fuente(
    activas: dict[str, Any], detalle: dict[str, Any]
) -> None:
    fuente, _ = _fuente(ServidorFalso(activas, detalle))
    assert TICKET not in repr(fuente)
    assert TICKET not in repr(fuente._ticket)  # SecretStr se imprime enmascarado


# --- forma de los fixtures --------------------------------------------------------------------


def test_los_fixtures_tienen_la_forma_del_diccionario(
    activas: dict[str, Any], detalle: dict[str, Any]
) -> None:
    assert {"Cantidad", "FechaCreacion", "Version", "Listado"} <= set(activas)
    for item in activas["Listado"]:
        assert {"CodigoExterno", "Nombre", "CodigoEstado", "FechaCierre"} <= set(item)
    licitacion = detalle["Listado"][0]
    for campo in ("CodigoExterno", "Nombre", "CodigoEstado", "Descripcion", "Comprador", "Tipo",
                  "Moneda", "MontoEstimado", "Fechas"):  # fmt: skip
        assert campo in licitacion, f"el diccionario define {campo!r}"
    assert {"NombreOrganismo", "NombreUnidad", "RegionUnidad"} <= set(licitacion["Comprador"])
    assert {"FechaPublicacion", "FechaCierre"} <= set(licitacion["Fechas"])


# --- mapeo ------------------------------------------------------------------------------------


def test_mapea_el_detalle_con_los_nombres_del_diccionario(detalle: dict[str, Any]) -> None:
    op = _mapear(detalle["Listado"][0])
    assert op is not None
    assert op.fuente == "mercadopublico"
    assert op.clave == "mercadopublico:5001-10-LE26"
    assert op.titulo == "Desarrollo de sistema web para gestión documental"
    assert op.comprador == "Municipalidad de Ejemplo"
    assert op.unidad == "Dirección de Tecnología"
    assert op.region == "Región Metropolitana de Santiago"
    assert op.tipo == "LE"
    assert (op.monto, op.moneda) == (12_000_000.0, "CLP")
    assert op.url == (
        "https://www.mercadopublico.cl/Procurement/Modules/RFB/DetailsAcquisition.aspx"
        "?idlicitacion=5001-10-LE26"
    )
    # La descripción suma los ítems: ahí suele decir «software».
    assert "unidad de partes" in op.descripcion
    assert "Servicios de desarrollo de software" in op.descripcion


def test_las_fechas_llevan_zona_de_chile(detalle: dict[str, Any]) -> None:
    op = _mapear(detalle["Listado"][0])
    assert op is not None
    chile = ZoneInfo("America/Santiago")
    assert op.cierra_en == datetime(2026, 12, 18, 15, 0, tzinfo=chile)
    assert op.publicada_en == datetime(2026, 12, 1, 10, 0, tzinfo=chile)
    assert op.cierra_en.utcoffset() == timedelta(hours=-3)  # horario de verano en diciembre


def test_los_datos_de_las_personas_del_comprador_no_se_mapean(detalle: dict[str, Any]) -> None:
    """Minimización de datos: ni RUT, ni nombre, ni cargo, ni código del usuario responsable."""
    op = _mapear(detalle["Listado"][0])
    assert op is not None
    todo = repr(op)
    for dato_personal in (
        "11.111.111-1",  # RutUsuario
        "999999",  # CodigoUsuario
        "Persona Ficticia",  # NombreUsuario / NombreResponsable*
        "Encargada de Compras",  # CargoUsuario
        "pagos@ejemplo.invalid",
        "contrato@ejemplo.invalid",
        "+56 2 0000 0000",
    ):
        assert dato_personal not in todo
    assert not any("usuario" in campo.lower() for campo in op.__dataclass_fields__)


@pytest.mark.parametrize("monto", [0, None, "sin dato", True, -5])
def test_monto_en_cero_nulo_o_raro_es_sin_dato_no_cero(detalle: dict[str, Any], monto: Any) -> None:
    licitacion = detalle["Listado"][0]
    licitacion["MontoEstimado"] = monto
    op = _mapear(licitacion)
    assert op is not None
    assert op.monto is None


def test_monto_ausente_es_sin_dato(detalle: dict[str, Any]) -> None:
    licitacion = detalle["Listado"][0]
    del licitacion["MontoEstimado"]
    op = _mapear(licitacion)
    assert op is not None
    assert op.monto is None


def test_una_licitacion_que_ya_no_esta_publicada_no_se_mapea(detalle: dict[str, Any]) -> None:
    licitacion = detalle["Listado"][0]
    licitacion["CodigoEstado"] = 8  # Adjudicada
    assert _mapear(licitacion) is None


def test_cierre_cae_a_la_fecha_del_nivel_superior_y_tolera_basura(detalle: dict[str, Any]) -> None:
    licitacion = detalle["Listado"][0]
    del licitacion["Fechas"]["FechaCierre"]
    op = _mapear(licitacion)
    assert op is not None and op.cierra_en is not None  # usa `FechaCierre` de la raíz
    licitacion["FechaCierre"] = "no es fecha"
    licitacion["Fechas"]["FechaPublicacion"] = 12345
    op = _mapear(licitacion)
    assert op is not None
    assert op.cierra_en is None
    assert op.publicada_en is None


def test_sin_organismo_ni_unidad_la_licitacion_no_se_mapea(detalle: dict[str, Any]) -> None:
    licitacion = detalle["Listado"][0]
    licitacion["Comprador"] = {"RegionUnidad": "X"}
    with pytest.raises(ValueError, match="organismo"):
        _mapear(licitacion)


def test_comprador_cae_al_nombre_de_la_unidad(detalle: dict[str, Any]) -> None:
    licitacion = detalle["Listado"][0]
    licitacion["Comprador"]["NombreOrganismo"] = "  "
    op = _mapear(licitacion)
    assert op is not None
    assert op.comprador == "Dirección de Tecnología"


# --- búsqueda ---------------------------------------------------------------------------------


def test_busca_lista_prefiltra_y_pide_el_detalle_de_a_uno(
    activas: dict[str, Any], detalle: dict[str, Any]
) -> None:
    servidor = ServidorFalso(activas, detalle)
    fuente, esperas = _fuente(servidor)

    resultado = fuente.buscar()

    assert resultado.completa is True
    assert resultado.motivo == ""
    assert [o.id_externo for o in resultado.oportunidades] == [
        "5001-10-LE26",
        "5002-11-L126",
        "5006-15-LE26",
    ]
    # El primer pedido es el listado de activas; después, un detalle por código, secuencial.
    assert servidor.pedidos[0].url.params["estado"] == "activas"
    assert servidor.codigos_pedidos == ["5001-10-LE26", "5002-11-L126", "5006-15-LE26"]
    # Las excluidas (obras, aseo) y las sin palabra clave (mobiliario) nunca se piden.
    assert not {"5003-12-LE26", "5004-13-LP26", "5005-14-LE26"} & set(servidor.codigos_pedidos)
    assert len(servidor.pedidos) == 4
    assert str(servidor.pedidos[0].url).startswith(URL_BASE)
    # Pausa entre detalles (no antes del primero): 3 detalles → 2 pausas de 0,3 s.
    assert esperas == [0.3, 0.3]


def test_con_pausa_cero_no_duerme(activas: dict[str, Any], detalle: dict[str, Any]) -> None:
    fuente, esperas = _fuente(ServidorFalso(activas, detalle), pausa_ms=0)
    fuente.buscar()
    assert esperas == []


def test_corte_por_tope_de_detalles_deja_el_resultado_incompleto(
    activas: dict[str, Any], detalle: dict[str, Any]
) -> None:
    servidor = ServidorFalso(activas, detalle)
    fuente, _ = _fuente(servidor, max_detalles=2)

    resultado = fuente.buscar()

    assert resultado.completa is False
    assert "tope" in resultado.motivo
    # Se leen primero las de más peso de palabras (5001 y 5002, peso 3; la 5006 pesa 2).
    assert servidor.codigos_pedidos == ["5001-10-LE26", "5002-11-L126"]
    assert len(resultado.oportunidades) == 2


def test_el_10500_es_transitorio_y_se_reintenta_con_backoff(
    activas: dict[str, Any], detalle: dict[str, Any], error_10500: dict[str, Any]
) -> None:
    servidor = ServidorFalso(activas, detalle)
    servidor.cola_listado = [error_10500, error_10500]  # dos 10500 y luego el listado bueno
    fuente, esperas = _fuente(servidor, pausa_ms=0)

    resultado = fuente.buscar()

    assert len(resultado.oportunidades) == 3 and resultado.completa
    # Backoff exponencial con jitter completo (azar=1): 1 s y luego 2 s.
    assert esperas == [1.0, 2.0]


def test_el_10500_persistente_agota_los_intentos_y_degrada(
    activas: dict[str, Any], detalle: dict[str, Any], error_10500: dict[str, Any]
) -> None:
    servidor = ServidorFalso(activas, detalle)
    servidor.cola_listado = [error_10500] * 5
    fuente, esperas = _fuente(servidor)

    with pytest.raises(FuenteNoDisponibleError, match="10500"):
        fuente.buscar()
    assert len(servidor.pedidos) == 3, "3 intentos y se rinde"
    assert len(esperas) == 2


def test_un_error_de_ticket_no_se_reintenta_y_no_filtra_el_ticket(
    activas: dict[str, Any], detalle: dict[str, Any], error_ticket: dict[str, Any]
) -> None:
    servidor = ServidorFalso(activas, detalle)
    servidor.cola_listado = [error_ticket]
    fuente, esperas = _fuente(servidor)

    with pytest.raises(FuenteNoDisponibleError) as info:
        fuente.buscar()

    assert len(servidor.pedidos) == 1, "un Codigo de error distinto de 10500 no se reintenta"
    assert esperas == []
    assert "203" in str(info.value)
    assert TICKET not in str(info.value)


def test_si_el_servidor_repite_el_ticket_en_el_mensaje_se_enmascara(
    activas: dict[str, Any], detalle: dict[str, Any]
) -> None:
    servidor = ServidorFalso(activas, detalle)
    servidor.cola_listado = [{"Codigo": 203, "Mensaje": f"Ticket {TICKET} no válido"}]
    fuente, _ = _fuente(servidor)
    with pytest.raises(FuenteNoDisponibleError) as info:
        fuente.buscar()
    assert TICKET not in str(info.value)
    assert "***" in str(info.value)


def test_un_detalle_con_error_se_omite_y_el_resultado_queda_incompleto(
    activas: dict[str, Any], detalle: dict[str, Any], error_ticket: dict[str, Any]
) -> None:
    servidor = ServidorFalso(activas, detalle)
    servidor.especiales["5002-11-L126"] = error_ticket
    fuente, _ = _fuente(servidor, pausa_ms=0)

    resultado = fuente.buscar()

    assert [o.id_externo for o in resultado.oportunidades] == ["5001-10-LE26", "5006-15-LE26"]
    assert resultado.completa is False
    assert "1 detalles omitidos" in resultado.motivo


def test_tres_detalles_fallidos_seguidos_cortan_el_ciclo(
    activas: dict[str, Any], detalle: dict[str, Any], error_ticket: dict[str, Any]
) -> None:
    """Con un ticket inválido no se gastan 60 peticiones en descubrirlo."""
    activas["Listado"] += [
        {"CodigoExterno": f"6{i}-1-LE26", "Nombre": f"Sistema web {i}", "CodigoEstado": 5,
         "FechaCierre": "2026-12-30T10:00:00"}
        for i in range(10)
    ]  # fmt: skip
    servidor = ServidorFalso(activas, detalle)
    for item in activas["Listado"]:
        servidor.especiales[item["CodigoExterno"]] = error_ticket
    servidor.especiales["5001-10-LE26"] = _detalle_de(detalle, "5001-10-LE26", "Sistema web ok")
    fuente, _ = _fuente(servidor, pausa_ms=0)

    resultado = fuente.buscar()

    assert len(resultado.oportunidades) == 1
    assert resultado.completa is False
    assert "cortó tras 3 detalles fallidos seguidos" in resultado.motivo
    # 1 listado + 1 detalle bueno + 3 fallidos seguidos = 5 peticiones, no las 14 posibles.
    assert len(servidor.pedidos) == 5


def test_si_ningun_detalle_se_pudo_leer_es_un_error_de_la_fuente(
    activas: dict[str, Any], detalle: dict[str, Any], error_ticket: dict[str, Any]
) -> None:
    servidor = ServidorFalso(activas, detalle)
    for item in activas["Listado"]:
        servidor.especiales[item["CodigoExterno"]] = error_ticket
    fuente, _ = _fuente(servidor, pausa_ms=0)
    with pytest.raises(FuenteNoDisponibleError, match="ninguna licitación"):
        fuente.buscar()


def test_una_licitacion_adjudicada_entre_listado_y_detalle_no_cuenta_como_omitida(
    activas: dict[str, Any], detalle: dict[str, Any]
) -> None:
    servidor = ServidorFalso(activas, detalle)
    cerrada = _detalle_de(detalle, "5002-11-L126", "x")
    cerrada["Listado"][0]["CodigoEstado"] = 8
    servidor.especiales["5002-11-L126"] = cerrada
    fuente, _ = _fuente(servidor, pausa_ms=0)

    resultado = fuente.buscar()

    assert [o.id_externo for o in resultado.oportunidades] == ["5001-10-LE26", "5006-15-LE26"]
    assert resultado.completa is True


def test_un_detalle_vacio_o_con_forma_rara_se_omite(
    activas: dict[str, Any], detalle: dict[str, Any]
) -> None:
    servidor = ServidorFalso(activas, detalle)
    servidor.especiales["5002-11-L126"] = {"Cantidad": 0, "Listado": []}
    sin_organismo = _detalle_de(detalle, "5006-15-LE26", "x")
    sin_organismo["Listado"][0]["Comprador"] = {}
    servidor.especiales["5006-15-LE26"] = sin_organismo
    fuente, _ = _fuente(servidor, pausa_ms=0)

    resultado = fuente.buscar()

    assert [o.id_externo for o in resultado.oportunidades] == ["5001-10-LE26"]
    assert resultado.completa is False


@pytest.mark.parametrize("cuerpo", [["no", "es", "objeto"], {"Cantidad": 0}, {"Listado": "x"}])
def test_respuestas_con_otra_forma_son_error_de_la_fuente(
    activas: dict[str, Any], detalle: dict[str, Any], cuerpo: Any
) -> None:
    servidor = ServidorFalso(activas, detalle)
    servidor.cola_listado = [cuerpo]
    fuente, _ = _fuente(servidor)
    with pytest.raises(FuenteNoDisponibleError):
        fuente.buscar()


def test_sin_activas_que_calcen_el_resultado_es_vacio_y_completo(
    activas: dict[str, Any], detalle: dict[str, Any]
) -> None:
    activas["Listado"] = [i for i in activas["Listado"] if i["CodigoExterno"] == "5004-13-LP26"]
    fuente, _ = _fuente(ServidorFalso(activas, detalle))
    resultado = fuente.buscar()
    assert (resultado.oportunidades, resultado.completa) == ([], True)


def test_el_listado_ignora_items_sin_codigo_o_sin_nombre(
    activas: dict[str, Any], detalle: dict[str, Any]
) -> None:
    activas["Listado"] = [
        {"Nombre": "Sistema web sin código"},
        {"CodigoExterno": "7000-1-LE26"},
        "basura",
        *activas["Listado"][:1],
    ]
    servidor = ServidorFalso(activas, detalle)
    fuente, _ = _fuente(servidor)
    assert [o.id_externo for o in fuente.buscar().oportunidades] == ["5001-10-LE26"]
