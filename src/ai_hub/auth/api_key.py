"""Autenticación por clave de API (`api_key`).

La clave vive en `~/.config/ai-hub/secrets/<tool>.env` con modo 600 y, si el
usuario la exporta en el entorno, se detecta desde ahí. El valor nunca sale
de este módulo: ni en el `status`, ni en el `detail` del login, ni en un log.
"""

from __future__ import annotations

import os
import shutil
from typing import Any, Callable

from ai_hub import config
from ai_hub.auth.common import redact, run_command


class ApiKeyAuth:
    """Maneja claves de API guardadas en un `.env` por herramienta."""

    auth_type = "api_key"

    def status(self, tool_id: str, cfg: dict) -> dict:
        env_var = cfg.get("env_var", "")
        cli_cmd = cfg.get("cli_cmd")
        stored = config.secret_is_set(tool_id, env_var) if env_var else False
        return {
            "auth_type": self.auth_type,
            "tool": tool_id,
            "env_var": env_var,
            "env_set": bool(env_var and os.environ.get(env_var)),
            "stored": stored,
            "cli_cmd": cli_cmd,
            "cli_available": bool(cli_cmd and shutil.which(cli_cmd)),
            "mcp_url": cfg.get("mcp_url"),
        }

    def login(
        self,
        tool_id: str,
        cfg: dict,
        *,
        prompt_fn: Callable[[str], str] | None = None,
        check: bool = True,
    ) -> dict[str, Any]:
        env_var = cfg.get("env_var", "")
        if not env_var:
            return self._result(tool_id, False, "falta 'env_var' en la configuración", action="missing_key")

        if config.secret_is_set(tool_id, env_var):
            action = "already_set"
            detail = f"ya hay una clave guardada para {env_var}"
        else:
            if prompt_fn is None:
                return self._result(
                    tool_id,
                    False,
                    f"falta la clave {env_var}: no hay valor guardado ni terminal interactiva",
                    action="missing_key",
                )
            value = prompt_fn(env_var)
            if not value:
                return self._result(tool_id, False, "la clave quedó vacía", action="missing_key")
            config.write_secret(tool_id, env_var, value)
            action = "stored"
            detail = f"clave guardada en {config.env_file(tool_id)}"

        if check:
            check_cmd = cfg.get("check_cmd")
            if check_cmd:
                res = run_command(list(check_cmd), timeout=30)
                if not res["ok"]:
                    return self._result(
                        tool_id,
                        False,
                        f"la clave se guardó pero la verificación falló: {redact(res['stderr'] or res['stdout'])}",
                        action=action,
                    )
                detail = f"{detail}; verificación OK"
        return self._result(tool_id, True, detail, action=action)

    @staticmethod
    def _result(tool_id: str, ok: bool, detail: str, *, action: str) -> dict[str, Any]:
        return {
            "ok": ok,
            "tool": tool_id,
            "auth_type": "api_key",
            "action": action,
            "detail": detail,
        }
