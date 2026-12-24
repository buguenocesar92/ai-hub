import json
from pathlib import Path
from typing import Optional
import typer
from rich.console import Console
from rich.table import Table

from ai_hub import load_yaml
from ai_hub.auth import get_auth_handler
from ai_hub.doctor import run_doctor
from ai_hub.mcp.registrar import MCPRegistrar
from ai_hub.pipelines import run_pipeline
from ai_hub.sync.ssh_sync import SSHSyncEngine

app = typer.Typer(name="ai-hub", help="Navaja suiza CLI + MCP + Skills para infraestructura híbrida.")
console = Console()


def _emit(payload: dict | list, as_json: bool) -> None:
    if as_json:
        print(json.dumps(payload, indent=2, ensure_ascii=False))


@app.command()
def doctor(
    dry_run: bool = typer.Option(False, "--dry-run", help="Simula comprobaciones."),
    as_json: bool = typer.Option(False, "--json", help="Salida JSON."),
):
    """Diagnóstico completo local y remoto."""
    report = run_doctor(load_yaml("tools.yaml"), load_yaml("hosts.yaml"), dry_run=dry_run)
    if as_json:
        _emit(report, True)
        return

    t_table = Table(title="Herramientas (ai-hub doctor)")
    for col in ("Tool", "Auth", "Check", "Detalle"):
        t_table.add_column(col)
    for row in report["tools"]:
        t_table.add_row(row["tool"], row["auth_type"], "[green]OK[/green]" if row["cmd_ok"] else "[yellow]WARN[/yellow]", row["cmd_detail"])
    console.print(t_table)

    h_table = Table(title="Hosts (ai-hub doctor)")
    for col in ("Host", "Rol", "Estado", "Detalle"):
        h_table.add_column(col)
    for h in report["hosts"]:
        h_table.add_row(h["host"], h["role"], "[green]OK[/green]" if h["ok"] else "[red]FAIL[/red]", h["detail"])
    console.print(h_table)


@app.command()
def sync(
    host: str = typer.Option("xeon-x99", "--host", help="Host destino en hosts.yaml."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Simula operaciones SSH/pipe."),
    as_json: bool = typer.Option(False, "--json", help="Salida JSON."),
):
    """Sincroniza rclone.conf y empuja cookies locales (ejecutar desde ThinkPad)."""
    hosts_cfg = load_yaml("hosts.yaml")
    tools_cfg = load_yaml("tools.yaml")
    engine = SSHSyncEngine(hosts_cfg)

    rclone_local = tools_cfg.get("tools", {}).get("rclone", {}).get("auth_config", {}).get("local_path", "~/.config/rclone/rclone.conf")
    rclone_remote = tools_cfg.get("tools", {}).get("rclone", {}).get("auth_config", {}).get("remote_path", "~/.config/rclone/rclone.conf")
    rclone_res = engine.copy_file(rclone_local, rclone_remote, host, mode="0600", dry_run=dry_run)

    nlm_script = str(Path("~/.local/bin/nlm-sync").expanduser())
    gem_script = str(Path("~/.local/bin/gemini-sync").expanduser())
    payload = {
        "host": host,
        "rclone_conf": rclone_res,
        "nlm_sync": engine.run_local([nlm_script], dry_run=dry_run) if Path(nlm_script).exists() else {"ok": False, "detail": "nlm-sync no encontrado en este equipo"},
        "gemini_sync": engine.run_local([gem_script], dry_run=dry_run) if Path(gem_script).exists() else {"ok": False, "detail": "gemini-sync no encontrado en este equipo"},
    }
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
    registrar = MCPRegistrar(load_yaml("tools.yaml"))
    data = registrar.sync(dry_run=dry_run) if action == "sync" else registrar.status()
    if as_json:
        _emit(data, True)
        return
    console.print_json(data=data)


@app.command()
def pipeline(
    name: str = typer.Argument(..., help="Nombre del pipeline en config/pipelines.yaml"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Simula la ejecución."),
    as_json: bool = typer.Option(False, "--json", help="Salida JSON."),
):
    """Ejecuta un flujo encadenado multi-herramienta."""
    result = run_pipeline(name, load_yaml("pipelines.yaml"), load_yaml("tools.yaml"), dry_run=dry_run)
    if as_json:
        _emit(result, True)
        return
    console.print_json(data=result)


@app.command()
def auth(
    tool: Optional[str] = typer.Argument(None, help="Herramienta específica (opcional)."),
    as_json: bool = typer.Option(False, "--json", help="Salida JSON."),
):
    """Inspecciona el estado de autenticación."""
    tools_cfg = load_yaml("tools.yaml").get("tools", {})
    selected = {tool: tools_cfg[tool]} if tool and tool in tools_cfg else tools_cfg
    out = [get_auth_handler(tcfg["auth_type"]).status(tid, tcfg.get("auth_config", {})) for tid, tcfg in selected.items()]
    if as_json:
        _emit(out, True)
        return
    console.print_json(data=out)
