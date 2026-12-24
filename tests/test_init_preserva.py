"""Tests de lo que `init` NO debe romper.

Reinstalar una herramienta no puede borrar sus bloques `mcp:`, `remotes:` ni
`known_notebooks:`: el catálogo no los conoce.
"""

from __future__ import annotations

import pytest

from ai_hub import config, init as init_mod, tools as tools_mod


@pytest.fixture()
def sandbox(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CONFIG_DIR", tmp_path / "config")
    (tmp_path / "config").mkdir()
    monkeypatch.setattr(config, "ROOT_DIR", tmp_path)
    return tmp_path


def test_apply_init_conserva_el_bloque_mcp_de_una_entrada_preexistente(sandbox):
    config.save_yaml("tools.yaml", {"tools": {"canva": {
        "name": "Canva",
        "auth_type": "oauth_http",
        "check_cmd": ["canva", "api", "designs", "list", "--lite"],
        "mcp": {"name": "canva", "transport": "http", "url": "https://mcp.canva.com/mcp", "targets": ["claude"]},
        "remotes": ["gdrive_main:"],
    }}})
    plan = init_mod.plan_init(interactive=False, ask=None, selected_tools=["canva"])
    resultado = init_mod.apply_init(plan)
    assert resultado["ok"] is True
    guardada = config.load_yaml("tools.yaml")["tools"]["canva"]
    assert guardada["mcp"]["url"] == "https://mcp.canva.com/mcp"
    assert guardada["remotes"] == ["gdrive_main:"]


def test_apply_init_no_borra_los_mcp_de_las_otras_herramientas(sandbox):
    config.save_yaml("tools.yaml", {"tools": {"heygen": {
        "name": "HeyGen",
        "auth_type": "api_key",
        "mcp": {"name": "heygen", "transport": "http", "url": "https://mcp.heygen.com/mcp/v1/", "targets": ["claude"]},
    }}})
    plan = init_mod.plan_init(interactive=False, ask=None, selected_tools=["canva"])
    init_mod.apply_init(plan)
    herramientas = config.load_yaml("tools.yaml")["tools"]
    assert "heygen" in herramientas
    assert herramientas["heygen"]["mcp"]["url"] == "https://mcp.heygen.com/mcp/v1/"


def test_merge_tool_config_da_prioridad_a_lo_declarado():
    existente = {"name": "Canva", "mcp": {"name": "canva", "url": "https://x"}}
    catalogo = {"name": "Canva CLI", "auth_type": "oauth_http", "check_cmd": ["canva"]}
    fusionado = tools_mod.merge_tool_config(existente, catalogo)
    assert fusionado["mcp"] == {"name": "canva", "url": "https://x"}
    assert fusionado["check_cmd"] == ["canva"]
    assert fusionado["auth_type"] == "oauth_http"


def test_detect_binaries_no_cree_que_which_es_la_herramienta(monkeypatch):
    # solo `which` existe en el PATH: preguntar por él daría un falso positivo
    monkeypatch.setattr(init_mod.shutil, "which", lambda n: "/usr/bin/which" if n == "which" else None)
    encontrados = init_mod.detect_binaries({"falso": {"check_cmd": ["which", "herramienta-inexistente"]}})
    assert encontrados == {"falso": False}


def test_binario_de_check_cmd_desenreda_which():
    from ai_hub.doctor import binario_de_check_cmd

    assert binario_de_check_cmd(["which", "heygen"]) == "heygen"
    assert binario_de_check_cmd(["canva", "api"]) == "canva"
    assert binario_de_check_cmd([]) is None
