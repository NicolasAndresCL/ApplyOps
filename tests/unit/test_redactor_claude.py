"""Adaptador de Claude con un cliente falso: mapeo de fallos y prompt sin datos de contacto.

El doble solo tiene `.messages.parse` (lo que el adaptador usa del SDK) y lanza las excepciones
REALES de `anthropic`, construidas con una respuesta `httpx2` falsa. Sin red.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-01
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import anthropic
import httpx2
import pytest

from applyops.adapters.outbound.redactor_claude import (
    MAX_CARACTERES_OFERTA,
    MAX_TOKENS,
    SISTEMA,
    RedactorClaude,
    RespuestaClaude,
    construir_prompt,
)
from applyops.domain.cv import Idioma, Redaccion, construir_contexto, seleccionar
from applyops.domain.errores import RedaccionNoDisponibleError
from tests.fakes import un_perfil_cv

PETICION = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")


def _respuesta_http(estado: int) -> httpx2.Response:
    return httpx2.Response(estado, request=PETICION)


class ClienteFalso:
    """Imita `anthropic.Anthropic().messages.parse`: devuelve lo dado o lanza lo dado."""

    def __init__(self, resultado: Any = None, error: Exception | None = None) -> None:
        self.llamadas: list[dict[str, Any]] = []
        self._resultado = resultado
        self._error = error
        self.messages = SimpleNamespace(parse=self._parse)

    def _parse(self, **kwargs: Any) -> Any:
        self.llamadas.append(kwargs)
        if self._error is not None:
            raise self._error
        return self._resultado


def _ok(stop_reason: str = "end_turn", parseada: RespuestaClaude | None = None) -> Any:
    if parseada is None:
        parseada = RespuestaClaude(
            resumen="  Un resumen. ", parrafos_carta=[" Uno ", "Dos"], hechos_citados=["a1"]
        )
    return SimpleNamespace(stop_reason=stop_reason, parsed_output=parseada)


def _contexto(idioma: Idioma = Idioma.ES, descripcion: str = "Buscamos Python en remoto."):
    perfil = un_perfil_cv()
    seleccion = seleccionar(perfil, descripcion, ("Python",), idioma)
    return construir_contexto(perfil, seleccion, "Backend Python", "Acme", descripcion)


def _redactar(cliente: ClienteFalso) -> Redaccion:
    return RedactorClaude(cliente, "claude-opus-5-5").redactar(_contexto())


def test_respuesta_valida_se_convierte_en_redaccion_limpia() -> None:
    cliente = ClienteFalso(_ok())
    redactor = RedactorClaude(cliente, "claude-opus-5-5")
    redaccion = redactor.redactar(_contexto())
    assert redactor.modelo == "claude-opus-5-5"
    assert redaccion == Redaccion("Un resumen.", ("Uno", "Dos"), ("a1",))


def test_llama_al_sdk_con_salida_estructurada_y_sin_parametros_que_dan_400() -> None:
    cliente = ClienteFalso(_ok())
    _redactar(cliente)
    (llamada,) = cliente.llamadas
    assert llamada["model"] == "claude-opus-5-5"
    assert llamada["max_tokens"] == MAX_TOKENS == 4000
    assert llamada["output_config"] == {"effort": "medium"}
    assert llamada["output_format"] is RespuestaClaude
    assert llamada["system"] == SISTEMA
    assert llamada["messages"][0]["role"] == "user"
    # Con este modelo dan 400 (o no aplican): no deben viajar.
    assert "temperature" not in llamada
    assert "thinking" not in llamada


def test_el_prompt_no_lleva_email_telefono_ni_enlaces() -> None:
    cliente = ClienteFalso(_ok())
    _redactar(cliente)
    llamada = cliente.llamadas[0]
    enviado = llamada["system"] + llamada["messages"][0]["content"]
    for dato in ("ada@ejemplo.cl", "+56 9 1111 2222", "1111 2222", "github.com", "linkedin"):
        assert dato not in enviado


def test_el_prompt_trae_la_oferta_los_hechos_con_su_id_y_las_reglas() -> None:
    prompt = construir_prompt(_contexto())
    assert "Backend Python" in prompt
    assert "Acme" in prompt
    assert "Buscamos Python en remoto." in prompt
    assert "[a1] Reduje un reporte de 30 min" in prompt
    assert "(Python, FastAPI)" in prompt  # tecnologías del hecho
    assert "hechos_citados" in prompt
    assert "máximo 90 palabras" in prompt
    assert "300 palabras" in prompt
    assert "en español" in prompt


def test_el_prompt_en_ingles_se_escribe_en_ingles_con_los_textos_en_ingles() -> None:
    prompt = construir_prompt(_contexto(Idioma.EN))
    assert "in English" in prompt
    assert "[a1] Cut a report from 30 min" in prompt
    assert "RULES" in prompt


def test_la_descripcion_de_la_oferta_se_recorta() -> None:
    prompt = construir_prompt(_contexto(descripcion="x" * (MAX_CARACTERES_OFERTA + 500)))
    assert "x" * MAX_CARACTERES_OFERTA in prompt
    assert "x" * (MAX_CARACTERES_OFERTA + 1) not in prompt


@pytest.mark.parametrize(
    ("error", "motivo"),
    [
        (anthropic.AuthenticationError("clave", response=_respuesta_http(401), body=None), "401"),
        (anthropic.RateLimitError("límite", response=_respuesta_http(429), body=None), "429"),
        (
            anthropic.InternalServerError("caído", response=_respuesta_http(500), body=None),
            "HTTP 500",
        ),
        (anthropic.BadRequestError("mal", response=_respuesta_http(400), body=None), "HTTP 400"),
        (anthropic.APITimeoutError(request=PETICION), "timeout"),
        (anthropic.APIConnectionError(request=PETICION), "sin conexión"),
        (anthropic.AnthropicError("raro"), "AnthropicError"),
        (ValueError("JSON roto"), "formato"),
    ],
)
def test_los_fallos_del_sdk_se_traducen_a_redaccion_no_disponible(
    error: Exception, motivo: str
) -> None:
    with pytest.raises(RedaccionNoDisponibleError) as capturado:
        _redactar(ClienteFalso(error=error))
    assert motivo in capturado.value.motivo


def test_json_que_no_calza_con_el_esquema_es_redaccion_no_disponible() -> None:
    try:
        RespuestaClaude.model_validate({"resumen": "x"})
    except ValueError as invalido:  # pydantic.ValidationError es un ValueError
        error = invalido
    with pytest.raises(RedaccionNoDisponibleError, match="formato"):
        _redactar(ClienteFalso(error=error))


@pytest.mark.parametrize(
    ("respuesta", "motivo"),
    [
        (_ok(stop_reason="refusal"), "rechazó"),
        (_ok(stop_reason="max_tokens"), "max_tokens"),
        (SimpleNamespace(stop_reason="end_turn", parsed_output=None), "contenido esperado"),
    ],
)
def test_respuestas_inutilizables(respuesta: Any, motivo: str) -> None:
    with pytest.raises(RedaccionNoDisponibleError, match=motivo):
        _redactar(ClienteFalso(respuesta))


def test_el_motivo_no_incluye_la_clave_ni_el_texto_del_error() -> None:
    secreto = "sk-ant-SECRETO"
    error = anthropic.AuthenticationError(secreto, response=_respuesta_http(401), body=None)
    with pytest.raises(RedaccionNoDisponibleError) as capturado:
        _redactar(ClienteFalso(error=error))
    assert secreto not in capturado.value.motivo
