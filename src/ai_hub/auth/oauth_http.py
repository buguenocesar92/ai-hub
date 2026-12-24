import shutil


class OAuthHttpAuth:
    def status(self, tool_id: str, cfg: dict) -> dict:
        cli_cmd = cfg.get("cli_cmd")
        return {
            "auth_type": "oauth_http",
            "tool": tool_id,
            "cli_cmd": cli_cmd,
            "cli_available": bool(cli_cmd and shutil.which(cli_cmd)),
            "mcp_url": cfg.get("mcp_url"),
            "supports_profile": bool(cfg.get("supports_profile", False)),
        }
