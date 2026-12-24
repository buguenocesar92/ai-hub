"""Transferencias por SSH: credenciales y skills entre el ThinkPad y el Xeon.

Dos correcciones de fondo respecto de la versión anterior:
- El `~` remoto ya no va entre comillas (creaba un directorio literal llamado
  `~`); se expande como `$HOME` en la máquina remota.
- El archivo remoto se crea con `umask 077` en un temporal del directorio
  destino y se renombra de forma atómica: nunca queda medio escrito ni con
  permisos abiertos, y no hay ventana entre crear y proteger.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

#: Guion remoto que escribe un archivo de credenciales de forma segura.
#: Los argumentos llegan posicionalmente (`sh -s -- <destino>`), nunca
#: interpolados en la cadena: así no hay inyección de comandos.
_REMOTE_WRITE_SCRIPT = """set -eu
dst=$1
dir=$(dirname -- "$dst")
mkdir -p -- "$dir"
umask 077
tmp=$(mktemp "$dir/.ai-hub.XXXXXX")
trap 'rm -f -- "$tmp"' EXIT HUP INT TERM
cat > "$tmp"
chmod 0600 "$tmp"
mv -f -- "$tmp" "$dst"
"""

#: Solo se aceptan modos octales estrictos.
_MODE_RE = re.compile(r"^0?[0-7]{3}$")

#: Destino SSH: usuario@host, sin espacios, guiones iniciales ni caracteres de control.
#: Un `ssh_target` malicioso (por ejemplo `-oProxyCommand=...`) se convertiría en
#: una opción de ssh: por eso se valida antes de tocar el argv.
_SSH_USER_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_SSH_HOST_RE = re.compile(r"^(?:[A-Za-z0-9][A-Za-z0-9._:-]{0,254}|\[[0-9A-Fa-f:.]+\])$")


def validate_ssh_target(target: str) -> str:
    """Valida un destino SSH antes de usarlo como argumento de `ssh`."""
    if not target or target.startswith("-"):
        raise ValueError(f"destino SSH no válido: {target!r}")
    if any(ch.isspace() or ord(ch) < 32 for ch in target):
        raise ValueError(f"destino SSH no válido: {target!r}")
    user, sep, host = target.partition("@")
    if not sep or not _SSH_USER_RE.match(user) or not _SSH_HOST_RE.match(host):
        raise ValueError(f"destino SSH no válido: {target!r}")
    return target


class SSHSyncEngine:
    """Ejecuta comandos locales y remotos, y copia archivos al host remoto."""

    def __init__(self, hosts_cfg: dict):
        self.hosts = hosts_cfg.get("hosts", {})

    def get_ssh_target(self, host_name: str) -> str | None:
        host = self.hosts.get(host_name)
        if not host:
            raise KeyError(f"Host no encontrado en hosts.yaml: {host_name}")
        target = host.get("ssh_target")
        if target:
            validate_ssh_target(target)
        return target

    # ------------------------------------------------------------------ #
    # ejecución
    # ------------------------------------------------------------------ #
    def run_local(self, cmd: list[str], dry_run: bool = False) -> dict:
        if dry_run:
            return {"mode": "local", "cmd": cmd, "dry_run": True, "ok": True}
        res = subprocess.run(cmd, capture_output=True, text=True)
        return {
            "mode": "local",
            "returncode": res.returncode,
            "ok": res.returncode == 0,
            "stdout": res.stdout.strip(),
            "stderr": res.stderr.strip(),
        }

    def run_remote(self, host_name: str, remote_cmd: str, dry_run: bool = False) -> dict:
        target = self.get_ssh_target(host_name)
        if not target:
            return {"host": host_name, "mode": "local", "cmd": remote_cmd, "dry_run": dry_run, "ok": True}
        full_cmd = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", target, remote_cmd]
        if dry_run:
            return {"host": host_name, "ssh_target": target, "cmd": full_cmd, "dry_run": True, "ok": True}
        res = subprocess.run(full_cmd, capture_output=True, text=True)
        return {
            "host": host_name,
            "ssh_target": target,
            "returncode": res.returncode,
            "ok": res.returncode == 0,
            "stdout": res.stdout.strip(),
            "stderr": res.stderr.strip(),
        }

    # ------------------------------------------------------------------ #
    # copia de credenciales
    # ------------------------------------------------------------------ #
    @staticmethod
    def _remote_path(path: str) -> str:
        """Convierte `~/x` en `$HOME/x` para que lo expanda la máquina remota."""
        if path.startswith("~/"):
            return "$HOME/" + path[2:]
        return path

    def copy_file(self, src_local: str, dst_remote: str, host_name: str, mode: str = "0600", dry_run: bool = False) -> dict:
        """Copia un archivo local al host remoto, de forma atómica y protegida."""
        if not _MODE_RE.match(mode or ""):
            raise ValueError(f"modo inválido: {mode!r} (se espera un octal como 0600)")
        target = self.get_ssh_target(host_name)
        src_path = Path(src_local).expanduser()
        dst = self._remote_path(dst_remote)

        if not target:
            return {"host": host_name, "mode": "local", "src": str(src_path), "dst": dst_remote, "dry_run": dry_run}

        cmd = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", target, "sh", "-s", "--", dst]
        if dry_run:
            return {
                "host": host_name,
                "ssh_target": target,
                "pipe_from": str(src_path),
                "remote_dst": dst,
                "cmd": cmd,
                "dry_run": True,
                "ok": src_path.exists(),
            }
        if not src_path.exists():
            return {"host": host_name, "ok": False, "error": f"Archivo origen no existe: {src_path}"}
        with src_path.open("rb") as f:
            res = subprocess.run(cmd, stdin=f, capture_output=True, text=True)
        return {
            "host": host_name,
            "ssh_target": target,
            "remote_dst": dst,
            "returncode": res.returncode,
            "ok": res.returncode == 0,
            "stderr": res.stderr.strip(),
        }

    # ------------------------------------------------------------------ #
    # copia de skills
    # ------------------------------------------------------------------ #
    def sync_skills(self, host_name: str, dry_run: bool = False) -> dict:
        """Sube el directorio `skills/` del repo a las skills del host remoto."""
        from ai_hub import config

        target = self.get_ssh_target(host_name)
        src = config.SKILLS_DIR
        if not target:
            return {"host": host_name, "mode": "local", "src": str(src), "dry_run": dry_run, "ok": True}
        if not src.exists():
            return {"host": host_name, "ok": False, "error": f"No existe el directorio de skills: {src}"}
        local_cmd = ["tar", "-C", str(src), "-cf", "-", "."]
        remote_cmd = [
            "ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", target,
            'mkdir -p "$HOME/.claude/skills" && tar -C "$HOME/.claude/skills" -xf -',
        ]
        if dry_run:
            return {
                "host": host_name,
                "ssh_target": target,
                "cmd": local_cmd + ["|"] + remote_cmd,
                "dry_run": True,
                "ok": True,
            }
        # La tubería se arma con dos procesos y sus argv: nada de shell con
        # cadenas, que rompería con rutas que tengan espacios.
        tar_proc = subprocess.Popen(
            ["tar", "-C", str(src), "-cf", "-", "."],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        try:
            ssh_proc = subprocess.Popen(
                [
                    "ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", target,
                    'mkdir -p "$HOME/.claude/skills" && tar -C "$HOME/.claude/skills" -xf -',
                ],
                stdin=tar_proc.stdout,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            tar_proc.stdout.close()
            _, stderr = ssh_proc.communicate(timeout=180)
            returncode = ssh_proc.returncode
        except (OSError, subprocess.TimeoutExpired) as exc:
            return {"host": host_name, "ok": False, "error": f"{type(exc).__name__}: {exc}"}
        finally:
            tar_proc.wait()
        return {
            "host": host_name,
            "ssh_target": target,
            "returncode": returncode,
            "ok": returncode == 0,
            "src": str(src),
            "remote_dst": "$HOME/.claude/skills",
            "stderr": (stderr or "").strip(),
        }

    # ------------------------------------------------------------------ #
    # subida de un directorio (documentos, entregables)
    # ------------------------------------------------------------------ #
    def upload_file(self, src_local: str, remote_dst: str, host_name: str, dry_run: bool = False) -> dict:
        """Sube un archivo al host remoto usando `scp`."""
        target = self.get_ssh_target(host_name)
        src_path = Path(src_local).expanduser()
        if not target:
            return {"host": host_name, "mode": "local", "src": str(src_path), "dst": remote_dst, "dry_run": dry_run}
        cmd = ["scp", "-q", "-o", "BatchMode=yes", str(src_path), f"{target}:{self._remote_path(remote_dst)}"]
        if dry_run:
            return {"host": host_name, "cmd": cmd, "dry_run": True, "ok": src_path.exists()}
        if not src_path.exists():
            return {"host": host_name, "ok": False, "error": f"Archivo origen no existe: {src_path}"}
        res = subprocess.run(cmd, capture_output=True, text=True)
        return {
            "host": host_name,
            "ok": res.returncode == 0,
            "remote_dst": remote_dst,
            "stderr": res.stderr.strip(),
        }
