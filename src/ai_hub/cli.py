"""CLI de ai-hub: diagnóstico, sincronización, MCP, skills y pipelines."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

import typer
from rich.console import Console
from rich.table import Table
from typer.core import TyperGroup

from ai_hub import config, init as init_mod, skills as skills_mod, tools as tools_mod
from ai_hub.auth import AUTH_TYPES, get_auth_handler, login_tool
from ai_hub.doctor import run_doctor
from ai_hub.mcp.registrar import MCPRegistrar
from ai_hub.pipelines import run_pipeline
from ai_hub.sync.ssh_sync import SSHSyncEngine

app = typer.Typer(name="ai-hub", help="Navaja suiza CLI + MCP + Skills para infraestructura híbrida.")
console = Console()


class AuthGroup(TyperGroup):
    """Grupo que acepta `ai-hub auth <herramienta>` además de `ai-hub auth status <herramienta>`.

    El parser del grupo se come el primer argumento antes de buscar un
    subcomando; este grupo lo reescribe como `status` cuando el token no es un
    subcomando conocido.
    """

    def parse_args(self, ctx, args):
        if args and args[0] not in self.commands and not args[0].startswith("-"):
            args = ["status", *args]
        return super().parse_args(ctx, args)


auth_app = typer.Typer(
    name="auth",
    cls=AuthGroup,
    invoke_without_command=True,
    help="Estado e inicio de sesión por herramienta.",
)
tools_app = typer.Typer(name="tools", help="Alta y baja de herramientas en config/tools.yaml.")
skill_app = typer.Typer(name="skill", help="Skills del repo sincronizadas a los clientes de IA.")
app.add_typer(auth_app)
app.add_typer(tools_app)
app.add_typer(skill_app)


def _emit(payload: Any, as_json: bool) -> None:
    if as_json:
        print(json.dumps(payload, indent=2, ensure_ascii=False, default=str))


@app.command()
def doctor(
    dry_run: bool = typer.Option(False, "--dry-run", help="Simula comprobaciones."),
    as_json: bool = typer.Option(False, "--json", help="Salida JSON."),
):
    """Diagnóstico completo local y remoto."""
    report = run_doctor(config.load_yaml("tools.yaml"), config.load_yaml("hosts.yaml"), dry_run=dry_run)
    if as_json:
        _emit(report, True)
        return

    t_table = Table(title="Herramientas (ai-hub doctor)")
    for col in ("Tool", "Rol", "Auth", "Canal", "Estado", "Detalle"):
        t_table.add_column(col)
    for row in report["tools"]:
        ready = row.get("ready")
        state = "[green]LISTA[/green]" if ready else "[red]FALTA[/red]"
        t_table.add_row(
            row["tool"],
            row.get("role", ""),
            row["auth_type"],
            row.get("channel", ""),
            state,
            row.get("cmd_detail", ""),
        )
    console.print(t_table)

    h_table = Table(title="Hosts (ai-hub doctor)")
    for col in ("Host", "Rol", "Estado", "Detalle"):
        h_table.add_column(col)
    for h in report["hosts"]:
        h_table.add_row(h["host"], h["role"], "[green]OK[/green]" if h["ok"] else "[red]FAIL[/red]", h["detail"])
    console.print(h_table)

    summary = report.get("summary", {})
    if summary:
        console.print(
            f"[bold]Resumen:[/bold] {summary.get('ready', 0)} de {summary.get('total', 0)} herramientas listas para encadenar."
        )


@app.command()
def sync(
    host: str = typer.Option("xeon-x99", "--host", help="Host destino en hosts.yaml."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Simula operaciones SSH/pipe."),
    as_json: bool = typer.Option(False, "--json", help="Salida JSON."),
):
    """Sincroniza rclone.conf, skills y cookies locales (ejecutar desde ThinkPad)."""
    hosts_cfg = config.load_yaml("hosts.yaml")
    tools_cfg = config.load_yaml("tools.yaml")
    engine = SSHSyncEngine(hosts_cfg)

    rclone_cfg = tools_cfg.get("tools", {}).get("rclone", {}).get("auth_config", {})
    rclone_local = rclone_cfg.get("local_path", "~/.config/rclone/rclone.conf")
    rclone_remote = rclone_cfg.get("remote_path", "~/.config/rclone/rclone.conf")
    rclone_res = engine.copy_file(rclone_local, rclone_remote, host, mode="0600", dry_run=dry_run)

    skills_res = engine.sync_skills(host, dry_run=dry_run)

    payload = {
        "host": host,
        "rclone_conf": rclone_res,
        "skills": skills_res,
    }
    for tool_id in ("notebooklm", "gemini_web"):
        tcfg = tools_cfg.get("tools", {}).get(tool_id, {})
        script = tcfg.get("auth_config", {}).get("sync_script", "")
        path = Path(script).expanduser() if script else Path("")
        payload[f"{tool_id}_sync"] = (
            engine.run_local([str(path)], dry_run=dry_run)
            if script and path.exists()
            else {"ok": False, "detail": f"{script or 'sin sync_script'} no está en este equipo"}
        )

    if as_json:
        _emit(payload, True)
        return
    console.print_json(data=payload)


@app.command()
def mcp(
    action: str = typer.Argument("status", help="status | sync"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Simula registros MCP."),
    as_json: bool = typer.Option(False, "--json", help="Salida JSON."),
):
    """Gestiona y verifica servidores MCP."""
    registrar = MCPRegistrar(config.load_yaml("tools.yaml"))
    if action == "sync":
        data = registrar.sync(dry_run=dry_run)
    elif action == "status":
        data = registrar.status()
    else:
        raise typer.BadParameter("acción válida: status | sync")
    if as_json:
        _emit(data, True)
        return
    console.print_json(data=data)


@app.command()
def pipeline(
    name: str = typer.Argument(..., help="Nombre del pipeline en config/pipelines.yaml"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Simula la ejecución."),
    only: Optional[str] = typer.Option(None, "--only", help="Ejecuta solo los pasos indicados (separados por coma)."),
    param: Optional[list[str]] = typer.Option(None, "--param", help="Parámetro clave=valor (repetible)."),
    as_json: bool = typer.Option(False, "--json", help="Salida JSON."),
):
    """Ejecuta un flujo encadenado multi-herramienta."""
    only_list = [s.strip() for s in only.split(",")] if only else None
    params: dict[str, str] = {}
    for item in param or []:
        if "=" in item:
            key, value = item.split("=", 1)
            params[key.strip()] = value
    try:
        result = run_pipeline(
            name,
            config.load_yaml("pipelines.yaml"),
            config.load_yaml("tools.yaml"),
            dry_run=dry_run,
            only=only_list,
            params=params,
        )
    except KeyError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1)
    if as_json:
        _emit(result, True)
        raise typer.Exit(code=0 if result.get("ok", True) else 1)
    console.print_json(data=result)
    if not result.get("ok", True):
        raise typer.Exit(code=1)


@app.command()
def init(
    tools: Optional[str] = typer.Option(None, "--tools", help="Herramientas a activar, separadas por coma."),
    non_interactive: bool = typer.Option(False, "--non-interactive", help="No preguntar nada."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Muestra lo que haría sin escribir."),
    as_json: bool = typer.Option(False, "--json", help="Salida JSON."),
):
    """Asistente de primera instalación: detecta, pregunta y configura."""
    selected = [t.strip() for t in tools.split(",")] if tools else None

    def ask(question: str, default: Any = None, choices: Any = None) -> Any:
        if choices:
            options = "\n".join(f"  {i + 1}. {c}" for i, c in enumerate(choices))
            console.print(f"[bold]{question}[/bold]\n{options}")
            raw = typer.prompt("Elige (número o texto)", default=str(default))
            if raw.isdigit() and 1 <= int(raw) <= len(choices):
                return choices[int(raw) - 1]
            return raw
        return typer.prompt(question, default=default)

    plan = init_mod.plan_init(
        ask=None if non_interactive else ask,
        selected_tools=selected,
        interactive=not non_interactive,
    )
    applied = init_mod.apply_init(plan, dry_run=dry_run)
    payload = {"plan": plan, "applied": applied}
    if as_json:
        _emit(payload, True)
        return
    console.print_json(data=payload)


@auth_app.callback(invoke_without_command=True)
def auth(
    ctx: typer.Context,
    as_json: bool = typer.Option(False, "--json", help="Salida JSON."),
):
    """Inspecciona el estado de autenticación (sin argumentos: todas)."""
    if ctx.invoked_subcommand is not None:
        return
    _auth_status(None, as_json)


@auth_app.command("status")
def auth_status(
    tool: Optional[str] = typer.Argument(None, help="Herramienta específica (opcional)."),
    as_json: bool = typer.Option(False, "--json", help="Salida JSON."),
):
    """Estado de autenticación de una o de todas las herramientas."""
    _auth_status(tool, as_json)


def _auth_status(tool: Optional[str], as_json: bool) -> None:
    tools_cfg = config.load_yaml("tools.yaml").get("tools", {})
    selected = {tool: tools_cfg[tool]} if tool and tool in tools_cfg else tools_cfg
    if tool and tool not in tools_cfg:
        console.print(f"[red]herramienta desconocida: {tool}[/red]")
        raise typer.Exit(code=1)
    out = []
    for tid, tcfg in selected.items():
        auth_type = tcfg.get("auth_type")
        if auth_type not in AUTH_TYPES:
            out.append({"tool": tid, "auth_type": auth_type, "ok": False, "detail": "tipo de autenticación no soportado"})
            continue
        out.append(get_auth_handler(auth_type).status(tid, tcfg.get("auth_config", {})))
    if as_json:
        _emit(out, True)
        return
    table = Table(title="Autenticación")
    for col in ("Tool", "Tipo", "Estado", "Detalle"):
        table.add_column(col)
    for row in out:
        table.add_row(str(row.get("tool", "")), str(row.get("auth_type", "")), "", json.dumps(row, ensure_ascii=False, default=str))
    console.print_json(data=out)


@auth_app.command("login")
def auth_login(
    tool: str = typer.Argument(..., help="Herramienta a autenticar."),
    key: Optional[str] = typer.Option(None, "--key", help="Valor de la clave (evita el prompt; queda en ~/.config/ai-hub)."),
    check: bool = typer.Option(True, "--check/--no-check", help="Verifica la sesión al terminar."),
    as_json: bool = typer.Option(False, "--json", help="Salida JSON."),
):
    """Inicia sesión en una herramienta según su tipo de autenticación."""
    tools_cfg = config.load_yaml("tools.yaml").get("tools", {})
    if tool not in tools_cfg:
        console.print(f"[red]herramienta desconocida: {tool}[/red]")
        raise typer.Exit(code=1)
    tcfg = tools_cfg[tool]

    prompt_fn = None
    if key is not None:
        prompt_fn = lambda _var: key  # noqa: E731 - closure deliberada
    elif tcfg.get("auth_type") == "api_key":
        var = tcfg.get("auth_config", {}).get("env_var", "API_KEY")

        def prompt_fn(_var: str) -> str:  # type: ignore[misc]
            return typer.prompt(f"Clave para {var}", hide_input=True, default="")

    result = login_tool(tool, tcfg, prompt_fn=prompt_fn, check=check)
    if as_json:
        _emit(result, True)
    else:
        colour = "green" if result.get("ok") else "red"
        console.print(f"[{colour}]{result.get('detail', '')}[/{colour}]")
    if not result.get("ok"):
        raise typer.Exit(code=1)


@tools_app.command("list")
def tools_list(as_json: bool = typer.Option(False, "--json", help="Salida JSON.")):
    """Herramientas registradas en config/tools.yaml."""
    data = tools_mod.list_tools()
    if as_json:
        _emit(data, True)
        return
    table = Table(title="Herramientas")
    for col in ("Tool", "Nombre", "Auth", "Check"):
        table.add_column(col)
    for tool_id, cfg in data.items():
        table.add_row(tool_id, cfg.get("name", ""), cfg.get("auth_type", ""), " ".join(cfg.get("check_cmd") or []))
    console.print(table)


@tools_app.command("add")
def tools_add(
    tool_id: str = typer.Argument(..., help="Identificador de la herramienta."),
    from_catalog: bool = typer.Option(False, "--from-catalog", help="Usa la definición del catálogo de ai-hub."),
    as_json: bool = typer.Option(False, "--json", help="Salida JSON."),
    force: bool = typer.Option(False, "--force", help="Reemplaza una herramienta ya registrada."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Muestra lo que haría sin escribir."),
):
    """Registra una herramienta nueva en config/tools.yaml."""
    if from_catalog:
        if tool_id not in tools_mod.CATALOG:
            console.print(f"[red]'{tool_id}' no está en el catálogo de ai-hub[/red]")
            raise typer.Exit(code=1)
        cfg = tools_mod.tool_from_catalog(tool_id)
    else:
        name = typer.prompt("Nombre visible", default=tool_id)
        auth_type = typer.prompt(
            "Tipo de autenticación",
            default="api_key",
            type=typer.Choice(list(tools_mod.AUTH_TYPES)),
        )
        if auth_type not in tools_mod.AUTH_TYPES:
            console.print(f"[red]tipo de autenticación no válido: {auth_type}[/red]")
            raise typer.Exit(code=1)
        check_raw = typer.prompt("Comando de verificación (vacío para omitir)", default="", show_default=False)
        check_cmd = check_raw.split() if check_raw else None
        cfg = {"name": name, "auth_type": auth_type}
        if check_cmd:
            cfg["check_cmd"] = check_cmd

    result = tools_mod.add_tool(tool_id, cfg, force=force, dry_run=dry_run)
    if as_json:
        _emit(result, True)
    else:
        colour = "green" if result.get("ok") else "red"
        console.print(f"[{colour}]{result.get('detail', '')}[/{colour}]")
    if not result.get("ok"):
        raise typer.Exit(code=1)


@tools_app.command("remove")
def tools_remove(
    tool_id: str = typer.Argument(..., help="Herramienta a eliminar."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Muestra lo que haría sin escribir."),
):
    """Elimina una herramienta de config/tools.yaml."""
    result = tools_mod.remove_tool(tool_id, dry_run=dry_run)
    colour = "green" if result.get("ok") else "red"
    console.print(f"[{colour}]{result.get('detail', '')}[/{colour}]")
    if not result.get("ok"):
        raise typer.Exit(code=1)


@skill_app.command("list")
def skill_list(as_json: bool = typer.Option(False, "--json", help="Salida JSON.")):
    """Skills del repo y su estado frente al destino."""
    rows = skills_mod.skill_status()
    if as_json:
        _emit(rows, True)
        return
    table = Table(title="Skills")
    for col in ("Skill", "Estado", "Destino"):
        table.add_column(col)
    for row in rows:
        colour = {"same": "green", "new": "cyan", "drift": "yellow"}.get(row["state"], "white")
        table.add_row(row["skill"], f"[{colour}]{row['state']}[/{colour}]", row["target"])
    console.print(table)


@skill_app.command("sync")
def skill_sync(
    dest: Optional[str] = typer.Option(None, "--dest", help="Directorio destino (por defecto ~/.claude/skills)."),
    force: bool = typer.Option(False, "--force", help="Reemplaza skills que difieren del repo."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Muestra lo que haría sin escribir."),
    as_json: bool = typer.Option(False, "--json", help="Salida JSON."),
):
    """Instala las skills del repo en el directorio de skills del cliente de IA."""
    result = skills_mod.sync_skills(Path(dest).expanduser() if dest else None, dry_run=dry_run, force=force)
    if as_json:
        _emit(result, True)
        return
    console.print_json(data=result)


if __name__ == "__main__":  # pragma: no cover
    app()
