"""Motor de pipelines: pasos que ejecutan trabajo real y se encadenan.

Un pipeline es una lista de pasos; cada paso declara `tool`, `action` y, si
hace falta, `params`. Las acciones viven en un registro (`STEP_HANDLERS`) para
que añadir una sea agregar una función, no tocar el motor.

Seguridad:
- `--dry-run` no ejecuta nada: devuelve el argv que se ejecutaría.
- Los secretos se leen del almacén del hub y se pasan por el entorno del
  subproceso o por una cabecera: nunca por argv, ni en el detalle, ni en el log.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
from concurrent.futures import ThreadPoolExecutor, as_completed
import shlex
import subprocess
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable

from ai_hub import config
from ai_hub.auth.common import redact

#: Hosts a los que se puede enviar la clave de una API. La clave viaja en una
#: cabecera: mandarla a otro host sería filtrarla.
ALLOWED_API_HOSTS = {"api.heygen.com"}

#: Ejecutables que un pipeline puede usar para redactar, con sus argumentos
#: fijos. Lista blanca: un ejecutable cualquiera interpretaría el prompt
#: con otra semántica (y `-p` no significa lo mismo en todos).
_ALLOWED_EXECUTABLES: dict[str, list[str]] = {
    "claude": ["-p"],
    "codex": ["exec", "-"],
    "gemini-ask": [],
}

#: Tiempo máximo por defecto de un paso.
DEFAULT_TIMEOUT = 60
#: Tiempo máximo de los pasos que descargan o generan cosas.
LONG_TIMEOUT = 180
#: Redactar con un modelo takes minutes: va aparte del resto.
DRAFT_TIMEOUT = 900
#: Tope del prompt enviado al modelo. El contexto real puede ser enorme y el
#: modelo se demora; al truncar se marca el corte para que no crea que vio todo.
MAX_PROMPT_CHARS = 12000

#: Plantilla de interpolación: `{{steps.<paso>.<campo>}}` o `{{params.<clave>}}`.
_TEMPLATE = re.compile(r"\{\{([^{}]+)\}\}")


# --------------------------------------------------------------------------- #
# utilidades
# --------------------------------------------------------------------------- #
def _run(
    argv: list[str],
    timeout: int = DEFAULT_TIMEOUT,
    env: dict[str, str] | None = None,
    stdin: str | None = None,
) -> dict[str, Any]:
    """Ejecuta un argv y devuelve un resumen (nunca imprime nada)."""
    try:
        res = subprocess.run(
            argv,
            capture_output=True,
            text=True,
            timeout=timeout,
            env=env,
            input=stdin,
        )
    except FileNotFoundError:
        return {"ok": False, "returncode": 127, "stdout": "", "stderr": f"binario no encontrado: {argv[0]}"}
    except subprocess.TimeoutExpired:
        return {"ok": False, "returncode": 124, "stdout": "", "stderr": f"timeout tras {timeout}s"}
    except OSError as exc:
        return {"ok": False, "returncode": 1, "stdout": "", "stderr": f"{type(exc).__name__}: {exc}"}
    return {
        "ok": res.returncode == 0,
        "returncode": res.returncode,
        "stdout": redact(res.stdout.strip()),
        "stderr": redact(res.stderr.strip()),
    }


def _directorios_de_salida() -> list[Path]:
    """Directorios donde un pipeline puede dejar un archivo generado."""
    override = os.environ.get("AI_HUB_OUTPUT_DIR")
    bases = [
        Path.cwd(),
        Path(tempfile.gettempdir()),
        Path("~/.cache/ai-hub").expanduser(),
    ]
    if override:
        bases.insert(0, Path(override).expanduser())
    return bases


def _ruta_de_salida_segura(valor: str) -> tuple[Path | None, str]:
    """Resuelve la ruta de salida y la confina a los directorios permitidos.

    Devuelve `(ruta, "")` si es válida, o `(None, motivo)` si se sale del
    perímetro: un `out` tomado de un parámetro no puede escribir fuera.
    """
    destino = Path(str(valor)).expanduser()
    try:
        destino = destino.resolve()
    except OSError as exc:
        return None, f"no se pudo resolver la ruta: {exc}"
    for base in _directorios_de_salida():
        try:
            base_resuelto = base.resolve()
        except OSError:
            continue
        if destino == base_resuelto or base_resuelto in destino.parents:
            break
    else:
        permitidos = ", ".join(str(b) for b in _directorios_de_salida())
        return None, f"la ruta de salida está fuera de los directorios permitidos ({permitidos})"
    if destino.is_symlink():
        return None, "la ruta de salida es un enlace simbólico: se rechaza"
    return destino, ""


def _api_base(params: dict) -> str:
    """Valida la base de la API antes de enviarle una clave.

    Solo HTTPS y solo los hosts declarados: mandar la clave a un host
    elegido por un config manipulado sería filtrarla.
    """
    from urllib.parse import urlparse

    base = params.get("api_base") or "https://api.heygen.com/v3"
    parsed = urlparse(base)
    if parsed.scheme != "https" or parsed.hostname not in ALLOWED_API_HOSTS:
        raise ValueError(f"base de API no permitida: {base}")
    return base.rstrip("/")


def _parse_ref(text: str) -> tuple[str, str | None, str] | None:
    """Parte una referencia `{{steps.<paso>.<campo>}}` o `{{params.<clave>}}`."""
    match = _TEMPLATE.fullmatch(text.strip())
    if not match:
        return None
    parts = [p.strip() for p in match.group(1).split(".")]
    if len(parts) == 2:
        return parts[0], None, parts[1]
    if len(parts) == 3:
        return parts[0], parts[1], parts[2]
    return None


def _resolver_una_pasada(value: str, results: dict[str, dict]) -> tuple[str | None, bool]:
    """Resuelve las plantillas de una cadena en una sola pasada."""
    ref = _parse_ref(value)
    if ref:
        source, name, field = ref
        step = results.get(name if name is not None else source)
        if not step:
            # un parámetro de línea de comando que no viene toma el valor por
            # defecto de la acción; un paso que no existe es un error
            if source == "params" and name is None:
                return None, True
            return None, False
        out = step.get("output") or {}
        if field not in out:
            if source == "params" and name is None:
                return None, True
            return None, False
        resolved = out[field]
        # una lista o un mapa no sirven como valor de un parámetro
        if isinstance(resolved, (list, dict, tuple, set)):
            return None, False
        return str(resolved), True

    def _sub(match: re.Match[str]) -> str:
        nuevo, ok = _resolver_una_pasada(match.group(0), results)
        return nuevo if ok and nuevo is not None else match.group(0)

    return _TEMPLATE.sub(_sub, value), True


def _resolve(value: Any, results: dict[str, dict]) -> Any:
    """Sustituye `{{steps.<paso>.<campo>}}` por el valor del paso anterior.

    Se resuelve en varias pasadas: un parámetro de línea de comando puede
    traer dentro la referencia a un paso anterior (`--param prompt="{{steps.X.y}}"`).

    Devuelve `(valor, resuelto)`: si la plantilla no se puede resolver, el
    valor queda como `None` y `resuelto` es False.
    """
    if isinstance(value, str):
        texto = value
        for _ in range(3):
            nuevo, ok = _resolver_una_pasada(texto, results)
            if not ok:
                return None, False
            if nuevo is None:
                return None, True
            if nuevo == texto:
                break
            texto = nuevo
        return texto, True
    if isinstance(value, dict):
        resolved = True
        out_dict = {}
        for key, item in value.items():
            out_dict[key], ok = _resolve(item, results)
            resolved = resolved and ok
        return out_dict, resolved
    if isinstance(value, list):
        resolved = True
        out_list = []
        for item in value:
            new_item, ok = _resolve(item, results)
            out_list.append(new_item)
            resolved = resolved and ok
        return out_list, resolved
    return value, True


def _require(params: dict, *names: str) -> str | None:
    """Devuelve el primer parámetro obligatorio que falta."""
    for name in names:
        value = params.get(name)
        if value in (None, "", [], {}):
            return name
    return None


# --------------------------------------------------------------------------- #
# acciones
# --------------------------------------------------------------------------- #
def _action_check(ctx: dict) -> dict:
    """Ejecuta el `check_cmd` de la herramienta."""
    cmd = ctx["tool_cfg"].get("check_cmd")
    if not cmd:
        return {"ok": False, "detail": "la herramienta no declara check_cmd", "cmd": None}
    argv = list(cmd)
    if ctx["dry_run"]:
        return {"ok": True, "cmd": argv, "dry_run": True, "detail": "dry-run"}
    res = _run(argv, timeout=DEFAULT_TIMEOUT)
    detail = "OK" if res["ok"] else (res["stderr"] or res["stdout"] or f"exit {res['returncode']}")
    return {"ok": res["ok"], "cmd": argv, "detail": detail, "output": {"returncode": res["returncode"]}}


def _action_doctor(ctx: dict) -> dict:
    """Ejecuta el diagnóstico completo."""
    from ai_hub.doctor import run_doctor

    if ctx["dry_run"]:
        return {"ok": True, "cmd": ["ai-hub", "doctor", "--json"], "dry_run": True, "detail": "dry-run"}
    report = run_doctor(ctx["tools"], config.load_yaml("hosts.yaml"))
    summary = report.get("summary", {})
    return {
        "ok": True,
        "cmd": ["ai-hub", "doctor"],
        "detail": f"{summary.get('ready', 0)}/{summary.get('total', 0)} herramientas listas",
        "output": {"summary": summary},
    }


def _action_rclone_ls(ctx: dict) -> dict:
    """Lista los archivos de un remoto de Drive.

    Usa `lsf` (archivos) y no `lsd` (directorios): las carpetas del workspace
    guardan documentos, no subcarpetas.
    """
    remote = ctx["params"].get("remote")
    if not remote:
        return {"ok": False, "detail": "falta el parámetro 'remote'", "cmd": None}
    path = ctx["params"].get("path") or ""
    argv = ["rclone", "lsf", f"{remote}{path}"]
    if ctx["dry_run"]:
        return {"ok": True, "cmd": argv, "dry_run": True, "detail": "dry-run"}
    res = _run(argv, timeout=LONG_TIMEOUT)
    return {
        "ok": res["ok"],
        "cmd": argv,
        "detail": res["stderr"] if not res["ok"] else f"{len(res['stdout'].splitlines())} entradas",
        "output": {"entries": res["stdout"].splitlines()},
    }


def _action_rclone_copy(ctx: dict) -> dict:
    """Copia archivos de un remoto a otro (o al disco local)."""
    missing = _require(ctx["params"], "src", "dst")
    if missing:
        return {"ok": False, "detail": f"falta el parámetro '{missing}'", "cmd": None}
    argv = ["rclone", "copy", ctx["params"]["src"], ctx["params"]["dst"]]
    for flag in ("include", "exclude"):
        for value in ctx["params"].get(flag) or []:
            argv += [f"--{flag}", value]
    if ctx["dry_run"]:
        return {"ok": True, "cmd": argv, "dry_run": True, "detail": "dry-run"}
    res = _run(argv, timeout=LONG_TIMEOUT)
    return {
        "ok": res["ok"],
        "cmd": argv,
        "detail": res["stderr"] if not res["ok"] else "copiado",
        "output": {"copied": res["stdout"].splitlines()},
    }


def _action_rclone_move(ctx: dict) -> dict:
    """Mueve archivos dentro de Drive (o desde Drive)."""
    missing = _require(ctx["params"], "src", "dst")
    if missing:
        return {"ok": False, "detail": f"falta el parámetro '{missing}'", "cmd": None}
    argv = ["rclone", "move", ctx["params"]["src"], ctx["params"]["dst"]]
    if ctx["dry_run"]:
        return {"ok": True, "cmd": argv, "dry_run": True, "detail": "dry-run"}
    res = _run(argv, timeout=LONG_TIMEOUT)
    return {"ok": res["ok"], "cmd": argv, "detail": res["stderr"] if not res["ok"] else "movido"}


def _action_nlm_source_add(ctx: dict) -> dict:
    """Agrega una fuente a un cuaderno de NotebookLM.

    Sintaxis real: `nlm source add {notebook} --url|--drive|--file|--text`.
    """
    params = ctx["params"]
    notebook = params.get("notebook")
    if not notebook:
        return {"ok": False, "detail": "falta el parámetro 'notebook'", "cmd": None}
    argv = ["nlm", "source", "add", notebook]
    source_kind = None
    for kind, flag in (("url", "--url"), ("drive", "--drive"), ("file", "--file"), ("text", "--text")):
        value = params.get(kind)
        if value:
            argv += [flag, value]
            source_kind = kind
    if not source_kind:
        return {"ok": False, "detail": "falta la fuente: usa 'url', 'drive', 'file' o 'text'", "cmd": None}
    if params.get("wait"):
        argv.append("--wait")
    if ctx["dry_run"]:
        return {"ok": True, "cmd": argv, "dry_run": True, "detail": "dry-run"}
    res = _run(argv, timeout=LONG_TIMEOUT)
    return {
        "ok": res["ok"],
        "cmd": argv,
        "detail": res["stderr"] if not res["ok"] else (res["stdout"] or "fuente agregada"),
        "output": {"source_kind": source_kind, "notebook": notebook},
    }


def _action_nlm_query(ctx: dict) -> dict:
    """Consulta a un cuaderno de NotebookLM.

    Sintaxis real: `nlm query notebook {notebook} {question}`.
    """
    params = ctx["params"]
    notebook = params.get("notebook")
    question = params.get("question")
    missing = _require(params, "notebook", "question")
    if missing:
        return {"ok": False, "detail": f"falta el parámetro '{missing}'", "cmd": None}
    argv = ["nlm", "query", "notebook", notebook, question]
    if params.get("json", True):
        argv.append("--json")
    if ctx["dry_run"]:
        return {"ok": True, "cmd": argv, "dry_run": True, "detail": "dry-run"}
    res = _run(argv, timeout=LONG_TIMEOUT)
    answer = res["stdout"]
    parsed: Any = answer
    texto = answer
    if res["ok"]:
        try:
            parsed = json.loads(answer)
        except (ValueError, TypeError):
            parsed = answer
        if isinstance(parsed, dict):
            # la respuesta del cuaderno es un objeto: para interpolar va el texto
            texto = str(parsed.get("answer", answer))
    return {
        "ok": res["ok"],
        "cmd": argv,
        "detail": res["stderr"] if not res["ok"] else "respuesta obtenida",
        "output": {"answer": texto, "raw": parsed, "notebook": notebook},
    }


def _action_nlm_sync(ctx: dict) -> dict:
    """Re-sincroniza las fuentes de Drive de un cuaderno.

    Sintaxis real: `nlm sync sources {notebook} --confirm`.
    """
    notebook = ctx["params"].get("notebook")
    if not notebook:
        return {"ok": False, "detail": "falta el parámetro 'notebook'", "cmd": None}
    argv = ["nlm", "sync", "sources", notebook, "--confirm"]
    if ctx["dry_run"]:
        return {"ok": True, "cmd": argv, "dry_run": True, "detail": "dry-run"}
    res = _run(argv, timeout=LONG_TIMEOUT)
    return {
        "ok": res["ok"],
        "cmd": argv,
        "detail": res["stderr"] if not res["ok"] else (res["stdout"] or "sincronizado"),
        "output": {"notebook": notebook},
    }


def _action_canva_export(ctx: dict) -> dict:
    """Exporta un diseño de Canva.

    El MCP de Canva no exporta por línea de comandos: esta acción usa la CLI
    oficial (`@canva/cli`). Sin CLI, la alternativa es el MCP.
    """
    design_id = ctx["params"].get("design_id")
    if not design_id:
        return {"ok": False, "detail": "falta el parámetro 'design_id'", "cmd": None}
    fmt = ctx["params"].get("format") or "png"
    argv = ["canva", "api", "designs", "export", design_id, "--format", fmt]
    out = ctx["params"].get("out")
    if out:
        argv += ["--out", out]
    if not shutil.which("canva"):
        return {
            "ok": False,
            "cmd": argv,
            "detail": "la CLI de Canva no está instalada (npm i -g @canva/cli): usa el MCP canva",
        }
    if ctx["dry_run"]:
        return {"ok": True, "cmd": argv, "dry_run": True, "detail": "dry-run"}
    res = _run(argv, timeout=LONG_TIMEOUT)
    return {
        "ok": res["ok"],
        "cmd": argv,
        "detail": res["stderr"] if not res["ok"] else "exportado",
        "output": {"design_id": design_id, "format": fmt, "out": out},
    }


def _action_heygen_video(ctx: dict) -> dict:
    """Genera un video en HeyGen.

    Con la CLI `heygen` si está; si no, por la API REST v3 con la clave
    guardada en el hub. La clave viaja en la cabecera, nunca en el argv.
    """
    params = ctx["params"]
    script = params.get("script")
    if not script:
        return {"ok": False, "detail": "falta el parámetro 'script'", "cmd": None}
    tool_id = ctx["tool_id"]
    duration = int(params.get("duration") or 5)
    aspect = params.get("aspect_ratio") or "16:9"

    if shutil.which("heygen"):
        argv = ["heygen", "video", "create", "--script", script, "--duration", str(duration)]
        if params.get("avatar_id"):
            argv += ["--avatar", params["avatar_id"]]
        if params.get("voice_id"):
            argv += ["--voice", params["voice_id"]]
        if ctx["dry_run"]:
            return {"ok": True, "cmd": argv, "dry_run": True, "detail": "dry-run"}
        res = _run(argv, timeout=LONG_TIMEOUT)
        return {
            "ok": res["ok"],
            "cmd": argv,
            "detail": res["stderr"] if not res["ok"] else (res["stdout"] or "video generado"),
            "output": {"stdout": res["stdout"]},
        }

    key = config.read_secret(tool_id, params.get("env_var") or "HEYGEN_API_KEY")
    if not key:
        key = params.get("api_key")
    if not key:
        return {
            "ok": False,
            "cmd": None,
            "detail": "no hay CLI de HeyGen ni clave guardada: ejecuta 'ai-hub auth login heygen'",
        }
    base = params.get("api_base") or "https://api.heygen.com/v3"
    try:
        base = _api_base(params)
    except ValueError as exc:
        return {"ok": False, "cmd": None, "detail": str(exc)}
    body = {
        "model": params.get("model") or "heygen-video-1",
        "mode": "text_to_video",
        "prompt": script,
        "duration": duration,
        "aspect_ratio": aspect,
    }
    if ctx["dry_run"]:
        return {
            "ok": True,
            "cmd": ["curl", "-X", "POST", f"{base}/models/videos"],
            "dry_run": True,
            "detail": "dry-run",
        }
    request = urllib.request.Request(
        f"{base}/models/videos",
        data=json.dumps(body).encode("utf-8"),
        headers={"X-Api-Key": key, "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=LONG_TIMEOUT) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body_text = exc.read().decode("utf-8", "replace")[:300]
        return {
            "ok": False,
            "cmd": ["curl", "-X", "POST", f"{base}/models/videos"],
            "detail": f"la API de HeyGen respondió {exc.code}: {body_text}",
        }
    except (urllib.error.URLError, TimeoutError, ValueError) as exc:
        return {"ok": False, "cmd": ["curl", "-X", "POST", f"{base}/models/videos"], "detail": f"fallo de red: {exc}"}
    video_id = (payload.get("data") or {}).get("video_id")
    return {
        "ok": True,
        "cmd": ["curl", "-X", "POST", f"{base}/models/videos"],
        "detail": "video en cola",
        "output": {"video_id": video_id, "payload": payload},
    }


def _action_heygen_download(ctx: dict) -> dict:
    """Descarga el video ya generado por la API REST v3 de HeyGen."""
    params = ctx["params"]
    video_id = params.get("video_id")
    out = params.get("out")
    missing = _require(params, "video_id", "out")
    if missing:
        return {"ok": False, "detail": f"falta el parámetro '{missing}'", "cmd": None}
    tool_id = ctx["tool_id"]
    key = config.read_secret(tool_id, params.get("env_var") or "HEYGEN_API_KEY")
    if not key:
        return {
            "ok": False,
            "cmd": None,
            "detail": "no hay clave de HeyGen guardada: ejecuta 'ai-hub auth login heygen'",
        }
    base = params.get("api_base") or "https://api.heygen.com/v3"
    try:
        base = _api_base(params)
    except ValueError as exc:
        return {"ok": False, "cmd": None, "detail": str(exc)}
    url = f"{base}/videos/{video_id}"
    cmd = ["curl", "-H", "X-Api-Key: ***", url]
    if ctx["dry_run"]:
        return {"ok": True, "cmd": cmd, "dry_run": True, "detail": "dry-run"}
    request = urllib.request.Request(url, headers={"X-Api-Key": key}, method="GET")
    try:
        with urllib.request.urlopen(request, timeout=LONG_TIMEOUT) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return {
            "ok": False,
            "cmd": cmd,
            "detail": f"la API de HeyGen respondió {exc.code}: {exc.read().decode('utf-8', 'replace')[:200]}",
        }
    except (urllib.error.URLError, TimeoutError, ValueError) as exc:
        return {"ok": False, "cmd": cmd, "detail": f"fallo de red: {exc}"}
    data = payload.get("data") if isinstance(payload, dict) else {}
    video_url = (data or {}).get("video_url") or (payload.get("video_url") if isinstance(payload, dict) else None)
    if not video_url:
        return {"ok": False, "cmd": cmd, "detail": "la API no devolvió una URL de video todavía"}
    destino, motivo = _ruta_de_salida_segura(out)
    if destino is None:
        return {"ok": False, "cmd": cmd, "detail": motivo}
    destino.parent.mkdir(parents=True, exist_ok=True)
    try:
        with urllib.request.urlopen(video_url, timeout=LONG_TIMEOUT) as response:
            datos = response.read()
        descriptor = os.open(destino, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
        with os.fdopen(descriptor, "wb") as f:
            f.write(datos)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return {"ok": False, "cmd": cmd, "detail": f"no se pudo descargar el video: {exc}"}
    return {
        "ok": True,
        "cmd": cmd,
        "detail": f"video descargado a {destino}",
        "output": {"video_id": video_id, "path": str(destino)},
    }


def _action_draft_report(ctx: dict) -> dict:
    """Redacta un documento con un LLM de línea de comandos.

    No hay shell y el ejecutable es de lista blanca: un parámetro del usuario
    nunca se interpreta como comando. El prompt viaja por stdin, para que no
    quede en el argv ni en el informe del paso.
    """
    params = ctx["params"]
    prompt = params.get("prompt")
    out = params.get("out")
    missing = _require(params, "prompt", "out")
    if missing:
        return {"ok": False, "detail": f"falta el parámetro '{missing}'", "cmd": None}
    executable = str(params.get("executable") or "claude")
    if executable not in _ALLOWED_EXECUTABLES:
        return {
            "ok": False,
            "detail": f"ejecutable no permitido: {executable!r} (admitidos: {', '.join(sorted(_ALLOWED_EXECUTABLES))})",
            "cmd": None,
        }
    argv = [executable, *_ALLOWED_EXECUTABLES[executable]]
    if ctx["dry_run"]:
        return {"ok": True, "cmd": argv, "dry_run": True, "detail": "dry-run"}
    if not shutil.which(executable):
        return {"ok": False, "cmd": argv, "detail": f"el ejecutable '{executable}' no está en el PATH"}
    texto = str(prompt)
    if len(texto) > MAX_PROMPT_CHARS:
        texto = texto[:MAX_PROMPT_CHARS] + (
            "\n\n[NOTA: el contexto anterior fue truncado por longitud. "
            "Si falta información, dilo en vez de suponerla.]"
        )
    res = _run(argv, timeout=DRAFT_TIMEOUT, stdin=texto)
    if not res["ok"]:
        return {"ok": False, "cmd": argv, "detail": res["stderr"] or "el modelo no devolvió salida"}
    destino, motivo = _ruta_de_salida_segura(out)
    if destino is None:
        return {"ok": False, "cmd": argv, "detail": motivo}
    destino.parent.mkdir(parents=True, exist_ok=True)
    try:
        # O_NOFOLLOW: no se sigue un enlace simbólico puesto en el camino
        descriptor = os.open(destino, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    except OSError as exc:
        return {"ok": False, "cmd": argv, "detail": f"no se pudo escribir el documento: {exc}"}
    with os.fdopen(descriptor, "w", encoding="utf-8") as f:
        f.write(res["stdout"] + "\n")
    return {
        "ok": True,
        "cmd": argv,
        "detail": f"documento escrito en {destino}",
        "output": {"path": str(destino)},
    }


def _action_shell(ctx: dict) -> dict:
    """Ejecuta un comando explícito del config del usuario.

    Es una vía de escape: el comando viene del config local, que es de confianza.
    Para contenido que venga de un parámetro, usar `draft_report`, que no usa shell.
    """
    command = ctx["params"].get("command")
    if not command:
        return {"ok": False, "detail": "falta el parámetro 'command'", "cmd": None}
    argv = ["bash", "-lc", command]
    if ctx["dry_run"]:
        return {"ok": True, "cmd": argv, "dry_run": True, "detail": "dry-run"}
    res = _run(argv, timeout=LONG_TIMEOUT)
    return {
        "ok": res["ok"],
        "cmd": argv,
        "detail": res["stderr"] if not res["ok"] else "OK",
        "output": {"stdout": res["stdout"], "stderr": res["stderr"]},
    }


STEP_HANDLERS: dict[str, Callable[[dict], dict]] = {
    "check": _action_check,
    "doctor": _action_doctor,
    "rclone_ls": _action_rclone_ls,
    "rclone_copy": _action_rclone_copy,
    "rclone_move": _action_rclone_move,
    "nlm_source_add": _action_nlm_source_add,
    "nlm_query": _action_nlm_query,
    "nlm_sync": _action_nlm_sync,
    "canva_export": _action_canva_export,
    "heygen_video": _action_heygen_video,
    "heygen_download": _action_heygen_download,
    "draft_report": _action_draft_report,
    "shell": _action_shell,
}


# --------------------------------------------------------------------------- #
# motor
# --------------------------------------------------------------------------- #
def _execute_step(
    step: dict,
    tools: dict,
    only_set: set[str] | None,
    results_snapshot: dict[str, dict],
    dry_run: bool,
    extra_params: dict | None,
) -> dict:
    step_name = step.get("name", "step")
    tool_id = step.get("tool")
    action = step.get("action", "check")

    if only_set is not None and step_name not in only_set:
        return {
            "step": step_name,
            "tool": tool_id,
            "action": action,
            "ok": True,
            "skipped": True,
            "detail": "omitido por --only",
            "cmd": None,
            "output": {},
        }

    # Soporte para pasos con `cmd:` directo (ej. carril de vectorización)
    if step.get("cmd") and action not in STEP_HANDLERS:
        raw_cmd = step["cmd"]
        cmd = raw_cmd if isinstance(raw_cmd, list) else shlex.split(raw_cmd)
        if not shutil.which(cmd[0]):
            return {
                "step": step_name,
                "tool": tool_id,
                "action": action,
                "ok": False,
                "skipped": False,
                "detail": f"no instalado: {cmd[0]}",
                "cmd": " ".join(cmd),
                "output": {},
            }
        if dry_run:
            return {
                "step": step_name,
                "tool": tool_id,
                "action": action,
                "ok": True,
                "skipped": False,
                "dry_run": True,
                "detail": "dry-run",
                "cmd": " ".join(cmd),
                "output": {},
            }
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        return {
            "step": step_name,
            "tool": tool_id,
            "action": action,
            "ok": res.returncode == 0,
            "skipped": False,
            "detail": "OK" if res.returncode == 0 else (res.stderr.strip() or res.stdout.strip() or f"exit {res.returncode}"),
            "cmd": " ".join(cmd),
            "output": {"stdout": res.stdout.strip()},
        }

    tool_cfg = tools.get(tool_id) or {}
    resolved_params, resolved = _resolve(step.get("params") or {}, results_snapshot)
    if not resolved:
        return {
            "step": step_name,
            "tool": tool_id,
            "action": action,
            "ok": False,
            "skipped": False,
            "detail": "no se pudo resolver un parámetro desde un paso anterior",
            "cmd": None,
            "output": {},
        }

    handler = STEP_HANDLERS.get(action)
    if handler is None:
        return {
            "step": step_name,
            "tool": tool_id,
            "action": action,
            "ok": False,
            "skipped": False,
            "detail": f"acción desconocida: {action}",
            "cmd": None,
            "output": {},
        }

    if action != "doctor" and not tool_cfg:
        return {
            "step": step_name,
            "tool": tool_id,
            "action": action,
            "ok": False,
            "skipped": False,
            "detail": f"herramienta no declarada: {tool_id}",
            "cmd": None,
            "output": {},
        }

    ctx = {
        "tool_id": tool_id,
        "tool_cfg": tool_cfg,
        "step": step,
        "params": resolved_params,
        "dry_run": dry_run,
        "tools": tools,
        "results": results_snapshot,
        "extra": extra_params or {},
    }
    try:
        outcome = handler(ctx)
    except Exception as exc:  # noqa: BLE001 - un paso no debe tumbar el pipeline
        outcome = {"ok": False, "detail": f"{type(exc).__name__}: {exc}", "cmd": None, "output": {}}

    row = {
        "step": step_name,
        "tool": tool_id,
        "action": action,
        "ok": bool(outcome.get("ok")),
        "skipped": False,
        "detail": outcome.get("detail", ""),
        "cmd": outcome.get("cmd"),
        "output": outcome.get("output", {}),
    }
    if outcome.get("dry_run"):
        row["dry_run"] = True
    return row


def run_pipeline(
    pipeline_name: str,
    pipelines_cfg: dict,
    tools_cfg: dict,
    dry_run: bool = False,
    only: list[str] | None = None,
    params: dict | None = None,
) -> dict:
    """Ejecuta un pipeline (`steps:` secuencial o `stages:` con soporte paralelo)."""
    pipelines = pipelines_cfg.get("pipelines", {})
    if pipeline_name not in pipelines:
        raise KeyError(f"Pipeline no encontrado: {pipeline_name}. Disponibles: {list(pipelines.keys())}")

    pipe = pipelines[pipeline_name]
    tools = tools_cfg.get("tools", {})
    only_set = set(only) if only else None
    # `{{params.<clave>}}` apunta a los valores pasados por línea de comando
    results: dict[str, dict] = {"params": {"output": dict(params or {}), "ok": True, "skipped": True}}

    if "stages" not in pipe:
        step_results: list[dict] = []
        for step in pipe.get("steps", []):
            row = _execute_step(step, tools, only_set, results, dry_run, params)
            step_results.append(row)
            results[row["step"]] = row
        return {
            "pipeline": pipeline_name,
            "description": pipe.get("description", ""),
            "dry_run": dry_run,
            "ok": all(r["ok"] for r in step_results),
            "steps": step_results,
        }

    stage_results: list[dict] = []
    all_rows: list[dict] = []
    for stage in pipe.get("stages", []):
        stage_name = stage.get("name", "stage")
        mode = stage.get("mode", "sequential")
        steps = stage.get("steps", [])

        if mode == "parallel" and len(steps) > 1:
            snapshot = dict(results)
            rows: list[dict] = []
            with ThreadPoolExecutor(max_workers=len(steps)) as executor:
                futures = [
                    executor.submit(_execute_step, step, tools, only_set, snapshot, dry_run, params)
                    for step in steps
                ]
                for future in as_completed(futures):
                    row = future.result()
                    rows.append(row)
                    results[row["step"]] = row
        else:
            rows = []
            for step in steps:
                row = _execute_step(step, tools, only_set, results, dry_run, params)
                rows.append(row)
                results[row["step"]] = row

        stage_results.append({"stage": stage_name, "mode": mode, "ok": all(r["ok"] for r in rows), "steps": rows})
        all_rows.extend(rows)

    return {
        "pipeline": pipeline_name,
        "description": pipe.get("description", ""),
        "dry_run": dry_run,
        "ok": all(r["ok"] for r in all_rows),
        "stages": stage_results,
        "steps": all_rows,
    }
