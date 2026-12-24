"""Tests de las acciones con superficie de seguridad: `draft_report` y destinos SSH."""

from __future__ import annotations

import subprocess

import pytest

from ai_hub import pipelines
from ai_hub.sync.ssh_sync import SSHSyncEngine, validate_ssh_target


@pytest.fixture()
def calls(monkeypatch):
    recorded: list[dict] = []

    def fake_run(argv, *args, **kwargs):
        recorded.append({"argv": list(argv), "stdin": kwargs.get("input")})
        return subprocess.CompletedProcess(argv, 0, stdout="texto generado", stderr="")

    monkeypatch.setattr(pipelines.subprocess, "run", fake_run)
    monkeypatch.setattr(pipelines.shutil, "which", lambda _name: "/usr/bin/" + _name)
    return recorded


TOOLS = {"tools": {"notebooklm": {"check_cmd": ["nlm", "login", "--check"]}}}


def _cfg(steps):
    return {"pipelines": {"demo": {"steps": steps}}}


def test_draft_report_invoca_un_ejecutable_de_lista_blanca_sin_shell(calls, tmp_path):
    destino = tmp_path / "propuesta.md"
    steps = [{
        "name": "redactar",
        "tool": "notebooklm",
        "action": "draft_report",
        "params": {"prompt": "escribe la propuesta", "out": str(destino)},
    }]
    result = pipelines.run_pipeline("demo", _cfg(steps), TOOLS)
    assert result["steps"][0]["ok"] is True
    assert calls[0]["argv"] == ["claude", "-p"]
    assert "bash" not in calls[0]["argv"]
    # el prompt viaja por stdin, no por argv ni por el informe del paso
    assert calls[0]["stdin"] == "escribe la propuesta"
    assert "escribe la propuesta" not in str(result)
    assert destino.read_text(encoding="utf-8").strip() == "texto generado"


def test_draft_report_rechaza_un_ejecutable_fuera_de_la_lista(calls, tmp_path):
    steps = [{
        "name": "redactar",
        "tool": "notebooklm",
        "action": "draft_report",
        "params": {"prompt": "x", "out": str(tmp_path / "o.md"), "executable": "sh"},
    }]
    result = pipelines.run_pipeline("demo", _cfg(steps), TOOLS)
    assert result["steps"][0]["ok"] is False
    assert "no permitido" in result["steps"][0]["detail"]
    assert calls == []


def test_draft_report_rechaza_una_salida_fuera_del_perimetro(calls, tmp_path):
    fuera = "/etc/ai-hub-no-deberia-existir.md"
    steps = [{
        "name": "redactar",
        "tool": "notebooklm",
        "action": "draft_report",
        "params": {"prompt": "x", "out": fuera},
    }]
    result = pipelines.run_pipeline("demo", _cfg(steps), TOOLS)
    assert result["steps"][0]["ok"] is False
    assert "fuera de los directorios permitidos" in result["steps"][0]["detail"]


def test_la_accion_shell_sigue_disponible_para_config_de_confianza(calls):
    steps = [{"name": "echo", "tool": "notebooklm", "action": "shell", "params": {"command": "echo hola"}}]
    result = pipelines.run_pipeline("demo", _cfg(steps), TOOLS)
    assert result["steps"][0]["ok"] is True
    assert calls[0]["argv"] == ["bash", "-lc", "echo hola"]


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
