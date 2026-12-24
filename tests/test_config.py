"""Tests de la capa de configuración: escritura atómica y upsert sin perder claves."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
import yaml

from ai_hub import config as cfg


@pytest.fixture()
def sandbox(tmp_path, monkeypatch):
    """Redirige `CONFIG_DIR` y las credenciales a un temporal."""
    monkeypatch.setattr(cfg, "CONFIG_DIR", tmp_path / "config")
    (tmp_path / "config").mkdir()
    monkeypatch.setattr(cfg, "ROOT_DIR", tmp_path)
    monkeypatch.setenv("AI_HUB_SECRETS_DIR", str(tmp_path / "secrets"))
    return tmp_path


def test_save_yaml_escribe_y_vuelve_a_leer(sandbox):
    cfg.save_yaml("tools.yaml", {"tools": {"a": {"name": "A"}}})
    assert cfg.load_yaml("tools.yaml") == {"tools": {"a": {"name": "A"}}}


def test_save_yaml_es_atomico_y_no_deja_temporales(sandbox):
    cfg.save_yaml("tools.yaml", {"tools": {}})
    leftovers = [p.name for p in (sandbox / "config").iterdir() if p.name != "tools.yaml"]
    assert leftovers == []


def test_save_yaml_conserva_unicode(sandbox):
    cfg.save_yaml("tools.yaml", {"tools": {"x": {"name": "Ñandú — CAS Graneros"}}})
    assert "Ñandú — CAS Graneros" in (sandbox / "config" / "tools.yaml").read_text(encoding="utf-8")


def test_upsert_entry_no_pisa_las_entradas_ajenas(sandbox):
    cfg.save_yaml("tools.yaml", {"tools": {"rclone": {"name": "rclone"}, "nlm": {"name": "nlm"}}})
    cfg.upsert_entry("tools.yaml", "tools", "canva", {"name": "canva"})
    data = cfg.load_yaml("tools.yaml")
    assert set(data["tools"]) == {"rclone", "nlm", "canva"}
    assert data["tools"]["rclone"]["name"] == "rclone"


def test_upsert_entry_actualiza_sin_duplicar(sandbox):
    cfg.save_yaml("tools.yaml", {"tools": {"canva": {"name": "viejo"}}})
    cfg.upsert_entry("tools.yaml", "tools", "canva", {"name": "nuevo"})
    data = cfg.load_yaml("tools.yaml")
    assert data["tools"]["canva"]["name"] == "nuevo"
    assert len(data["tools"]) == 1


def test_remove_entry(sandbox):
    cfg.save_yaml("tools.yaml", {"tools": {"a": {}, "b": {}}})
    existed, _ = cfg.remove_entry("tools.yaml", "tools", "a")
    assert existed is True
    assert set(cfg.load_yaml("tools.yaml")["tools"]) == {"b"}
    existed, _ = cfg.remove_entry("tools.yaml", "tools", "a")
    assert existed is False


def test_yaml_invalido_falla_con_mensaje_claro(sandbox):
    (sandbox / "config" / "tools.yaml").write_text("tools: [sin cerrar\n", encoding="utf-8")
    with pytest.raises(yaml.YAMLError):
        cfg.load_yaml("tools.yaml")


def test_secrets_dir_queda_en_700(sandbox):
    d = cfg.secrets_dir()
    assert oct(d.stat().st_mode & 0o777) == "0o700"


def test_write_secret_guarda_en_600_y_no_lo_devuelve(sandbox):
    path = cfg.write_secret("heygen", "HEYGEN_API_KEY", "secreto-de-prueba")
    assert oct(path.stat().st_mode & 0o777) == "0o600"
    assert cfg.secret_is_set("heygen", "HEYGEN_API_KEY") is True
    assert cfg.read_secret("heygen", "HEYGEN_API_KEY") == "secreto-de-prueba"
    # el valor no se filtra por la config del repo
    assert "secreto-de-prueba" not in (sandbox / "config" / "tools.yaml").read_text(encoding="utf-8") \
        if (sandbox / "config" / "tools.yaml").exists() else True


def test_write_secret_reemplaza_el_valor_anterior(sandbox):
    cfg.write_secret("heygen", "HEYGEN_API_KEY", "viejo")
    cfg.write_secret("heygen", "HEYGEN_API_KEY", "nuevo")
    assert cfg.read_secret("heygen", "HEYGEN_API_KEY") == "nuevo"
    assert len(cfg.env_file("heygen").read_text(encoding="utf-8").strip().splitlines()) == 1
