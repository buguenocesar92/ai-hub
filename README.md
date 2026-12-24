# ai-hub

CLI + MCP + Skills unificado para ThinkPad E490 y `xeon-x99`.

## Instalación
    cd ~/Dev/personal/ai-hub
    uv tool install -e .

## Uso rápido
    ai-hub doctor
    ai-hub auth
    ai-hub mcp status
    ai-hub sync --host xeon-x99 --dry-run
    ai-hub pipeline full_infra_audit --dry-run

## Agregar una nueva herramienta
Añade una entrada en `config/tools.yaml` (con `auth_type`, `check_cmd` y `mcp`), ejecuta `ai-hub mcp sync` y luego `ai-hub doctor`.
