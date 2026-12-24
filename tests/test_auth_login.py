"""Tests del login por tipo de autenticación.

Ninguna prueba toca el HOME real ni la red: los secretos van a un temporal y
los comandos se interceptan.
"""

from __future__ import annotations

import json
import subprocess

import pytest

from ai_hub import config
from ai_hub.auth import AUTH_TYPES, get_auth_handler, login_tool


@pytest.fixture(autouse=True)
def sandbox(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_HUB_SECRETS_DIR", str(tmp_path / "secrets"))
    monkeypatch.delenv("HEYGEN_API_KEY", raising=False)


@pytest.fixture()
def no_run(monkeypatch):
    """Intercepta subprocess.run y registra los argv."""
    calls: list[list[str]] = []

    def fake_run(argv, *args, **kwargs):
        calls.append(list(argv))
        return subprocess.CompletedProcess(argv, 0, stdout="ok", stderr="")

    monkeypatch.setattr("ai_hub.auth.common.subprocess.run", fake_run)
    return calls


def test_los_cuatro_tipos_estan_registrados():
    assert AUTH_TYPES == ("api_key", "chrome_cookie", "oauth_file", "oauth_http")
    for auth_type in AUTH_TYPES:
        assert get_auth_handler(auth_type) is not None


def test_api_key_guarda_el_secreto_en_600_sin_lo_revelar():
    cfg = {"auth_type": "api_key", "auth_config": {"env_var": "HEYGEN_API_KEY"}}
    result = login_tool("heygen", cfg, prompt_fn=lambda _var: "clave-secreta-1234567890")
    assert result["ok"] is True
    assert result["action"] == "stored"
    path = config.env_file("heygen")
    assert oct(path.stat().st_mode & 0o777) == "0o600"
    assert config.read_secret("heygen", "HEYGEN_API_KEY") == "clave-secreta-1234567890"
    # el valor no aparece en el detalle ni en el JSON del resultado
    assert "clave-secreta-1234567890" not in json.dumps(result)


def test_api_key_sin_prompt_ni_secreto_pide_la_clave():
    cfg = {"auth_type": "api_key", "auth_config": {"env_var": "HEYGEN_API_KEY"}}
    result = login_tool("heygen", cfg)
    assert result["ok"] is False
    assert result["action"] == "missing_key"
    assert "HEYGEN_API_KEY" in result["detail"]


def test_api_key_con_secreto_guardado_no_vuelve_a_preguntar():
    cfg = {"auth_type": "api_key", "auth_config": {"env_var": "HEYGEN_API_KEY"}}
    config.write_secret("heygen", "HEYGEN_API_KEY", "ya-existe")
    asked: list[str] = []

    def prompt(_var):
        asked.append("preguntó")
        return "nueva"

    result = login_tool("heygen", cfg, prompt_fn=prompt)
    assert asked == []
    assert result["ok"] is True
    assert result["action"] == "already_set"


def test_api_key_verifica_con_el_check_cmd(no_run):
    cfg = {"auth_type": "api_key", "auth_config": {"env_var": "HEYGEN_API_KEY", "check_cmd": ["which", "heygen"]}}
    login_tool("heygen", cfg, prompt_fn=lambda _v: "clave")
    assert no_run == [["which", "heygen"]]


def test_chrome_cookie_sin_script_falla_con_motivo():
    cfg = {"auth_type": "chrome_cookie", "auth_config": {}}
    result = login_tool("notebooklm", {"auth_type": "chrome_cookie", "auth_config": {}})
    assert result["ok"] is False
    assert result["action"] == "no_script"


def test_chrome_cookie_ejecuta_el_login_cmd(no_run, tmp_path):
    cfg = {
        "auth_type": "chrome_cookie",
        "auth_config": {"login_cmd": ["nlm", "login", "--manual", "--file", str(tmp_path / "c.txt")]},
    }
    result = login_tool("notebooklm", cfg)
    assert result["ok"] is True
    assert no_run[0][:3] == ["nlm", "login", "--manual"]


def test_oauth_file_sin_login_cmd_falla():
    result = login_tool("rclone", {"auth_type": "oauth_file", "auth_config": {"local_path": "/tmp/x"}})
    assert result["ok"] is False
    assert result["action"] == "no_login_cmd"


def test_oauth_file_rechaza_permisos_abiertos(tmp_path, no_run):
    cred = tmp_path / "rclone.conf"
    cred.write_text("token", encoding="utf-8")
    cred.chmod(0o644)
    cfg = {
        "auth_type": "oauth_file",
        "auth_config": {"local_path": str(cred), "login_cmd": ["rclone", "config", "reconnect", "gdrive_main:"]},
    }
    result = login_tool("rclone", cfg)
    assert result["ok"] is False
    assert "0600" in result["detail"]


def test_oauth_file_acepta_permisos_0600(tmp_path, no_run):
    cred = tmp_path / "rclone.conf"
    cred.write_text("token", encoding="utf-8")
    cred.chmod(0o600)
    cfg = {
        "auth_type": "oauth_file",
        "auth_config": {"local_path": str(cred), "login_cmd": ["rclone", "config", "reconnect", "gdrive_main:"]},
    }
    result = login_tool("rclone", cfg)
    assert result["ok"] is True


def test_oauth_http_sin_login_cmd_falla():
    result = login_tool("canva", {"auth_type": "oauth_http", "auth_config": {}})
    assert result["ok"] is False
    assert result["action"] == "no_login_cmd"


def test_login_tool_con_tipo_desconocido_no_revienta():
    result = login_tool("x", {"auth_type": "magia"})
    assert result["ok"] is False
    assert result["action"] == "unknown_type"


def test_status_no_devuelve_el_secreto():
    config.write_secret("heygen", "HEYGEN_API_KEY", "clave-ultra-secreta")
    info = get_auth_handler("api_key").status("heygen", {"env_var": "HEYGEN_API_KEY"})
    assert "clave-ultra-secreta" not in json.dumps(info)
    assert info["stored"] is True
