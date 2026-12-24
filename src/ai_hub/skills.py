"""Sincronización de skills entre el repo y los directorios de destino.

El repo es la fuente de verdad (`skills/<nombre>/SKILL.md`); `~/.claude/skills`
es una copia instalada que se puede regenerar. El drift se detecta por hash: si
el destino difiere, se avisa y no se pisa sin `--force`.
"""

from __future__ import annotations

import hashlib
import shutil
from pathlib import Path
from typing import Any

from ai_hub import config

#: Destino por defecto de las skills de Claude Code.
DEFAULT_DEST = Path("~/.claude/skills").expanduser()


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def skill_sources(root: Path | None = None) -> list[Path]:
    """Archivos `SKILL.md` del repo, ordenados por nombre de skill."""
    base = root or config.SKILLS_DIR
    if not base.exists():
        return []
    return sorted(base.glob("*/SKILL.md"))


def skill_name(path: Path) -> str:
    return path.parent.name


def skill_targets(dest: Path | None = None) -> Path:
    return dest or DEFAULT_DEST


def sync_skills(dest: Path | None = None, *, dry_run: bool = False, force: bool = False) -> dict[str, Any]:
    """Copia las skills del repo al destino y reporta el drift."""
    target_root = skill_targets(dest)
    results: list[dict[str, Any]] = []
    installed = updated = unchanged = 0

    for source in skill_sources():
        name = skill_name(source)
        target = target_root / name / "SKILL.md"
        src_hash = _sha256(source)
        if not target.exists():
            state = "new"
        elif _sha256(target) == src_hash:
            state = "same"
        else:
            state = "drift"

        if state == "same":
            unchanged += 1
            results.append({"skill": name, "state": state, "ok": True, "target": str(target)})
            continue

        if dry_run:
            results.append({
                "skill": name,
                "state": state,
                "ok": True,
                "dry_run": True,
                "target": str(target),
                "detail": "se instalaría" if state == "new" else "se actualizaría",
            })
            continue

        if state == "drift" and not force:
            results.append({
                "skill": name,
                "state": state,
                "ok": False,
                "target": str(target),
                "detail": "el destino difiere del repo: usa --force para reemplazarlo",
            })
            continue

        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        if state == "new":
            installed += 1
        else:
            updated += 1
        results.append({"skill": name, "state": state, "ok": True, "target": str(target)})

    return {
        "ok": all(r["ok"] for r in results),
        "dry_run": dry_run,
        "source": str(config.SKILLS_DIR),
        "dest": str(target_root),
        "installed": installed,
        "updated": updated,
        "unchanged": unchanged,
        "skills": results,
    }


def skill_status(dest: Path | None = None) -> list[dict[str, Any]]:
    """Estado de cada skill del repo frente al destino (sin escribir)."""
    target_root = skill_targets(dest)
    rows = []
    for source in skill_sources():
        name = skill_name(source)
        target = target_root / name / "SKILL.md"
        if not target.exists():
            state = "new"
        elif _sha256(target) == _sha256(source):
            state = "same"
        else:
            state = "drift"
        rows.append({"skill": name, "state": state, "source": str(source), "target": str(target)})
    return rows
