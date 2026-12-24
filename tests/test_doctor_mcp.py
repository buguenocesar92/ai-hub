"""Tests del diagnóstico honesto y del registro de MCP."""

from __future__ import annotations

import json

import pytest

from ai_hub import doctor
from ai_hub.mcp.registrar import BEGIN_MARKER, END_MARKER, MCPRegistrar


@pytest.fixture()
def home(tmp_path, monkeypatch):
    """Redirige las rutas de configuración de los clientes MCP."""
    claude = tmp_path / "claude" / ".config.json"
    claude.parent.mkdir(parents=True)
    claude.write_text(json.dumps({"mcpServers": {"canva": {"url": "https://mcp.canva.com/mcp"}}}), encoding="utf-8")
    codex = tmp_path / "codex" / "config.toml"
    codex.parent.mkdir(parents=True)
    codex.write_text('model = "gpt-6.2-sol"\n\n[mcp_servers.gemini]\ncommand = "uv"\n', encoding="utf-8")
    ag = tmp_path / "gemini" / "antigravity" / "mcp_config.json"
    ag.parent.mkdir(parents=True)
    ag.write_text(json.dumps({"mcpServers": {"gemini-notebook-mcp": {"command": "nlm-mcp"}}}), encoding="utf-8")
    monkeypatch.setattr(doctor, "MCP_CLIENTS", {
        "claude": claude,
        "codex": codex,
        "antigravity": ag,
    })
    return tmp_path


TOOLS = {
    "tools": {
        "canva": {
            "name": "Canva",
            "auth_type": "oauth_http",
            "auth_config": {"cli_cmd": "canva", "mcp_url": "https://mcp.canva.com/mcp"},
            "check_cmd": ["canva", "api", "designs", "list", "--lite"],
            "mcp": {"name": "canva", "transport": "http", "url": "https://mcp.canva.com/mcp", "targets": ["claude", "codex"]},
        },
        "rclone": {
            "name": "Drive",
            "auth_type": "oauth_file",
            "auth_config": {"local_path": "~/.config/rclone/rclone.conf"},
            "check_cmd": ["rclone", "lsd", "gdrive_main:"],
        },
    }
}


def test_una_herramienta_con_mcp_registrado_esta_lista_aunque_falte_la_cli(home, monkeypatch):
    monkeypatch.setattr(doctor.shutil, "which", lambda _name: None)
    report = doctor.run_doctor(TOOLS, {"hosts": {}})
    canva = next(r for r in report["tools"] if r["tool"] == "canva")
    assert canva["ready"] is True
    assert canva["channel"] == "mcp"
    assert canva["role"] == "design"


def test_una_herramienta_sin_mcp_sin_cli_no_esta_lista(home, monkeypatch):
    monkeypatch.setattr(doctor.shutil, "which", lambda _name: None)
    report = doctor.run_doctor(TOOLS, {"hosts": {}})
    rclone = next(r for r in report["tools"] if r["tool"] == "rclone")
    assert rclone["ready"] is False
    assert rclone["channel"] == "none"
    assert rclone["role"] == "drive"


def test_el_resumen_cuenta_las_listas(home, monkeypatch):
    monkeypatch.setattr(doctor.shutil, "which", lambda _name: None)
    summary = doctor.run_doctor(TOOLS, {"hosts": {}})["summary"]
    assert summary == {"ready": 1, "not_ready": 1, "total": 2}


def test_mcp_registro_reporta_donde_falta(home):
    registrar = MCPRegistrar(TOOLS)
    registrar.claude_config = home / "claude" / ".config.json"
    registrar.codex_config = home / "codex" / "config.toml"
    registrar.antigravity_config = home / "gemini" / "antigravity" / "mcp_config.json"
    row = registrar.status()[0]
    assert row["in_claude_json"] is True
    assert row["in_codex_toml"] is False
    assert "codex" in row["missing_targets"]


def test_sync_escribe_en_codex_sin_tocar_el_resto(home, monkeypatch):
    # la CLI de Claude no debe ejecutarse de verdad en un test
    monkeypatch.setattr("ai_hub.mcp.registrar.shutil.which", lambda _n: None)
    registrar = MCPRegistrar(TOOLS)
    registrar.codex_config = home / "codex" / "config.toml"
    registrar.antigravity_config = home / "antigravity.json"
    registrar.sync(dry_run=False)
    texto = registrar.codex_config.read_text(encoding="utf-8")
    assert 'model = "gpt-6.2-sol"' in texto
    assert BEGIN_MARKER in texto
    assert "[mcp_servers.canva]" in texto
    assert texto.count(BEGIN_MARKER) == 1


def test_sync_dos_veces_no_duplica_el_bloque(home, monkeypatch):
    monkeypatch.setattr("ai_hub.mcp.registrar.shutil.which", lambda _n: None)
    registrar = MCPRegistrar(TOOLS)
    registrar.codex_config = home / "codex" / "config.toml"
    registrar.antigravity_config = home / "antigravity.json"
    registrar.sync(dry_run=False)
    registrar.sync(dry_run=False)
    texto = registrar.codex_config.read_text(encoding="utf-8")
    assert texto.count(BEGIN_MARKER) == 1
    assert texto.count("[mcp_servers.canva]") == 1


def test_sync_antigravity_conserva_las_otras_claves(home):
    ag = home / "gemini" / "antigravity" / "mcp_config.json"
    datos = json.loads(ag.read_text(encoding="utf-8"))
    datos["otraClave"] = 1
    ag.write_text(json.dumps(datos), encoding="utf-8")
    herramientas = {
        "tools": {
            "notebooklm": {
                "auth_type": "chrome_cookie",
                "mcp": {
                    "name": "gemini-notebook-mcp",
                    "transport": "stdio",
                    "command": "nlm-mcp",
                    "targets": ["antigravity"],
                },
            }
        }
    }
    registrar = MCPRegistrar(herramientas)
    registrar.codex_config = home / "codex" / "config.toml"
    registrar.antigravity_config = ag
    registrar.sync(dry_run=False)
    nuevos = json.loads(ag.read_text(encoding="utf-8"))
    assert nuevos["otraClave"] == 1
    assert "gemini-notebook-mcp" in nuevos["mcpServers"]


def test_sync_en_dry_run_no_escribe(home):
    registrar = MCPRegistrar(TOOLS)
    registrar.codex_config = home / "codex" / "config.toml"
    registrar.antigravity_config = home / "antigravity.json"
    antes = registrar.codex_config.read_text(encoding="utf-8")
    registrar.sync(dry_run=True)
    assert registrar.codex_config.read_text(encoding="utf-8") == antes
    assert not (home / "antigravity.json").exists()


def test_sync_deja_copia_de_seguridad(home):
    registrar = MCPRegistrar(TOOLS)
    registrar.codex_config = home / "codex" / "config.toml"
    registrar.antigravity_config = home / "antigravity.json"
    registrar.sync(dry_run=False)
    backups = list((home / "codex").glob("config.toml.bak-*"))
    assert backups
