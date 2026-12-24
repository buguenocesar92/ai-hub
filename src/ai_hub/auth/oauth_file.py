"""Autenticación por archivo OAuth (`oauth_file`).

El token vive en un archivo del home (`~/.config/rclone/rclone.conf` en el caso
de rclone). El login ejecuta el comando declarado y después comprueba que el
archivo existe con permisos 0600: un archivo de token legible por otros es un
fallo, no un detalle.
"""

from __future__ import annotations

import socket
from pathlib import Path
from typing import Any, Callable

from ai_hub.auth.common import as_argv, expand_path, redact, run_command


class OAuthFileAuth:
    """Maneja credenciales OAuth guardadas en un archivo."""

    auth_type = "oauth_file"

    @staticmethod
    def is_port_in_use(port: int) -> bool:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(0.2)
            return s.connect_ex(("127.0.0.1", port)) == 0

    def status(self, tool_id: str, cfg: dict) -> dict:
        local_path = Path(expand_path(cfg.get("local_path", "")))
        port = cfg.get("reconnect_port_check")
        exists = bool(str(local_path)) and local_path.exists()
        return {
            "auth_type": self.auth_type,
            "tool": tool_id,
            "local_path": str(local_path),
            "exists": exists,
            "mode_octal": oct(local_path.stat().st_mode & 0o777) if exists else None,
            "secure_mode": bool(exists and (local_path.stat().st_mode & 0o077) == 0),
            "reconnect_port": port,
            "reconnect_port_busy": self.is_port_in_use(int(port)) if port else False,
            "reconnect_port_hint": cfg.get("reconnect_port_hint"),
            "login_cmd": cfg.get("login_cmd"),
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
                "no hay 'login_cmd' declarado: no se sabe cómo renovar el token",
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
        detail = "token renovado"

        if check:
            local_path = Path(expand_path(cfg.get("local_path", "")))
            if not str(local_path):
                return self._result(tool_id, False, "no hay 'local_path' declarado para verificar", action="failed")
            if not local_path.exists():
                return self._result(
                    tool_id,
                    False,
                    f"el login terminó bien pero el archivo no existe: {local_path}",
                    action="failed",
                )
            mode = local_path.stat().st_mode & 0o777
            if mode & 0o077:
                return self._result(
                    tool_id,
                    False,
                    f"el archivo de credenciales {local_path} tiene permisos {oct(mode)}: debería ser 0600",
                    action="failed",
                )
            detail = f"{detail}; {local_path.name} existe con permisos 0600"
        return self._result(tool_id, True, detail, action="reconnected")

    @staticmethod
    def _result(tool_id: str, ok: bool, detail: str, *, action: str) -> dict[str, Any]:
        return {
            "ok": ok,
            "tool": tool_id,
            "auth_type": "oauth_file",
            "action": action,
            "detail": detail,
        }
