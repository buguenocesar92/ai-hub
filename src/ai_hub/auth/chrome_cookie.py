"""Autenticación por cookies de navegador (`chrome_cookie`).

El ThinkPad es el único equipo con navegador gráfico: de ahí se extraen las
cookies y se delivers por `sync_script` o por un `login_cmd` explícito. En el
Xeon la sesión de `nlm` es propia (archivo), no viene del Chrome.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any, Callable

from ai_hub.auth.common import as_argv, expand_path, redact, run_command


class ChromeCookieAuth:
    """Comprueba y renueva la sesión basada en cookies."""

    auth_type = "chrome_cookie"

    def status(self, tool_id: str, cfg: dict) -> dict:
        sync_script = cfg.get("sync_script", "")
        sync_path = Path(expand_path(sync_script)) if sync_script else None
        default_db = Path("~/.config/google-chrome/Default/Cookies").expanduser()
        profile5_db = Path("~/.config/google-chrome/Profile 5/Cookies").expanduser()
        return {
            "auth_type": self.auth_type,
            "tool": tool_id,
            "profiles": cfg.get("profiles", {}),
            "default_cookie_db_exists": default_db.exists(),
            "profile5_cookie_db_exists": profile5_db.exists(),
            "sync_script": str(sync_path) if sync_path else None,
            "sync_script_exists": bool(sync_path and sync_path.exists()),
            "login_cmd": cfg.get("login_cmd"),
            "cli_available": bool(shutil.which("nlm") or shutil.which("gemini-ask")),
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
        action = "synced"
        if argv:
            res = run_command(argv, timeout=300)
            if not res["ok"]:
                return self._result(tool_id, False, f"el login falló: {redact(res['stderr'] or res['stdout'])}", action="failed")
            detail = "sesión renovada con el comando declarado"
        else:
            sync_script = cfg.get("sync_script", "")
            if not sync_script:
                return self._result(
                    tool_id,
                    False,
                    "no hay 'sync_script' ni 'login_cmd' declarados: no se sabe cómo renovar la sesión",
                    action="no_script",
                )
            path = Path(expand_path(sync_script))
            if not path.exists():
                return self._result(
                    tool_id,
                    False,
                    f"el script de sincronización no existe en este equipo: {path}",
                    action="no_script",
                )
            res = run_command([str(path)], timeout=300)
            if not res["ok"]:
                return self._result(tool_id, False, f"la sincronización falló: {redact(res['stderr'] or res['stdout'])}", action="failed")
            detail = f"cookies sincronizadas con {path.name}"

        if check:
            check_cmd = cfg.get("check_cmd")
            if check_cmd:
                res = run_command(list(check_cmd), timeout=60)
                if not res["ok"]:
                    return self._result(
                        tool_id,
                        False,
                        f"la sesión se renovó pero la verificación falló: {redact(res['stderr'] or res['stdout'])}",
                        action=action,
                    )
                detail = f"{detail}; verificación OK"
        return self._result(tool_id, True, detail, action=action)

    @staticmethod
    def _result(tool_id: str, ok: bool, detail: str, *, action: str) -> dict[str, Any]:
        return {
            "ok": ok,
            "tool": tool_id,
            "auth_type": "chrome_cookie",
            "action": action,
            "detail": detail,
        }
