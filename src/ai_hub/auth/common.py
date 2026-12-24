"""Utilidades compartidas por los handlers de autenticación.

Regla del módulo: ningún handler devuelve, imprime ni registra el valor de un
secreto. Como mucho se informa de que existe.
"""

from __future__ import annotations

import re
import subprocess
from typing import Any

#: Patrones que parecen un secreto y nunca deben salir en un detalle.
_SECRET_PATTERNS = [
    re.compile(r"\b[A-Za-z0-9_\-]{32,}\b"),
    re.compile(r"(?i)(key|token|secret|password|cookie|authorization)\s*[:=]\s*\S+"),
]


def redact(text: str, extra: list[str] | None = None) -> str:
    """Sustituye por `[REDACTED]` lo que parezca una credencial."""
    if not text:
        return ""
    out = text
    for value in extra or []:
        if value and len(value) >= 8:
            out = out.replace(value, "[REDACTED]")
    for pattern in _SECRET_PATTERNS:
        out = pattern.sub("[REDACTED]", out)
    return out


def run_command(argv: list[str], timeout: int = 60, env: dict[str, str] | None = None) -> dict[str, Any]:
    """Ejecuta un comando y devuelve un resumen seguro (sin credenciales)."""
    try:
        res = subprocess.run(
            argv,
            capture_output=True,
            text=True,
            timeout=timeout,
            env=env,
        )
    except FileNotFoundError as exc:
        return {"ok": False, "returncode": 127, "stdout": "", "stderr": f"binario no encontrado: {exc.filename}"}
    except subprocess.TimeoutExpired:
        return {"ok": False, "returncode": 124, "stdout": "", "stderr": f"timeout tras {timeout}s"}
    except PermissionError as exc:
        return {"ok": False, "returncode": 126, "stdout": "", "stderr": f"sin permiso de ejecución: {exc}"}
    except OSError as exc:  # pragma: no cover - defensivo
        return {"ok": False, "returncode": 1, "stdout": "", "stderr": f"error de sistema: {exc}"}
    return {
        "ok": res.returncode == 0,
        "returncode": res.returncode,
        "stdout": redact(res.stdout.strip()),
        "stderr": redact(res.stderr.strip()),
    }


def as_argv(value: Any) -> list[str]:
    """Normaliza un comando declarado en el config a una lista de argv."""
    if value is None:
        return []
    if isinstance(value, str):
        return value.split()
    if isinstance(value, (list, tuple)):
        return [str(v) for v in value]
    return []


def expand_path(value: str) -> str:
    """Expande `~` y variables de entorno en una ruta declarada."""
    if not value:
        return ""
    import os

    return os.path.expanduser(os.path.expandvars(value))
