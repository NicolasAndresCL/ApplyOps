"""Composition root del hito 3: Claude solo con clave, y la app arranca sin `perfil.yaml`.

`construir_contenedor` arma el grafo real (SQLite en archivo temporal, sin red; en memoria
`crear_motor` falla porque el pool de SQLite no admite `pool_timeout`). Verifica que una clave
vacía —como la deja el `.env.example` y el `docker-compose.yml`— NO crea el cliente de Claude, y
que `SecretStr` no deja la clave en `repr()`.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-01
"""

from __future__ import annotations

from pathlib import Path

import pytest

from applyops.infra.settings import Settings
from applyops.main import construir_contenedor

RAIZ = Path(__file__).resolve().parents[2]


def _settings(tmp_path: Path, **cambios: object) -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        database_url=f"sqlite+pysqlite:///{(tmp_path / 'app.db').as_posix()}",
        perfil_busqueda_path=RAIZ / "perfil" / "busqueda.example.yaml",
        catalogo_servicios_path=RAIZ / "perfil" / "catalogo_servicios.example.yaml",
        perfil_cv_path=tmp_path / "no-existe" / "perfil.yaml",
        **cambios,  # type: ignore[arg-type]
    )


@pytest.mark.parametrize("clave", [None, "", "   "])
def test_sin_clave_utilizable_no_hay_redactor_y_la_app_arranca_sin_perfil(
    tmp_path: Path, clave: str | None
) -> None:
    contenedor, liberar = construir_contenedor(_settings(tmp_path, anthropic_api_key=clave))
    try:
        estado = contenedor.documentos.estado_redactor()
        assert estado.redactor == "plantilla"
        assert estado.modelo is None
        assert estado.perfil_configurado is False  # no hay perfil.yaml: el error sale al generar
        assert estado.problema is not None
        assert "perfil.example.yaml" in estado.problema
    finally:
        liberar()


def test_con_clave_se_crea_el_redactor_con_el_modelo_configurado(tmp_path: Path) -> None:
    contenedor, liberar = construir_contenedor(
        _settings(
            tmp_path,
            anthropic_api_key="sk-ant-de-prueba",
            claude_modelo="claude-modelo-x",
            claude_timeout_segundos=12,
            claude_reintentos=1,
        )
    )
    try:
        estado = contenedor.documentos.estado_redactor()
        assert (estado.redactor, estado.modelo) == ("claude", "claude-modelo-x")
    finally:
        liberar()


def test_la_clave_no_aparece_en_el_repr_de_la_configuracion(tmp_path: Path) -> None:
    ajustes = _settings(tmp_path, anthropic_api_key="sk-ant-SECRETA")
    assert "sk-ant-SECRETA" not in repr(ajustes)
    assert "sk-ant-SECRETA" not in str(ajustes)
    assert ajustes.hay_clave_claude


def test_valores_por_defecto_de_claude(tmp_path: Path) -> None:
    ajustes = _settings(tmp_path)
    assert ajustes.claude_modelo == "claude-opus-5-5"
    assert ajustes.claude_timeout_segundos == 60
    assert ajustes.claude_reintentos == 2
    assert ajustes.anthropic_api_key is None
    assert not ajustes.hay_clave_claude


@pytest.mark.parametrize("cambio", [{"claude_timeout_segundos": 0}, {"claude_reintentos": 6}])
def test_la_configuracion_de_claude_se_valida(tmp_path: Path, cambio: dict[str, float]) -> None:
    with pytest.raises(ValueError, match="claude"):
        _settings(tmp_path, **cambio)
