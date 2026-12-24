import os
import shutil


class ApiKeyAuth:
    def status(self, tool_id: str, cfg: dict) -> dict:
        env_var = cfg.get("env_var", "")
        cli_cmd = cfg.get("cli_cmd")
        return {
            "auth_type": "api_key",
            "tool": tool_id,
            "env_var": env_var,
            "env_set": bool(env_var and os.environ.get(env_var)),
            "cli_cmd": cli_cmd,
            "cli_available": bool(cli_cmd and shutil.which(cli_cmd)),
            "mcp_url": cfg.get("mcp_url"),
        }
