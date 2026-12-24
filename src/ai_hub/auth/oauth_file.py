from pathlib import Path
import socket


class OAuthFileAuth:
    @staticmethod
    def is_port_in_use(port: int) -> bool:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(0.2)
            return s.connect_ex(("127.0.0.1", port)) == 0

    def status(self, tool_id: str, cfg: dict) -> dict:
        local_path = Path(cfg.get("local_path", "")).expanduser()
        port = cfg.get("reconnect_port_check")
        return {
            "auth_type": "oauth_file",
            "tool": tool_id,
            "local_path": str(local_path),
            "exists": local_path.exists(),
            "mode_octal": oct(local_path.stat().st_mode & 0o777) if local_path.exists() else None,
            "reconnect_port": port,
            "reconnect_port_busy": self.is_port_in_use(int(port)) if port else False,
            "reconnect_port_hint": cfg.get("reconnect_port_hint"),
        }
