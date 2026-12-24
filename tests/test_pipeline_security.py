"""Tests de las acciones con superficie de seguridad: `draft_report` y destinos SSH."""

from __future__ import annotations

import subprocess

import pytest

from ai_hub import pipelines
from ai_hub.sync.ssh_sync import SSHSyncEngine, validate_ssh_target


@pytest.fixture()
def calls(monkeypatch):
    recorded: list[list[str]] = []

    def fake_run(argv, *args, **kwargs):
        recorded.append(list(argv))
        return subprocess.CompletedProcess(argv, 0, stdout="texto generado", stderr="")

    monkeypatch.setattr(pipelines.subprocess, "run", fake_run)
    monkeypatch.setattr(pipelines.shutil, "which", lambda _name: "/usr/bin/" + _name)
    return recorded


TOOLS = {"tools": {"notebooklm": {"check_cmd": ["nlm", "login", "--check"]}}}


def _cfg(steps):
    return {"pipelines": {"demo": {"steps": steps}}}


def test_draft_report_invoca_un_ejecutable_fijo_sin_shell(calls, tmp_path):
    destino = tmp_path / "propuesta.md"
    steps = [{
        "name": "redactar",
        "tool": "notebooklm",
        "action": "draft_report",
        "params": {"prompt": "escribe la propuesta", "out": str(destino)},
    }]
    result = pipelines.run_pipeline("demo", _cfg(steps), TOOLS)
    assert result["steps"][0]["ok"] is True
    assert calls[0][0] == "claude"
    assert calls[0][1] == "-p"
    assert "bash" not in calls[0]
    assert destino.read_text(encoding="utf-8").strip() == "texto generado"


def test_draft_report_rechaza_un_ejecutable_con_ruta_o_bandera(calls, tmp_path):
    steps = [{
        "name": "redactar",
        "tool": "notebooklm",
        "action": "draft_report",
        "params": {"prompt": "x", "out": str(tmp_path / "o.md"), "executable": "/bin/sh -c evil"},
    }]
    result = pipelines.run_pipeline("demo", _cfg(steps), TOOLS)
    assert result["steps"][0]["ok"] is False
    assert "ejecutable no válido" in result["steps"][0]["detail"]
    assert calls == []


def test_la_accion_shell_sigue_disponible_para_config_de_confianza(calls):
    steps = [{"name": "echo", "tool": "notebooklm", "action": "shell", "params": {"command": "echo hola"}}]
    result = pipelines.run_pipeline("demo", _cfg(steps), TOOLS)
    assert result["steps"][0]["ok"] is True
    assert calls[0] == ["bash", "-lc", "echo hola"]


@pytest.mark.parametrize("destino", [
    "usuario@servidor",
    "cesar@xeon-x99",
    "user@10.0.0.5",
    "user@[2001:db8::1]",
])
def test_destinos_ssh_validos(destino):
    assert validate_ssh_target(destino) == destino


@pytest.mark.parametrize("destino", [
    "-oProxyCommand=evil",
    "usuario@-servidor",
    "usuario@servidor con espacio",
    "servidor",
    "usuario@servidor; rm -rf /",
    "",
])
def test_destinos_ssh_invalidos(destino):
    with pytest.raises(ValueError):
        validate_ssh_target(destino)


def test_un_host_con_destino_malicioso_falla_antes_de_conectar():
    engine = SSHSyncEngine({"hosts": {"raro": {"role": "remote", "ssh_target": "-oProxyCommand=evil"}}})
    with pytest.raises(ValueError):
        engine.get_ssh_target("raro")
