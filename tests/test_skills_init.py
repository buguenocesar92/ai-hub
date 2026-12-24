"""Tests de la sincronización de skills y del asistente `init`."""

from __future__ import annotations

import pytest

from ai_hub import config, init as init_mod, skills as skills_mod


@pytest.fixture()
def repo(tmp_path, monkeypatch):
    """Repo mínimo con una skill y un config."""
    skills = tmp_path / "skills"
    (skills / "max").mkdir(parents=True)
    (skills / "max" / "SKILL.md").write_text("---\nname: max\n---\n\n# max\n", encoding="utf-8")
    monkeypatch.setattr(config, "SKILLS_DIR", skills)
    monkeypatch.setattr(config, "CONFIG_DIR", tmp_path / "config")
    (tmp_path / "config").mkdir()
    return tmp_path


def test_sync_instala_la_skill(repo, tmp_path):
    dest = tmp_path / "dest"
    result = skills_mod.sync_skills(dest)
    assert result["ok"] is True
    assert result["installed"] == 1
    assert (dest / "max" / "SKILL.md").read_text(encoding="utf-8").startswith("---")


def test_sync_es_idempotente(repo, tmp_path):
    dest = tmp_path / "dest"
    skills_mod.sync_skills(dest)
    second = skills_mod.sync_skills(dest)
    assert second["installed"] == 0
    assert second["unchanged"] == 1


def test_sync_no_pisa_un_destino_modificado_sin_force(repo, tmp_path):
    dest = tmp_path / "dest"
    skills_mod.sync_skills(dest)
    (dest / "max" / "SKILL.md").write_text("editado a mano", encoding="utf-8")
    result = skills_mod.sync_skills(dest)
    assert result["ok"] is False
    assert (dest / "max" / "SKILL.md").read_text(encoding="utf-8") == "editado a mano"


def test_sync_con_force_reemplaza(repo, tmp_path):
    dest = tmp_path / "dest"
    skills_mod.sync_skills(dest)
    (dest / "max" / "SKILL.md").write_text("editado a mano", encoding="utf-8")
    result = skills_mod.sync_skills(dest, force=True)
    assert result["ok"] is True
    assert result["updated"] == 1
    assert "max" in (dest / "max" / "SKILL.md").read_text(encoding="utf-8")


def test_sync_en_dry_run_no_escribe(repo, tmp_path):
    dest = tmp_path / "dest"
    result = skills_mod.sync_skills(dest, dry_run=True)
    assert result["dry_run"] is True
    assert not dest.exists()


def test_status_detecta_el_drift(repo, tmp_path):
    dest = tmp_path / "dest"
    assert skills_mod.skill_status(dest)[0]["state"] == "new"
    skills_mod.sync_skills(dest)
    assert skills_mod.skill_status(dest)[0]["state"] == "same"
    (dest / "max" / "SKILL.md").write_text("otro", encoding="utf-8")
    assert skills_mod.skill_status(dest)[0]["state"] == "drift"


def test_init_detecta_los_binarios_ausentes(repo):
    found = init_mod.detect_binaries({"falso": {"check_cmd": ["binario-que-no-existe"]}})
    assert found == {"falso": False}


def test_init_pregunta_el_host_y_las_herramientas(repo):
    # el asistente pregunta: host, herramientas y el tipo de auth de cada una
    respuestas = iter(["xeon-x99", ["canva", "heygen"], "oauth_http", "api_key"])
    plan = init_mod.plan_init(ask=lambda _q, default=None, choices=None: next(respuestas))
    assert plan["host"] == "xeon-x99"
    assert plan["tools"] == ["canva", "heygen"]
    assert [c["tool"] for c in plan["changes"]] == ["canva", "heygen"]


def test_init_no_interactivo_usa_el_catalogo_completo(repo):
    plan = init_mod.plan_init(interactive=False, ask=None)
    assert set(plan["tools"]) == set(init_mod.tools_mod.CATALOG)


def test_init_aplica_los_cambios_al_config(repo):
    plan = init_mod.plan_init(interactive=False, ask=None, selected_tools=["heygen"])
    applied = init_mod.apply_init(plan)
    assert applied["ok"] is True
    assert "heygen" in applied["written"]
    assert "heygen" in repo.joinpath("config", "tools.yaml").read_text(encoding="utf-8")


def test_init_en_dry_run_no_escribe(repo):
    plan = init_mod.plan_init(interactive=False, ask=None, selected_tools=["heygen"])
    applied = init_mod.apply_init(plan, dry_run=True)
    assert applied["dry_run"] is True
    assert not repo.joinpath("config", "tools.yaml").exists()
