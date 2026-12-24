"""Rutas, carga y escritura segura de la configuración de ai-hub.

La escritura es atómica (archivo temporal + `os.replace`) para que un fallo a
medio nunca deje un `tools.yaml` truncado: ese archivo es la fuente de verdad
de las herramientas declaradas.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Any

import yaml

ROOT_DIR = Path(__file__).resolve().parents[2]
CONFIG_DIR = ROOT_DIR / "config"
SKILLS_DIR = ROOT_DIR / "skills"

#: Archivos de configuración conocidos y su nombre de clave raíz.
CONFIG_FILES = {
    "tools.yaml": "tools",
    "hosts.yaml": "hosts",
    "pipelines.yaml": "pipelines",
}


def config_path(filename: str) -> Path:
    """Ruta de un archivo de configuración dentro de `config/`."""
    return CONFIG_DIR / filename


def load_yaml_file(path: str | Path) -> dict:
    """Carga un YAML desde una ruta arbitraria; devuelve `{}` si está vacío."""
    p = Path(path)
    if not p.exists():
        return {}
    with p.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def load_yaml(filename: str) -> dict:
    """Carga un YAML de `config/`."""
    return load_yaml_file(config_path(filename))


def dump_yaml(data: dict) -> str:
    """Serializa a YAML conservando el orden de las claves y el unicode."""
    return yaml.safe_dump(data, sort_keys=False, allow_unicode=True, default_flow_style=False)


def save_yaml(filename: str, data: dict, mode: int = 0o644) -> Path:
    """Escribe un YAML de `config/` de forma atómica.

    Se escribe en un temporal del mismo directorio y se renombra con
    `os.replace`, que es atómico dentro del mismo sistema de archivos: un
    lector concurrente ve la versión anterior o la nueva, nunca una mezcla.
    """
    target = config_path(filename)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = dump_yaml(data)
    fd, tmp_name = tempfile.mkstemp(dir=str(target.parent), prefix=f".{target.name}.", suffix=".tmp")
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(payload)
        os.chmod(tmp, mode)
        os.replace(tmp, target)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return target


def upsert_entry(filename: str, section: str, key: str, value: dict) -> Path:
    """Inserta o actualiza `section[key]` en un YAML de `config/`.

    No pisa las entradas ajenas: lee el archivo, cambia solo la clave pedida y
    vuelve a escribirlo completo.
    """
    data = load_yaml(filename)
    root = data.setdefault(section, {})
    if not isinstance(root, dict):
        raise ValueError(f"'{section}' en {filename} no es un mapa")
    root[key] = value
    return save_yaml(filename, data)


def remove_entry(filename: str, section: str, key: str) -> tuple[bool, Path]:
    """Elimina `section[key]`. Devuelve (existía, ruta escrita)."""
    data = load_yaml(filename)
    root = data.get(section)
    if not isinstance(root, dict) or key not in root:
        return False, config_path(filename)
    del root[key]
    return True, save_yaml(filename, data)


def secrets_dir() -> Path:
    """Carpeta de credenciales del hub (0700). Nunca dentro del repo."""
    override = os.environ.get("AI_HUB_SECRETS_DIR")
    path = Path(override).expanduser() if override else Path("~/.config/ai-hub/secrets").expanduser()
    path.mkdir(parents=True, exist_ok=True)
    try:
        path.chmod(0o700)
    except OSError:
        pass
    return path


def env_file(tool_id: str) -> Path:
    """Archivo `.env` (600) donde vive la clave de una herramienta."""
    path = secrets_dir() / f"{tool_id}.env"
    return path


def write_secret(tool_id: str, key: str, value: str) -> Path:
    """Guarda un secreto en el archivo `.env` de la herramienta, con modo 600.

    El valor nunca se imprime ni se escribe dentro del repo.
    """
    path = env_file(tool_id)
    lines: list[str] = []
    if path.exists():
        lines = [ln for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    kept = [ln for ln in lines if not ln.startswith(f"{key}=")]
    kept.append(f"{key}={value}")
    path.write_text("\n".join(kept) + "\n", encoding="utf-8")
    try:
        path.chmod(0o600)
    except OSError:
        pass
    return path


def read_secret(tool_id: str, key: str) -> str | None:
    """Lee un secreto guardado. Devuelve `None` si no está."""
    path = env_file(tool_id)
    if not path.exists():
        return None
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith(f"{key}="):
            return line.split("=", 1)[1].strip()
    return None


def secret_is_set(tool_id: str, key: str) -> bool:
    """¿Está el secreto guardado? No devuelve el valor, solo el hecho."""
    return read_secret(tool_id, key) is not None


def any_extra(value: Any) -> Any:
    """Devuelve el valor tal cual (placeholder para serialización uniforme)."""
    return value
