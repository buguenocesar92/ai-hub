"""Tests de las transferencias por SSH: el `~` remoto y los permisos."""

from __future__ import annotations

import subprocess

import pytest

from ai_hub.sync.ssh_sync import SSHSyncEngine

HOSTS = {"hosts": {"xeon-x99": {"role": "remote", "ssh_target": "cesar@xeon-x99"}}}


@pytest.fixture()
def engine():
    return SSHSyncEngine(HOSTS)


def test_el_tilde_remoto_se_expande_en_HOME(engine):
    assert engine._remote_path("~/.config/rclone/rclone.conf") == "$HOME/.config/rclone/rclone.conf"
    assert engine._remote_path("/etc/rclone.conf") == "/etc/rclone.conf"


def test_el_destino_se_pasa_como_argumento_y_no_interpolado(engine, tmp_path, monkeypatch):
    """El guion remoto no puede interpretarse como comando: viaja como argv."""
    origen = tmp_path / "rclone.conf"
    origen.write_text("token", encoding="utf-8")
    captured: dict = {}

    def fake_run(argv, *args, **kwargs):
        captured["argv"] = list(argv)
        return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

    monkeypatch.setattr("ai_hub.sync.ssh_sync.subprocess.run", fake_run)
    engine.copy_file(str(origen), "~/.config/rclone/rclone.conf", "xeon-x99")
    argv = captured["argv"]
    assert argv[:2] == ["ssh", "-o"]
    assert "sh" in argv
    assert argv[-1] == "$HOME/.config/rclone/rclone.conf"
    # la ruta no aparece dentro de un guion de shell
    assert not any("/.config/rclone" in parte for parte in argv[:-1])


def test_el_guion_remoto_usa_umask_y_rename_atomico():
    from ai_hub.sync.ssh_sync import _REMOTE_WRITE_SCRIPT

    assert "umask 077" in _REMOTE_WRITE_SCRIPT
    assert "mktemp" in _REMOTE_WRITE_SCRIPT
    assert "mv -f" in _REMOTE_WRITE_SCRIPT
    assert "chmod 0600" in _REMOTE_WRITE_SCRIPT


def test_un_modo_invalido_se_rechaza(engine, tmp_path):
    origen = tmp_path / "x"
    origen.write_text("d", encoding="utf-8")
    with pytest.raises(ValueError):
        engine.copy_file(str(origen), "/tmp/x", "xeon-x99", mode="rwxrwxrwx")


def test_archivo_inexistente_falla_con_motivo(engine, tmp_path):
    resultado = engine.copy_file(str(tmp_path / "no-existe"), "/tmp/x", "xeon-x99")
    assert resultado["ok"] is False
    assert "no existe" in resultado["error"]


def test_host_desconocido_da_error(engine):
    with pytest.raises(KeyError):
        engine.get_ssh_target("inexistente")
