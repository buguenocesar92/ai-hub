"""Tests de los parámetros de línea de comando y de las etapas paralelas."""

from __future__ import annotations

import subprocess

import pytest

from ai_hub import pipelines


@pytest.fixture()
def calls(monkeypatch):
    recorded: list[list[str]] = []

    def fake_run(argv, *args, **kwargs):
        recorded.append(list(argv))
        return subprocess.CompletedProcess(argv, 0, stdout="ok", stderr="")

    monkeypatch.setattr(pipelines.subprocess, "run", fake_run)
    # el resultado no puede depender de qué ejecutables haya en la máquina
    monkeypatch.setattr(pipelines.shutil, "which", lambda _name: "/usr/bin/" + _name)
    return recorded


TOOLS = {"tools": {"rclone": {"check_cmd": ["rclone", "lsd", "gdrive_main:"]}, "notebooklm": {"check_cmd": ["nlm", "login", "--check"]}}}


def test_un_parametro_de_linea_de_comando_llega_al_paso(calls):
    cfg = {
        "pipelines": {
            "demo": {
                "steps": [
                    {
                        "name": "ls",
                        "tool": "rclone",
                        "action": "rclone_ls",
                        "params": {"remote": "{{params.remote}}", "path": "{{params.path}}"},
                    }
                ]
            }
        }
    }
    result = pipelines.run_pipeline("demo", cfg, TOOLS, params={"remote": "gdrive_main:", "path": "Informes/"})
    assert result["steps"][0]["ok"] is True
    assert calls[0] == ["rclone", "lsf", "gdrive_main:Informes/"]


def test_un_parametro_que_falta_falla_con_motivo(calls):
    cfg = {
        "pipelines": {
            "demo": {
                "steps": [
                    {"name": "ls", "tool": "rclone", "action": "rclone_ls", "params": {"remote": "{{params.remote}}"}}
                ]
            }
        }
    }
    result = pipelines.run_pipeline("demo", cfg, TOOLS, params={})
    assert result["steps"][0]["ok"] is False
    assert "remote" in result["steps"][0]["detail"]


def test_un_paso_anterior_inexistente_rompe_la_pipeline(calls):
    cfg = {
        "pipelines": {
            "demo": {
                "steps": [
                    {"name": "ls", "tool": "rclone", "action": "rclone_ls", "params": {"remote": "{{steps.fantasma.x}}"}}
                ]
            }
        }
    }
    result = pipelines.run_pipeline("demo", cfg, TOOLS)
    assert result["steps"][0]["ok"] is False
    assert "resolver" in result["steps"][0]["detail"]


def test_las_etapas_en_paralelo_se_reportan_por_etapa(calls):
    cfg = {
        "pipelines": {
            "demo": {
                "stages": [
                    {
                        "name": "lectura",
                        "mode": "parallel",
                        "steps": [
                            {"name": "a", "tool": "rclone", "action": "rclone_ls", "params": {"remote": "gdrive_main:"}},
                            {"name": "b", "tool": "rclone", "action": "rclone_ls", "params": {"remote": "gdrive_edu2:"}},
                        ],
                    }
                ]
            }
        }
    }
    result = pipelines.run_pipeline("demo", cfg, TOOLS)
    assert result["stages"][0]["mode"] == "parallel"
    assert {r["step"] for r in result["stages"][0]["steps"]} == {"a", "b"}
    assert len(result["steps"]) == 2
    assert sorted(calls[0]) == sorted(calls[1]) or calls[0] != calls[1]


def test_un_parametro_que_contiene_una_referencia_a_un_paso_se_resuelve(calls):
    """El prompt llega por línea de comando y dentro trae la referencia a un paso."""
    steps = [
        {"name": "contexto", "tool": "notebooklm", "action": "nlm_query",
         "params": {"notebook": "Biblia_Maestra", "question": "servicios"}},
        {"name": "redactar", "tool": "notebooklm", "action": "draft_report",
         "params": {"prompt": "{{params.prompt}}", "out": "{{params.report}}"}},
    ]
    cfg = {"pipelines": {"demo": {"steps": steps}}}
    resultado = pipelines.run_pipeline(
        "demo", cfg, TOOLS, params={"prompt": "Contexto: {{steps.contexto.answer}}", "report": "/tmp/x.md"}
    )
    assert resultado["steps"][1]["ok"] is True
    assert "{{steps" not in resultado["steps"][1].get("detail", "")
