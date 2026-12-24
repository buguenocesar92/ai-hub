"""Registro de handlers de autenticación por tipo.

Cada handler expone dos operaciones:
- `status(tool_id, cfg) -> dict`: inspección (solo lectura, sin secretos).
- `login(tool_id, cfg, *, prompt_fn=None, check=True) -> dict`: iniciar sesión.
"""

from __future__ import annotations

from typing import Any, Callable

from ai_hub.auth.api_key import ApiKeyAuth
from ai_hub.auth.chrome_cookie import ChromeCookieAuth
from ai_hub.auth.oauth_file import OAuthFileAuth
from ai_hub.auth.oauth_http import OAuthHttpAuth

#: Tipos de autenticación soportados, en orden de uso.
AUTH_TYPES: tuple[str, ...] = ("api_key", "chrome_cookie", "oauth_file", "oauth_http")

_HANDLERS = {
    "api_key": ApiKeyAuth,
    "chrome_cookie": ChromeCookieAuth,
    "oauth_file": OAuthFileAuth,
    "oauth_http": OAuthHttpAuth,
}


def get_auth_handler(auth_type: str):
    """Devuelve el handler de un tipo de autenticación."""
    handler_cls = _HANDLERS.get(auth_type)
    if handler_cls is None:
        raise ValueError(f"Tipo de autenticación no soportado: {auth_type}")
    return handler_cls()


def login_tool(
    tool_id: str,
    cfg: dict,
    *,
    prompt_fn: Callable[[str], str] | None = None,
    check: bool = True,
) -> dict[str, Any]:
    """Inicia sesión en una herramienta según su `auth_type` declarado."""
    auth_type = cfg.get("auth_type")
    if auth_type not in _HANDLERS:
        return {
            "ok": False,
            "tool": tool_id,
            "auth_type": auth_type,
            "action": "unknown_type",
            "detail": f"tipo de autenticación no soportado: {auth_type}",
        }
    return get_auth_handler(auth_type).login(tool_id, cfg.get("auth_config") or {}, prompt_fn=prompt_fn, check=check)
