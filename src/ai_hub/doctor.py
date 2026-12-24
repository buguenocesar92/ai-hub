import shutil
import subprocess
from ai_hub.auth import get_auth_handler
from ai_hub.sync.ssh_sync import SSHSyncEngine


def run_doctor(tools_cfg: dict, hosts_cfg: dict, dry_run: bool = False) -> dict:
    tools = tools_cfg.get("tools", {})
    ssh_engine = SSHSyncEngine(hosts_cfg)

    tool_rows = []
    for tool_id, cfg in tools.items():
        auth_type = cfg.get("auth_type", "unknown")
        auth_info = get_auth_handler(auth_type).status(tool_id, cfg.get("auth_config", {}))
        check_cmd = cfg.get("check_cmd") or []
        cmd_ok = False
        cmd_detail = "sin check_cmd"
        if check_cmd:
            if not shutil.which(check_cmd[0]):
                cmd_detail = f"binario '{check_cmd[0]}' no encontrado"
            elif dry_run:
                cmd_ok = True
                cmd_detail = f"dry-run: {' '.join(check_cmd)}"
            else:
                res = subprocess.run(check_cmd, capture_output=True, text=True, timeout=15)
                cmd_ok = res.returncode == 0
                cmd_detail = "OK" if cmd_ok else (res.stderr.strip() or res.stdout.strip() or f"exit {res.returncode}")

        tool_rows.append({"tool": tool_id, "name": cfg.get("name", tool_id), "auth_type": auth_type, "cmd_ok": cmd_ok, "cmd_detail": cmd_detail, "auth": auth_info})

    host_rows = []
    for host_name, hcfg in hosts_cfg.get("hosts", {}).items():
        if hcfg.get("role") == "local":
            host_rows.append({"host": host_name, "role": "local", "ok": True, "detail": "Equipo local activo"})
        else:
            ping = ssh_engine.run_remote(host_name, "echo ok && which nlm rclone || true", dry_run=dry_run)
            host_rows.append({"host": host_name, "role": hcfg.get("role", "remote"), "ok": ping.get("ok", False), "detail": "dry-run" if dry_run else (ping.get("stdout") or ping.get("stderr") or "SSH error")})

    return {"tools": tool_rows, "hosts": host_rows}
