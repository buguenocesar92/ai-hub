import shutil
import subprocess


def run_pipeline(pipeline_name: str, pipelines_cfg: dict, tools_cfg: dict, dry_run: bool = False) -> dict:
    pipelines = pipelines_cfg.get("pipelines", {})
    if pipeline_name not in pipelines:
        raise KeyError(f"Pipeline no encontrado: {pipeline_name}. Disponibles: {list(pipelines.keys())}")

    pipe = pipelines[pipeline_name]
    tools = tools_cfg.get("tools", {})
    step_results = []

    for step in pipe.get("steps", []):
        step_name = step.get("name", "step")
        tool_id = step.get("tool")
        if tool_id == "doctor":
            step_results.append({"step": step_name, "tool": tool_id, "action": step.get("action", "run"), "ok": True, "detail": "delegado a doctor"})
            continue
        tcfg = tools.get(tool_id)
        if not tcfg or not tcfg.get("check_cmd"):
            step_results.append({"step": step_name, "tool": tool_id, "ok": False, "detail": "herramienta o check_cmd no declarado"})
            continue
        cmd = tcfg["check_cmd"]
        if not shutil.which(cmd[0]):
            step_results.append({"step": step_name, "tool": tool_id, "ok": False, "detail": f"no instalado: {cmd[0]}"})
            continue
        if dry_run:
            step_results.append({"step": step_name, "tool": tool_id, "cmd": " ".join(cmd), "dry_run": True, "ok": True})
        else:
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
            step_results.append({"step": step_name, "tool": tool_id, "cmd": " ".join(cmd), "ok": res.returncode == 0, "detail": "OK" if res.returncode == 0 else (res.stderr.strip() or res.stdout.strip())})

    return {"pipeline": pipeline_name, "description": pipe.get("description", ""), "dry_run": dry_run, "steps": step_results}
