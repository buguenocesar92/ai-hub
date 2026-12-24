from pathlib import Path
import json
import shutil
import subprocess


class MCPRegistrar:
    def __init__(self, tools_cfg: dict):
        self.tools = tools_cfg.get("tools", {})
        self.codex_config = Path("~/.codex/config.toml").expanduser()
        self.antigravity_config = Path("~/.gemini/antigravity/mcp_config.json").expanduser()

    def iter_mcps(self):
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
        ag_servers = {}
        if self.antigravity_config.exists():
            try:
                ag_data = json.loads(self.antigravity_config.read_text(encoding="utf-8"))
                ag_servers = ag_data.get("mcpServers", {}) if isinstance(ag_data, dict) else {}
            except Exception:
                pass
        codex_text = self.codex_config.read_text(encoding="utf-8") if self.codex_config.exists() else ""

        rows = []
        for key, mcp in self.iter_mcps():
            name = mcp["name"]
            rows.append({
                "key": key,
                "mcp_name": name,
                "transport": mcp.get("transport"),
                "targets": mcp.get("targets", []),
                "claude_cli": bool(shutil.which("claude")),
                "in_codex_toml": f"[mcp_servers.{name}]" in codex_text or f'"{name}"' in codex_text,
                "in_antigravity_json": name in ag_servers,
            })
        return rows

    def build_claude_commands(self) -> list[list[str]]:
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

    def sync(self, dry_run: bool = False) -> dict:
        results = []
        for cmd in self.build_claude_commands():
            if dry_run:
                results.append({"cmd": cmd, "dry_run": True, "ok": True})
            elif not shutil.which("claude"):
                results.append({"cmd": cmd, "dry_run": False, "ok": False, "error": "claude CLI no encontrado"})
            else:
                res = subprocess.run(cmd, capture_output=True, text=True)
                results.append({"cmd": cmd, "dry_run": False, "ok": res.returncode == 0, "stdout": res.stdout.strip(), "stderr": res.stderr.strip()})
        return {
            "claude_actions": results,
            "codex_config_path": str(self.codex_config),
            "antigravity_config_path": str(self.antigravity_config),
        }
