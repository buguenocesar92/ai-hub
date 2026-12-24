"""Registro dinámico de herramientas en `config/tools.yaml`.

`add` no pisa las entradas ajenas: hace un *upsert* de una sola clave y
devuelve la lista de errores de validación en vez de escribir un config
inválido.
"""

from __future__ import annotations

from typing import Any

from ai_hub import config

#: Tipos de autenticación admitidos.
AUTH_TYPES: tuple[str, ...] = ("api_key", "chrome_cookie", "oauth_file", "oauth_http")

#: Transportes de MCP admitidos.
TRANSPORTS: tuple[str, ...] = ("http", "stdio")

#: Clientes MCP donde se puede registrar un servidor.
TARGETS: tuple[str, ...] = ("claude", "codex", "antigravity")

#: Catálogo de herramientas conocidas, para el alta interactiva.
CATALOG: dict[str, dict[str, Any]] = {
    "rclone": {
        "name": "Google Drive (rclone)",
        "auth_type": "oauth_file",
        "auth_config": {
            "local_path": "~/.config/rclone/rclone.conf",
            "remote_path": "~/.config/rclone/rclone.conf",
            "login_cmd": ["rclone", "config", "reconnect", "gdrive_main:", "drive"],
            "reconnect_port_check": 53682,
        },
        "check_cmd": ["rclone", "lsd", "gdrive_main:"],
    },
    "notebooklm": {
        "name": "Gemini Notebook / NotebookLM (nlm)",
        "auth_type": "chrome_cookie",
        "auth_config": {"profiles": {"default": "Default", "cuenta2": "Profile 5"}},
        "check_cmd": ["nlm", "login", "--check"],
    },
    "gemini_web": {
        "name": "Gemini Web MCP & gemini-ask",
        "auth_type": "chrome_cookie",
        "auth_config": {"profiles": {"default": "Default", "cuenta2": "Profile 5"}},
        "check_cmd": ["which", "gemini-ask"],
    },
    "canva": {
        "name": "Canva CLI & MCP",
        "auth_type": "oauth_http",
        "auth_config": {
            "cli_cmd": "canva",
            "login_cmd": ["canva", "login"],
            "mcp_url": "https://mcp.canva.com/mcp",
            "supports_profile": True,
        },
        "check_cmd": ["canva", "api", "designs", "list", "--lite"],
    },
    "heygen": {
        "name": "HeyGen MCP, CLI & REST v3",
        "auth_type": "api_key",
        "auth_config": {
            "env_var": "HEYGEN_API_KEY",
            "cli_cmd": "heygen",
            "login_cmd": ["heygen", "auth", "login", "--api-key"],
            "api_base_v3": "https://api.heygen.com/v3",
            "mcp_url": "https://mcp.heygen.com/mcp/v1/",
        },
        "check_cmd": ["which", "heygen"],
    },
}


def validate_tool(tool_id: str, cfg: dict) -> list[str]:
    """Devuelve la lista de errores de una definición de herramienta."""
    errors: list[str] = []
    if not tool_id or not tool_id.strip():
        errors.append("el identificador de la herramienta no puede ir vacío")
    if not isinstance(cfg, dict):
        return errors + ["la definición debe ser un mapa"]
    auth_type = cfg.get("auth_type")
    if auth_type not in AUTH_TYPES:
        errors.append(f"auth_type '{auth_type}' no es válido (admitidos: {', '.join(AUTH_TYPES)})")
    check_cmd = cfg.get("check_cmd")
    if check_cmd is not None and not isinstance(check_cmd, list):
        errors.append("check_cmd debe ser una lista")
    mcp = cfg.get("mcp")
    if mcp:
        for key, entry in _iter_mcp_entries(mcp):
            if "name" not in entry:
                errors.append(f"mcp '{key}' sin 'name'")
                continue
            transport = entry.get("transport")
            if transport not in TRANSPORTS:
                errors.append(f"mcp '{key}': transport '{transport}' no es válido (admitidos: {', '.join(TRANSPORTS)})")
            if transport == "http" and not entry.get("url"):
                errors.append(f"mcp '{key}': transport http exige 'url'")
            if transport == "stdio" and not entry.get("command"):
                errors.append(f"mcp '{key}': transport stdio exige 'command'")
            for target in entry.get("targets", []):
                if target not in TARGETS:
                    errors.append(f"mcp '{key}': target '{target}' no es válido (admitidos: {', '.join(TARGETS)})")
    return errors


