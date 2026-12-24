"""Tests del alta dinámica de herramientas (`ai-hub add`)."""

from __future__ import annotations

import pytest

from ai_hub import config
from ai_hub import tools as tools_mod


@pytest.fixture()
def sandbox(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CONFIG_DIR", tmp_path / "config")
    (tmp_path / "config").mkdir()
    return tmp_path


def test_add_registra_una_herramienta_nueva(sandbox):
    cfg = {"name": "Nueva", "auth_type": "api_key", "check_cmd": ["which", "nuevacli"]}
    result = tools_mod.add_tool("nueva", cfg)
    assert result["ok"] is True
    assert result["action"] == "added"
    assert "nueva" in tools_mod.list_tools()


def test_add_no_pisa_una_herramienta_existente(sandbox):
    tools_mod.add_tool("nueva", {"name": "Original", "auth_type": "api_key"})
    result = tools_mod.add_tool("nueva", {"name": "Otro", "auth_type": "api_key"})
    assert result["ok"] is False
    assert result["action"] == "exists"
    assert tools_mod.list_tools()["nueva"]["name"] == "Original"


def test_add_con_force_reemplaza(sandbox):
    tools_mod.add_tool("nueva", {"name": "Original", "auth_type": "api_key"})
    result = tools_mod.add_tool("nueva", {"name": "Otro", "auth_type": "api_key"}, force=True)
    assert result["ok"] is True
    assert tools_mod.list_tools()["nueva"]["name"] == "Otro"


def test_add_rechaza_un_auth_type_invalido(sandbox):
    result = tools_mod.add_tool("nueva", {"name": "X", "auth_type": "magia"})
    assert result["ok"] is False
    assert result["action"] == "invalid"
    assert tools_mod.list_tools() == {}


def test_add_rechaza_un_mcp_sin_url(sandbox):
    cfg = {"name": "X", "auth_type": "oauth_http", "mcp": {"name": "m", "transport": "http", "targets": ["claude"]}}
    result = tools_mod.add_tool("nueva", cfg)
    assert result["ok"] is False
    assert any("url" in e for e in result["errors"])


def test_add_rechaza_un_target_desconocido(sandbox):
    cfg = {
        "name": "X",
        "auth_type": "oauth_http",
        "mcp": {"name": "m", "transport": "http", "url": "https://x/mcp", "targets": ["emacs"]},
    }
    result = tools_mod.add_tool("nueva", cfg)
    assert result["ok"] is False
    assert any("emacs" in e for e in result["errors"])


def test_add_en_dry_run_no_escribe(sandbox):
    result = tools_mod.add_tool("nueva", {"name": "X", "auth_type": "api_key"}, dry_run=True)
    assert result["ok"] is True
    assert result["dry_run"] is True
    assert tools_mod.list_tools() == {}


def test_add_no_pisa_las_entradas_ajenas(sandbox):
    tools_mod.add_tool("rclone", {"name": "R", "auth_type": "oauth_file"})
    tools_mod.add_tool("nueva", {"name": "X", "auth_type": "api_key"})
    assert set(tools_mod.list_tools()) == {"rclone", "nueva"}


def test_remove_borra_y_avisa_si_no_existe(sandbox):
    tools_mod.add_tool("nueva", {"name": "X", "auth_type": "api_key"})
    assert tools_mod.remove_tool("nueva")["ok"] is True
    assert tools_mod.remove_tool("nueva")["action"] == "missing"


def test_el_catalogo_tiene_las_cinco_herramientas():
    assert set(tools_mod.CATALOG) == {"rclone", "notebooklm", "gemini_web", "canva", "heygen"}
    for tool_id, cfg in tools_mod.CATALOG.items():
        assert cfg["auth_type"] in tools_mod.AUTH_TYPES
        assert tools_mod.validate_tool(tool_id, cfg) == []


def test_tool_from_catalog_no_muta_el_catalogo():
    cfg = tools_mod.tool_from_catalog("heygen")
    cfg["auth_config"]["env_var"] = "OTRA"
    assert tools_mod.CATALOG["heygen"]["auth_config"]["env_var"] == "HEYGEN_API_KEY"
