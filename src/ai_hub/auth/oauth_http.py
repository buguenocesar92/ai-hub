"""Autenticación OAuth sobre HTTP (`oauth_http`).

Dos credenciales distintas conviven aquí y no se mezclan: el MCP remoto
(`https://mcp.canva.com/mcp`) se autentica con el OAuth que gestiona Claude
Code, y la CLI (`canva login`) guarda su propio token en `~/.canva-cli`.
Este handler opera sobre la CLI; el estado del MCP lo revisa `ai-hub mcp status`.
"""

from __future__ import annotations

import shutil
from typing import Any, Callable

from ai_hub.auth.common import as_argv, redact, run_command


class OAuthHttpAuth:
    """Login OAuth de un servicio HTTP (CLI propia o MCP remoto)."""

    auth_type = "oauth_http"

    def status(self, tool_id: str, cfg: dict) -> dict:
        cli_cmd = cfg.get("cli_cmd")
        return {
            "auth_type": self.auth_type,
            "tool": tool_id,
            "cli_cmd": cli_cmd,
            "cli_available": bool(cli_cmd and shutil.which(cli_cmd)),
            "mcp_url": cfg.get("mcp_url"),
            "login_cmd": cfg.get("login_cmd"),
            "supports_profile": bool(cfg.get("supports_profile", False)),
        }

    def login(
        self,
        tool_id: str,
        cfg: dict,
        *,
        prompt_fn: Callable[[str], str] | None = None,
        check: bool = True,
    ) -> dict[str, Any]:
        argv = as_argv(cfg.get("login_cmd"))
        if not argv:
            return self._result(
                tool_id,
                False,
                "no hay 'login_cmd' declarado: el login del MCP lo hace el cliente (Claude Code), no el hub",
                action="no_login_cmd",
            )
        res = run_command(argv, timeout=300)
        if not res["ok"]:
            return self._result(
                tool_id,
                False,
                f"el login falló: {redact(res['stderr'] or res['stdout'])}",
                action="failed",
            )
        detail = "login completado"

        if check:
            cli_cmd = cfg.get("cli_cmd")
            if cli_cmd and not shutil.which(cli_cmd):
                return self._result(
                    tool_id,
                    False,
                    f"el login terminó pero la CLI '{cli_cmd}' no está instalada en este equipo",
                    action="failed",
                )
            detail = f"{detail}; CLI disponible"
        return self._result(tool_id, True, detail, action="logged_in")

    @staticmethod
    def _result(tool_id: str, ok: bool, detail: str, *, action: str) -> dict[str, Any]:
        return {
            "ok": ok,
            "tool": tool_id,
            "auth_type": "oauth_http",
            "action": action,
            "detail": detail,
        }