def _iter_mcp_entries(mcp: Any):
    """Itera los servidores MCP de una definición, sea uno o varios."""
    if not isinstance(mcp, dict):
        return
    if "name" in mcp:
        yield "mcp", mcp
        return
    for sub_key, sub in mcp.items():
        if isinstance(sub, dict):
            yield sub_key, sub


def list_tools() -> dict[str, dict]:
    """Herramientas declaradas en `config/tools.yaml`."""
    return config.load_yaml("tools.yaml").get("tools", {})


def add_tool(tool_id: str, cfg: dict, *, force: bool = False, dry_run: bool = False) -> dict[str, Any]:
    """Registra una herramienta en `config/tools.yaml`.

    Con `force=False` no se pisa una herramienta que ya existe.
    """
    tools = list_tools()
    existed = tool_id in tools
    if existed and not force:
        return {
            "ok": False,
            "tool": tool_id,
            "action": "exists",
            "detail": f"'{tool_id}' ya está registrada: usa --force para reemplazarla",
        }
    errors = validate_tool(tool_id, cfg)
    if errors:
        return {
            "ok": False,
            "tool": tool_id,
            "action": "invalid",
            "detail": "; ".join(errors),
            "errors": errors,
        }
    if dry_run:
        return {
            "ok": True,
            "tool": tool_id,
            "action": "would_write",
            "dry_run": True,
            "detail": f"se registraría '{tool_id}' ({'reemplazo' if existed else 'alta'})",
        }
    config.upsert_entry("tools.yaml", "tools", tool_id, cfg)
    return {
        "ok": True,
        "tool": tool_id,
        "action": "updated" if existed else "added",
        "detail": f"'{tool_id}' {'actualizada' if existed else 'registrada'} en config/tools.yaml",
    }


def remove_tool(tool_id: str, *, dry_run: bool = False) -> dict[str, Any]:
    """Elimina una herramienta de `config/tools.yaml`."""
    if tool_id not in list_tools():
        return {
            "ok": False,
            "tool": tool_id,
            "action": "missing",
            "detail": f"'{tool_id}' no está registrada",
        }
    if dry_run:
        return {"ok": True, "tool": tool_id, "action": "would_remove", "dry_run": True, "detail": f"se eliminaría '{tool_id}'"}
    config.remove_entry("tools.yaml", "tools", tool_id)
    return {"ok": True, "tool": tool_id, "action": "removed", "detail": f"'{tool_id}' eliminada de config/tools.yaml"}


def tool_from_catalog(tool_id: str, **overrides: Any) -> dict:
    """Construye la definición de una herramienta del catálogo."""
    base = CATALOG.get(tool_id)
    if base is None:
        return {"name": tool_id, **overrides}
    import copy

    cfg = copy.deepcopy(base)
    for key, value in overrides.items():
        if isinstance(value, dict) and isinstance(cfg.get(key), dict):
            cfg[key].update(value)
        else:
            cfg[key] = value
    return cfg


def merge_tool_config(existente: dict, catalogo: dict) -> dict:
    """Fusiona la entrada ya declarada con la del catálogo.

    La entrada existente manda: reinstalar una herramienta no debe borrar sus
    bloques `mcp:`, `remotes:` o `known_notebooks:`, que el catálogo no
    conoce. Solo los campos que la entrada no declara se toman del catálogo.
    """
    import copy

    merged = copy.deepcopy(catalogo)
    for key, value in (existente or {}).items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            combined = copy.deepcopy(merged[key])
            combined.update(value)
            merged[key] = combined
        else:
            merged[key] = value
    return merged
