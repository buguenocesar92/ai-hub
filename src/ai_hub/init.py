"""Asistente de primera instalación (`ai-hub init`).

El módulo es interactivo pero testeable: toda la conversación pasa por un
callable `ask(pregunta, default=None, choices=None)` que la CLI inyecta. Con
`interactive=False` el asistente decide solo y devuelve el plan de cambios
sin tocar el disco.
"""

from __future__ import annotations

import platform
import shutil
from typing import Any, Callable

from ai_hub import config, tools as tools_mod
from ai_hub.doctor import binario_de_check_cmd

Ask = Callable[..., Any]

#: Preguntas que hace el asistente, en orden.
QUESTIONS = (
    "host",
    "tools",
    "auth",
    "mcp",
    "skills",
)


def detect_host(platform_node: str | None = None) -> str:
    """Deduce el nombre de host declarado en `hosts.yaml` para esta máquina."""
    node = platform_node or platform.node()
    hosts = config.load_yaml("hosts.yaml").get("hosts", {})
    for name, cfg in hosts.items():
        target = (cfg.get("ssh_target") or "")
        if target and node and target.split("@")[-1] == node:
            return name
        if cfg.get("role") == "local" and name:
            return name
    return node or "local"


def detect_binaries(catalog: dict[str, dict] | None = None) -> dict[str, bool]:
    """Qué binarios de las herramientas del catálogo están en el PATH."""
    catalog = catalog or tools_mod.CATALOG
    found: dict[str, bool] = {}
    for tool_id, cfg in catalog.items():
        binary = binario_de_check_cmd(cfg.get("check_cmd") or [])
        found[tool_id] = bool(binary and shutil.which(binary))
    return found


def plan_init(
    *,
    ask: Ask | None = None,
    selected_tools: list[str] | None = None,
    interactive: bool = True,
    host: str | None = None,
) -> dict[str, Any]:
    """Calcula qué cambios haría `init` y, si es interactivo, los pregunta.

    Devuelve {"changes": [...], "tools": [...], "host": str, "answers": {...}}.
    """
    answers: dict[str, Any] = {}
    catalog = tools_mod.CATALOG
    binaries = detect_binaries(catalog)

    # 1. Host
    detected_host = host or detect_host()
    if ask is not None and interactive:
        detected_host = ask(
            "¿Con qué host de hosts.yaml estamos?",
            default=detected_host,
        ) or detected_host
    answers["host"] = detected_host

    # 2. Herramientas
    available = sorted(catalog)
    if selected_tools is not None:
        chosen = list(selected_tools)
    elif ask is not None and interactive:
        chosen = ask(
            "¿Qué herramientas se activan?",
            default=available,
            choices=available,
        ) or available
    else:
        chosen = available
    answers["tools"] = chosen

    # 3. Autenticación: para cada herramienta elegida, se confirma el tipo
    changes: list[dict[str, Any]] = []
    for tool_id in chosen:
        if tool_id not in catalog:
            continue
        cfg = tools_mod.tool_from_catalog(tool_id)
        if ask is not None and interactive:
            auth_type = ask(
                f"Tipo de autenticación de '{tool_id}'",
                default=cfg.get("auth_type"),
                choices=list(tools_mod.AUTH_TYPES),
            )
            if auth_type:
                cfg["auth_type"] = auth_type
        changes.append({"tool": tool_id, "config": cfg, "binary_present": binaries.get(tool_id, False)})

    answers["mcp"] = True
    answers["skills"] = True
    return {
        "host": detected_host,
        "tools": chosen,
        "changes": changes,
        "answers": answers,
        "binaries": binaries,
    }


def apply_init(plan: dict[str, Any], *, dry_run: bool = False) -> dict[str, Any]:
    """Escribe en `config/tools.yaml` las herramientas del plan.

    Fusiona con lo ya declarado: reinstalar no puede borrar los bloques `mcp:`
    o `known_notebooks:` que el catálogo no conoce.
    """
    written: list[str] = []
    errors: list[str] = []
    existentes = tools_mod.list_tools()
    for change in plan.get("changes", []):
        tool_id = change["tool"]
        definicion = tools_mod.merge_tool_config(existentes.get(tool_id, {}), change["config"])
        result = tools_mod.add_tool(tool_id, definicion, force=True, dry_run=dry_run)
        if result["ok"]:
            written.append(tool_id)
        else:
            errors.append(f"{tool_id}: {result['detail']}")
    return {
        "ok": not errors,
        "dry_run": dry_run,
        "written": written,
        "errors": errors,
        "host": plan.get("host"),
    }
