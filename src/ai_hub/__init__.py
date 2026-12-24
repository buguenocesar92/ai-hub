"""ai-hub: CLI + MCP + Skills unificado para infraestructura híbrida."""

from ai_hub.config import (  # noqa: F401 - reexporta la API pública
    CONFIG_DIR,
    ROOT_DIR,
    SKILLS_DIR,
    load_yaml,
    load_yaml_file,
    save_yaml,
)

__all__ = [
    "CONFIG_DIR",
    "ROOT_DIR",
    "SKILLS_DIR",
    "load_yaml",
    "load_yaml_file",
    "save_yaml",
]
