"""Registro de servidores MCP en los clientes de IA.

Cada cliente tiene su archivo y su formato:
- Claude Code: `claude mcp add` (lo gestiona la CLI).
- Codex: bloque `[mcp_servers.<nombre>]` en `~/.codex/config.toml`.
- Antigravity: clave `mcpServers` en `~/.gemini/antigravity/mcp_config.json`.

En Codex y Antigravity el hub solo escribe dentro de un bloque delimitado por
marcadores: el resto del archivo del usuario se conserva intacto y, antes de
escribir, queda una copia `.bak-<timestamp>`.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

#: Marcadores del bloque que gestiona el hub.
BEGIN_MARKER = "# >>> ai-hub mcp"
END_MARKER = "# <<< ai-hub mcp"


class MCPRegistrar:
    """Estado y registro de los servidores MCP declarados en `tools.yaml`."""

    def __init__(self, tools_cfg: dict):
        self.tools = tools_cfg.get("tools", {})
        # CODEX_HOME lo respeta Codex y lo respeta el doctor: misma ruta para
        # los dos, o el diagnóstico y el registro leen archivos distintos.
        self.codex_config = Path(os.environ.get("CODEX_HOME", "~/.codex")).expanduser() / "config.toml"
        self.antigravity_config = Path("~/.gemini/antigravity/mcp_config.json").expanduser()
        self.claude_config = Path("~/.claude/.config.json").expanduser()

    # ------------------------------------------------------------------ #
    # lectura
    # ------------------------------------------------------------------ #
    def iter_mcps(self):
        """Itera los servidores MCP declarados, sea uno o varios por herramienta."""
        for tool_id, tool in self.tools.items():
            mcp = tool.get("mcp")
            if not mcp:
                continue
            if "name" in mcp:
                yield tool_id, mcp
            else:
                for sub_key, sub_mcp in mcp.items():
                    if isinstance(sub_mcp, dict) and "name" in sub_mcp:
                        yield f"{tool_id}.{sub_key}", sub_mcp

    def status(self) -> list[dict]:
        """Dónde está cada MCP y en qué clientes falta."""
        ag_servers = {}
        if self.antigravity_config.exists():
            try:
                ag_data = json.loads(self.antigravity_config.read_text(encoding="utf-8"))
                ag_servers = ag_data.get("mcpServers", {}) if isinstance(ag_data, dict) else {}
            except (OSError, ValueError):
                ag_servers = {}
        codex_text = self.codex_config.read_text(encoding="utf-8") if self.codex_config.exists() else ""
        claude_servers = {}
        if self.claude_config.exists():
            try:
                claude_data = json.loads(self.claude_config.read_text(encoding="utf-8"))
                claude_servers = claude_data.get("mcpServers", {}) if isinstance(claude_data, dict) else {}
            except (OSError, ValueError):
                claude_servers = {}

        rows = []
        for key, mcp in self.iter_mcps():
            name = mcp["name"]
            targets = list(mcp.get("targets", []))
            in_claude = name in claude_servers
            in_codex = f"[mcp_servers.{name}]" in codex_text or f'"{name}"' in codex_text
            in_ag = name in ag_servers
            rows.append({
                "key": key,
                "mcp_name": name,
                "transport": mcp.get("transport"),
                "targets": targets,
                "claude_cli": bool(shutil.which("claude")),
                "in_claude_json": in_claude,
                "in_codex_toml": in_codex,
                "in_antigravity_json": in_ag,
                "missing_targets": [t for t, ok in (("claude", in_claude), ("codex", in_codex), ("antigravity", in_ag)) if t in targets and not ok],
                "ready": in_claude or in_codex or in_ag,
            })
        return rows

    # ------------------------------------------------------------------ #
    # registro
    # ------------------------------------------------------------------ #
    def _nombres_en_claude(self) -> set[str]:
        """Nombres de MCP ya registrados en la config de Claude."""
        if not self.claude_config.exists():
            return set()
        try:
            data = json.loads(self.claude_config.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return set()
        servers = data.get("mcpServers") if isinstance(data, dict) else None
        return set(servers) if isinstance(servers, dict) else set()

    @staticmethod
    def _nombre_de_comando(cmd: list[str]) -> str:
        """Extrae el nombre del servidor MCP de un comando `claude mcp add`."""
        if "--" in cmd:
            return cmd[cmd.index("--") - 1]
        return cmd[-2]

    def build_claude_commands(self) -> list[list[str]]:
        """Comandos `claude mcp add` para los MCP con target claude."""
        cmds = []
        for _, mcp in self.iter_mcps():
            if "claude" not in mcp.get("targets", []):
                continue
            name = mcp["name"]
            if mcp.get("transport") == "http":
                cmds.append(["claude", "mcp", "add", "--transport", "http", "-s", "user", name, mcp["url"]])
            elif mcp.get("transport") == "stdio":
                cmds.append(["claude", "mcp", "add", "-s", "user", name, "--", mcp["command"], *mcp.get("args", [])])
        return cmds

    def _codex_block(self) -> str:
        """Bloque TOML que el hub escribe en la config de Codex."""
        lines = [BEGIN_MARKER]
        for _, mcp in self.iter_mcps():
            if "codex" not in mcp.get("targets", []):
                continue
            name = mcp["name"]
            lines.append(f"[mcp_servers.{name}]")
            if mcp.get("transport") == "http":
                lines.append(f'url = "{mcp["url"]}"')
            else:
                lines.append(f'command = "{mcp["command"]}"')
                args = mcp.get("args") or []
                if args:
                    lines.append("args = [" + ", ".join(f'"{a}"' for a in args) + "]")
            lines.append("")
        lines.append(END_MARKER)
        return "\n".join(lines) + "\n"

    def _antigravity_payload(self) -> dict:
        """Bloque JSON que el hub escribe en la config de Antigravity."""
        servers: dict[str, dict] = {}
        for _, mcp in self.iter_mcps():
            if "antigravity" not in mcp.get("targets", []):
                continue
            name = mcp["name"]
            if mcp.get("transport") == "http":
                servers[name] = {"url": mcp["url"], "type": "http"}
            else:
                entry: dict[str, Any] = {"command": mcp["command"], "type": "stdio"}
                args = mcp.get("args") or []
                if args:
                    entry["args"] = args
                servers[name] = entry
        return {"mcpServers": servers}

    def _backup(self, path: Path) -> Path | None:
        if not path.exists():
            return None
        stamp = time.strftime("%Y%m%d-%H%M%S")
        backup = path.with_name(f"{path.name}.bak-{stamp}")
        shutil.copy2(path, backup)
        return backup

    def _write_codex(self, dry_run: bool) -> dict:
        block = self._codex_block()
        existing = self.codex_config.read_text(encoding="utf-8") if self.codex_config.exists() else ""
        if BEGIN_MARKER in existing and END_MARKER in existing:
            head = existing.split(BEGIN_MARKER)[0]
            tail = existing.split(END_MARKER, 1)[1]
            updated = f"{head}{block}{tail}"
        else:
            updated = f"{existing.rstrip()}\n\n{block}" if existing.strip() else block
        if dry_run:
            return {"target": "codex", "ok": True, "dry_run": True, "detail": "se escribiría el bloque MCP en config.toml"}
        self.codex_config.parent.mkdir(parents=True, exist_ok=True)
        self._backup(self.codex_config)
        self.codex_config.write_text(updated, encoding="utf-8")
        return {"target": "codex", "ok": True, "detail": f"bloque MCP escrito en {self.codex_config}"}

    def _write_antigravity(self, dry_run: bool) -> dict:
        payload = self._antigravity_payload()
        data: dict[str, Any] = {}
        if self.antigravity_config.exists():
            try:
                loaded = json.loads(self.antigravity_config.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    data = loaded
            except (OSError, ValueError):
                data = {}
        merged = dict(data)
        merged_servers = dict(data.get("mcpServers") or {})
        merged_servers.update(payload["mcpServers"])
        merged["mcpServers"] = merged_servers
        if dry_run:
            return {"target": "antigravity", "ok": True, "dry_run": True, "detail": "se escribirían los MCP en mcp_config.json"}
        self.antigravity_config.parent.mkdir(parents=True, exist_ok=True)
        self._backup(self.antigravity_config)
        self.antigravity_config.write_text(json.dumps(merged, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        return {"target": "antigravity", "ok": True, "detail": f"MCP escritos en {self.antigravity_config}"}

    def sync(self, dry_run: bool = False) -> dict:
        """Registra los MCP declarados en los clientes que los piden."""
        results: list[dict] = []
        ya_registrados = self._nombres_en_claude()
        for cmd in self.build_claude_commands():
            nombre = self._nombre_de_comando(cmd)
            if nombre in ya_registrados:
                results.append({
                    "target": "claude",
                    "cmd": cmd,
                    "ok": True,
                    "detail": "ya registrado en Claude",
                })
                continue
            if dry_run:
                results.append({"target": "claude", "cmd": cmd, "dry_run": True, "ok": True})
            elif not shutil.which("claude"):
                results.append({"target": "claude", "cmd": cmd, "ok": False, "error": "claude CLI no encontrado"})
            else:
                res = subprocess.run(cmd, capture_output=True, text=True)
                results.append({
                    "target": "claude",
                    "cmd": cmd,
                    "ok": res.returncode == 0,
                    "stdout": res.stdout.strip(),
                    "stderr": res.stderr.strip(),
                })

        declared: set[str] = set()
        for _, mcp in self.iter_mcps():
            declared.update(mcp.get("targets") or [])
        if "codex" in declared:
            results.append(self._write_codex(dry_run))
        if "antigravity" in declared:
            results.append(self._write_antigravity(dry_run))

        return {
            "ok": all(r.get("ok", False) for r in results),
            "dry_run": dry_run,
            "claude_actions": results,
            "codex_config_path": str(self.codex_config),
            "antigravity_config_path": str(self.antigravity_config),
        }
