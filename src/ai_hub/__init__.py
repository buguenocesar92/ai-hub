"""ai-hub: CLI + MCP + Skills unificado para infraestructura híbrida."""

from pathlib import Path
import yaml

ROOT_DIR = Path(__file__).resolve().parents[2]
CONFIG_DIR = ROOT_DIR / "config"


def load_yaml(filename: str) -> dict:
    path = CONFIG_DIR / filename
    with path.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}
