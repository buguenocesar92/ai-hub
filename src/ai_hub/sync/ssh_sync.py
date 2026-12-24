from pathlib import Path
import subprocess


class SSHSyncEngine:
    def __init__(self, hosts_cfg: dict):
        self.hosts = hosts_cfg.get("hosts", {})

    def get_ssh_target(self, host_name: str) -> str | None:
        host = self.hosts.get(host_name)
        if not host:
            raise KeyError(f"Host no encontrado en hosts.yaml: {host_name}")
        return host.get("ssh_target")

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

    def copy_file(self, src_local: str, dst_remote: str, host_name: str, mode: str = "0600", dry_run: bool = False) -> dict:
        target = self.get_ssh_target(host_name)
        src_path = Path(src_local).expanduser()
        if not target:
            return {"host": host_name, "mode": "local", "src": str(src_path), "dst": dst_remote, "dry_run": dry_run}
        remote_cmd = f'mkdir -p "$(dirname "{dst_remote}")" && cat > "{dst_remote}" && chmod {mode} "{dst_remote}"'
        cmd = ["ssh", "-o", "BatchMode=yes", target, remote_cmd]
        if dry_run:
            return {"host": host_name, "ssh_target": target, "pipe_from": str(src_path), "remote_dst": dst_remote, "chmod": mode, "dry_run": True, "ok": src_path.exists()}
        if not src_path.exists():
            return {"host": host_name, "ok": False, "error": f"Archivo origen no existe: {src_path}"}
        with src_path.open("rb") as f:
            res = subprocess.run(cmd, stdin=f, capture_output=True, text=True)
        return {"host": host_name, "ssh_target": target, "remote_dst": dst_remote, "returncode": res.returncode, "ok": res.returncode == 0, "stderr": res.stderr.strip()}
