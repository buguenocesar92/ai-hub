"""Diagnóstico del hub: qué está vivo, por qué canal y qué falta.

Regla central: una herramienta está LISTA si funciona por algún canal, aunque
sea por MCP. El MCP de Canva y el de HeyGen se autentican con su propio OAuth
y funcionan aunque la CLI no esté instalada: reportarlos como caídos esconde
la capacidad real.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

from ai_hub.auth import get_auth_handler

#: Rol de cada herramienta en la cadena de trabajo.
ROLES = {
    "rclone": "drive",
    "notebooklm": "notebooklm",
    "gemini_web": "research",
    "canva": "design",
    "heygen": "video",
}

#: Dónde vive cada cliente MCP. `CLAUDE_CONFIG_DIR` es la variable que usa
#: Claude Code, así el contenedor puede apuntar a su propio registro.
MCP_CLIENTS = {
    "claude": Path(os.environ.get("CLAUDE_CONFIG_DIR", "~/.claude")).expanduser() / ".config.json",
    "codex": Path(os.environ.get("CODEX_HOME", "~/.codex")).expanduser() / "config.toml",
    "antigravity": Path("~/.gemini/antigravity/mcp_config.json").expanduser(),
}


def _claude_mcp_names() -> set[str]:
    path = MCP_CLIENTS["claude"]
    if not path.exists():
        return set()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    servers = data.get("mcpServers") if isinstance(data, dict) else None
    return set(servers) if isinstance(servers, dict) else set()


def _antigravity_mcp_names() -> set[str]:
    path = MCP_CLIENTS["antigravity"]
    if not path.exists():
        return set()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    servers = data.get("mcpServers") if isinstance(data, dict) else None
    return set(servers) if isinstance(servers, dict) else set()


def _codex_mcp_names() -> set[str]:
    path = MCP_CLIENTS["codex"]
    if not path.exists():
        return set()
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return set()
    names = set()
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("[mcp_servers.") and line.endswith("]"):
            names.add(line[len("[mcp_servers.") : -1].strip().strip('"'))
    return names


def mcp_registration(tool_id: str, mcp_cfg: dict) -> dict[str, Any]:
    """Dónde está registrado el MCP de una herramienta y dónde falta."""
    names = {
        "claude": _claude_mcp_names(),
        "codex": _codex_mcp_names(),
        "antigravity": _antigravity_mcp_names(),
    }
    entries: dict[str, dict] = {}
    declared = list(mcp_cfg.get("targets", [])) if mcp_cfg else []
    for key, sub in _iter_mcp(mcp_cfg):
        name = sub.get("name")
        registered = {client: (name in names[client]) for client in names}
        entries[key] = {
            "name": name,
            "transport": sub.get("transport"),
            "declared_targets": declared,
            "registered": registered,
            "missing_targets": [t for t in declared if not registered.get(t, False)],
        }
    any_registered = any(
        entry["registered"].get(t, False) for entry in entries.values() for t in declared
    )
    return {
        "servers": entries,
        "registered": any_registered,
        "missing_targets": sorted({t for entry in entries.values() for t in entry["missing_targets"]}),
    }


def _iter_mcp(mcp_cfg: dict | None):
    if not isinstance(mcp_cfg, dict):
        return
    if "name" in mcp_cfg:
        yield "mcp", mcp_cfg
        return
    for key, sub in mcp_cfg.items():
        if isinstance(sub, dict):
            yield key, sub


def _auth_ok(auth_info: dict) -> bool:
    """¿Hay credencial usable según el handler de autenticación?"""
    if not isinstance(auth_info, dict):
        return False
    if auth_info.get("auth_type") == "api_key":
        return bool(auth_info.get("env_set") or auth_info.get("stored"))
    if auth_info.get("auth_type") == "oauth_file":
        return bool(auth_info.get("exists"))
    if auth_info.get("auth_type") == "chrome_cookie":
        return bool(auth_info.get("cli_available") or auth_info.get("default_cookie_db_exists"))
    if auth_info.get("auth_type") == "oauth_http":
        return bool(auth_info.get("cli_available") or auth_info.get("mcp_url"))
    return False


def _detalle_breve(bruto: str) -> str:
    """Resume la salida de un comando en una línea legible para la tabla."""
    if not bruto:
        return "sin salida"
    # algunas CLIs devuelven JSON de error: se busca el mensaje
    if bruto.startswith("{"):
        try:
            datos = json.loads(bruto)
        except ValueError:
            datos = None
        if isinstance(datos, dict):
            error = datos.get("error")
            if isinstance(error, dict):
                mensaje = error.get("message") or error.get("code")
            else:
                mensaje = error
            if isinstance(datos.get("ok"), bool) and datos["ok"] is False:
                mensaje = mensaje or datos.get("code")
            if mensaje:
                bruto = str(mensaje)
    primera = bruto.splitlines()[0] if bruto else "sin salida"
    return primera[:120] + ("…" if len(primera) > 120 else "")


def binario_de_check_cmd(check_cmd: list[str]) -> str | None:
    """Binario real que comprueba un `check_cmd`.

    `["which", "heygen"]` comprueba `heygen`, no `which`: preguntar por `which`
    siempre da que está instalado.
    """
    if not check_cmd:
        return None
    if check_cmd[0] in ("which", "command", "type") and len(check_cmd) > 1:
        return check_cmd[1]
    return check_cmd[0]


def run_doctor(tools_cfg: dict, hosts_cfg: dict, dry_run: bool = False) -> dict:
    """Diagnóstico de herramientas y hosts."""
    from ai_hub.sync.ssh_sync import SSHSyncEngine

    tools = tools_cfg.get("tools", {})
    ssh_engine = SSHSyncEngine(hosts_cfg)

    tool_rows = []
    for tool_id, cfg in tools.items():
        auth_type = cfg.get("auth_type", "unknown")
        try:
            auth_info = get_auth_handler(auth_type).status(tool_id, cfg.get("auth_config", {}))
        except ValueError:
            auth_info = {"auth_type": auth_type, "error": "tipo de autenticación no soportado"}

        check_cmd = cfg.get("check_cmd") or []
        cmd_ok = False
        cmd_detail = "sin check_cmd"
        if check_cmd:
            binario = binario_de_check_cmd(check_cmd)
            if binario and not shutil.which(binario):
                cmd_detail = f"binario '{binario}' no encontrado"
            elif dry_run:
                cmd_ok = True
                cmd_detail = f"dry-run: {' '.join(check_cmd)}"
            else:
                try:
                    res = subprocess.run(check_cmd, capture_output=True, text=True, timeout=30)
                    cmd_ok = res.returncode == 0
                    if cmd_ok:
                        cmd_detail = "OK"
                    else:
                        cmd_detail = _detalle_breve(res.stderr.strip() or res.stdout.strip())
                except (OSError, subprocess.TimeoutExpired) as exc:
                    cmd_detail = f"{type(exc).__name__}: {exc}"

        mcp_info = mcp_registration(tool_id, cfg.get("mcp"))
        mcp_ok = bool(mcp_info.get("registered"))
        channel = "mcp+cli" if (mcp_ok and cmd_ok) else ("mcp" if mcp_ok else ("cli" if cmd_ok else "none"))
        ready = mcp_ok or cmd_ok

        tool_rows.append({
            "tool": tool_id,
            "name": cfg.get("name", tool_id),
            "auth_type": auth_type,
            "cmd_ok": cmd_ok,
            "cmd_detail": cmd_detail,
            "auth": auth_info,
            "auth_ok": _auth_ok(auth_info),
            "mcp": mcp_info,
            "mcp_ok": mcp_ok,
            "channel": channel,
            "role": ROLES.get(tool_id, "other"),
            "ready": ready,
        })

    host_rows = []
    for host_name, hcfg in hosts_cfg.get("hosts", {}).items():
        if hcfg.get("role") == "local":
            host_rows.append({"host": host_name, "role": "local", "ok": True, "detail": "Equipo local activo"})
        else:
            ping = ssh_engine.run_remote(host_name, "echo ok && which nlm rclone || true", dry_run=dry_run)
            host_rows.append({
                "host": host_name,
                "role": hcfg.get("role", "remote"),
                "ok": ping.get("ok", False),
                "detail": "dry-run" if dry_run else (ping.get("stdout") or ping.get("stderr") or "SSH error"),
            })

    ready = sum(1 for row in tool_rows if row["ready"])
    return {
        "tools": tool_rows,
        "hosts": host_rows,
        "summary": {
            "ready": ready,
            "not_ready": len(tool_rows) - ready,
            "total": len(tool_rows),
        },
    }
