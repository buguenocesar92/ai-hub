"""Tests del motor de pipelines.

Ninguna prueba ejecuta un comando de verdad: `subprocess.run` se intercepta
dentro del módulo para capturar el argv.
"""

from __future__ import annotations

import subprocess

import pytest

from ai_hub import pipelines


@pytest.fixture()
def calls(monkeypatch):
    """Captura los argv ejecutados y simula una salida exitosa."""
    recorded: list[list[str]] = []

    def fake_run(argv, *args, **kwargs):
        recorded.append(list(argv))
        return subprocess.CompletedProcess(argv, 0, stdout="ok", stderr="")

    monkeypatch.setattr(pipelines.subprocess, "run", fake_run)
    return recorded


TOOLS = {
    "tools": {
        "rclone": {"check_cmd": ["rclone", "lsd", "gdrive_main:"]},
        "notebooklm": {"check_cmd": ["nlm", "login", "--check"]},
        "heygen": {"check_cmd": ["which", "heygen"]},
    }
}


def _cfg(steps):
    return {"pipelines": {"demo": {"description": "demo", "steps": steps}}}


def test_accion_desconocida_no_revienta(calls):
    result = pipelines.run_pipeline("demo", _cfg([{"name": "x", "tool": "rclone", "action": "inventada"}]), TOOLS)
    assert result["steps"][0]["ok"] is False
    assert "acción desconocida" in result["steps"][0]["detail"]


def test_herramienta_no_declarada_no_revienta(calls):
    result = pipelines.run_pipeline("demo", _cfg([{"name": "x", "tool": "fantasma", "action": "check"}]), TOOLS)
    assert result["steps"][0]["ok"] is False
    assert "fantasma" in result["steps"][0]["detail"]


def test_dry_run_no_ejecuta_nada(calls):
    steps = [{"name": "x", "tool": "rclone", "action": "check"}]
    result = pipelines.run_pipeline("demo", _cfg(steps), TOOLS, dry_run=True)
    assert calls == []
    assert result["steps"][0]["ok"] is True
    assert result["steps"][0]["cmd"] == ["rclone", "lsd", "gdrive_main:"]


def test_check_ok_y_fallo(calls, monkeypatch):
    steps = [{"name": "x", "tool": "rclone", "action": "check"}]
    assert pipelines.run_pipeline("demo", _cfg(steps), TOOLS)["steps"][0]["ok"] is True

    def failing(argv, *args, **kwargs):
        return subprocess.CompletedProcess(argv, 1, stdout="", stderr="no funciona")

    monkeypatch.setattr(pipelines.subprocess, "run", failing)
    result = pipelines.run_pipeline("demo", _cfg(steps), TOOLS)
    assert result["steps"][0]["ok"] is False
    assert "no funciona" in result["steps"][0]["detail"]


def test_interpolacion_desde_un_paso_anterior(calls):
    steps = [
        {"name": "ls", "tool": "rclone", "action": "rclone_ls", "params": {"remote": "gdrive_main:"}},
        {"name": "copia", "tool": "rclone", "action": "rclone_copy", "params": {"src": "{{steps.ls.entries}}", "dst": "/tmp/x"}},
    ]
    result = pipelines.run_pipeline("demo", _cfg(steps), TOOLS)
    # la interpolación de una lista no produce una ruta: el paso debe fallar
    assert result["steps"][1]["ok"] is False


def test_interpolacion_no_resoluble_falla(calls):
    steps = [{"name": "x", "tool": "rclone", "action": "rclone_copy", "params": {"src": "{{steps.fantasma.x}}", "dst": "/tmp/x"}}]
    result = pipelines.run_pipeline("demo", _cfg(steps), TOOLS)
    assert result["steps"][0]["ok"] is False
    assert "resolver" in result["steps"][0]["detail"]


def test_una_excepcion_en_un_paso_no_aborta_el_siguiente(calls, monkeypatch):
    def boom(argv, *args, **kwargs):
        raise OSError("se rompió")

    monkeypatch.setattr(pipelines.subprocess, "run", boom)
    steps = [
        {"name": "a", "tool": "rclone", "action": "check"},
        {"name": "b", "tool": "notebooklm", "action": "check"},
    ]
    result = pipelines.run_pipeline("demo", _cfg(steps), TOOLS)
    assert len(result["steps"]) == 2
    assert result["steps"][0]["ok"] is False
    assert "OSError" in result["steps"][0]["detail"]


def test_only_deja_el_resto_como_omitido(calls):
    steps = [
        {"name": "a", "tool": "rclone", "action": "check"},
        {"name": "b", "tool": "notebooklm", "action": "check"},
    ]
    result = pipelines.run_pipeline("demo", _cfg(steps), TOOLS, only=["b"])
    assert result["steps"][0]["skipped"] is True
    assert result["steps"][1]["skipped"] is False
    assert result["steps"][1]["ok"] is True


def test_registro_de_acciones():
    esperadas = {
        "check", "doctor", "rclone_ls", "rclone_copy", "rclone_move",
        "nlm_source_add", "nlm_query", "nlm_sync", "canva_export", "heygen_video", "shell",
    }
    assert esperadas <= set(pipelines.STEP_HANDLERS)


def test_nlm_source_add_usa_la_sintaxis_real(calls):
    steps = [{"name": "s", "tool": "notebooklm", "action": "nlm_source_add", "params": {"notebook": "Biblia_Maestra", "url": "https://x/y.pdf"}}]
    pipelines.run_pipeline("demo", _cfg(steps), TOOLS)
    assert calls[0] == ["nlm", "source", "add", "Biblia_Maestra", "--url", "https://x/y.pdf"]


def test_nlm_query_usa_la_sintaxis_real(calls):
    steps = [{"name": "q", "tool": "notebooklm", "action": "nlm_query", "params": {"notebook": "Biblia_Maestra", "question": "¿Qué es?"}}]
    pipelines.run_pipeline("demo", _cfg(steps), TOOLS)
    assert calls[0][:4] == ["nlm", "query", "notebook", "Biblia_Maestra"]


def test_rclone_copy_monta_el_argv(calls):
    steps = [{"name": "c", "tool": "rclone", "action": "rclone_copy", "params": {"src": "gdrive_main:a", "dst": "gdrive_main:b", "include": ["*.pdf"]}}]
    pipelines.run_pipeline("demo", _cfg(steps), TOOLS)
    assert calls[0] == ["rclone", "copy", "gdrive_main:a", "gdrive_main:b", "--include", "*.pdf"]


def test_faltan_parametros_fallan_con_motivo(calls):
    steps = [{"name": "c", "tool": "rclone", "action": "rclone_copy", "params": {"src": "gdrive_main:a"}}]
    result = pipelines.run_pipeline("demo", _cfg(steps), TOOLS)
    assert result["steps"][0]["ok"] is False
    assert "dst" in result["steps"][0]["detail"]


def test_pipeline_inexistente_lista_los_disponibles():
    with pytest.raises(KeyError) as exc:
        pipelines.run_pipeline("no-existe", _cfg([]), TOOLS)
    assert "no-existe" in str(exc.value)
    assert "demo" in str(exc.value)
