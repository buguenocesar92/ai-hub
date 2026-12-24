# ai-hub

CLI + MCP + Skills unificado para orquestar herramientas de IA, almacenamiento y automatización en entornos híbridos (local + servidor remoto SSH).

## Instalación rápida

    git clone https://github.com/buguenocesar92/ai-hub.git
    cd ai-hub
    cp config/hosts.example.yaml config/hosts.yaml
    cp config/tools.example.yaml config/tools.yaml
    cp config/pipelines.example.yaml config/pipelines.yaml
    uv tool install -e .

Edita `config/hosts.yaml` y `config/tools.yaml` con tus servidores y herramientas, y luego ejecuta:

    ai-hub doctor

## Comandos principales

    ai-hub doctor
    ai-hub auth
    ai-hub mcp status
    ai-hub mcp sync --dry-run
    ai-hub sync --host <tu-host> --dry-run
    ai-hub pipeline full_infra_audit --dry-run
