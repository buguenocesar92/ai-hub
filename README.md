# ai-hub

CLI + MCP + Skills unificado para orquestar herramientas de IA, almacenamiento y automatización
en entornos híbridos (equipo local con navegador gráfico + servidor headless 24/7 por SSH).

Una sola herramienta para saber **qué está vivo**, **iniciar sesión**, **registrar los MCP**
y **encadenar pipelines** que hacen trabajo real: Google Drive (rclone), NotebookLM (nlm),
investigación multi-modelo (Gemini), diseño (Canva) y video (HeyGen).

## Instalación

```bash
git clone https://github.com/buguenocesar92/ai-hub.git
cd ai-hub
cp config/hosts.example.yaml config/hosts.yaml
cp config/tools.example.yaml config/tools.yaml
cp config/pipelines.example.yaml config/pipelines.yaml
uv tool install -e .
```

`config/*.yaml` son **personales y no se suben** (están en `.gitignore`); los `*.example.yaml`
son las plantillas públicas. `ai-hub init` crea la configuración desde cero si no existe.

### Con Docker

La imagen se publica sola en cada push a `main`:

```bash
docker pull ghcr.io/buguenocesar92/ai-hub:latest
docker run --rm -v ~/.config/ai-hub:/home/app/.config/ai-hub ghcr.io/buguenocesar92/ai-hub:latest doctor
```

O con compose, que además monta el Drive y el registro de MCP:

```bash
docker compose run --rm ai-hub doctor
```

La imagen no lleva credenciales: se montan desde el host. Ver `docs/DOCKER.md`.

## Diagnóstico: qué está realmente disponible

```bash
ai-hub doctor
```

El diagnóstico informa, por herramienta, el **canal vivo** (`cli`, `mcp`, `mcp+cli`) y si está
lista para encadenar. Importa: una herramienta puede funcionar por MCP aunque su CLI no exista
en el equipo (Canva y HeyGen funcionan así).

## Autenticación por tipo

```bash
ai-hub auth status             # todas las herramientas
ai-hub auth status heygen      # una sola
ai-hub auth login heygen       # inicia sesión según su tipo
```

| Tipo | Herramientas | Qué hace el login |
|---|---|---|
| `api_key` | heygen | Pide la clave (entrada oculta) y la guarda en `~/.config/ai-hub/secrets/<tool>.env` con modo 600. |
| `chrome_cookie` | notebooklm, gemini_web | Renueva la sesión con el comando declarado (`nlm auth refresh --http-only`). |
| `oauth_file` | rclone | Ejecuta el login y comprueba que el archivo de credenciales quede en 0600. |
| `oauth_http` | canva | Ejecuta el login de la CLI y verifica que esté disponible. |

El valor de una clave **nunca** aparece en la salida, en el JSON ni en el log.

## Registrar herramientas

```bash
ai-hub tools list
ai-hub tools add canva --from-catalog     # alta con la definición del catálogo
ai-hub tools add miherramienta            # alta interactiva
ai-hub tools remove miherramienta
```

`add` valida el tipo de autenticación, el transporte del MCP y los targets, y nunca pisa las
entradas ajenas (hace *upsert* de una sola clave).

## MCP y skills

```bash
ai-hub mcp status      # dónde está registrado cada MCP y en qué cliente falta
ai-hub mcp sync        # registra en Claude, Codex y Antigravity
ai-hub skill list      # skills del repo y su estado frente a ~/.claude/skills
ai-hub skill sync      # instala (con --force reemplaza lo editado a mano)
```

En Codex y Antigravity el hub escribe solo dentro de un bloque delimitado por marcadores y deja
una copia `.bak-<timestamp>` del archivo original.

## Pipelines

Un pipeline encadena pasos que hacen trabajo, no solo comprobaciones:

```bash
ai-hub pipeline full_infra_audit --dry-run
ai-hub pipeline research_to_notebook --param "question=¿Qué exige el manual CAS?"
ai-hub pipeline muni_audit --param "question=..." --param "report=/tmp/informe.md"
```

Acciones disponibles: `check`, `doctor`, `rclone_ls`, `rclone_copy`, `rclone_move`,
`nlm_source_add`, `nlm_query`, `nlm_sync`, `canva_export`, `heygen_video`, `heygen_download`,
`shell`. Los pasos aceptan `params` con interpolación `{{params.clave}}` y
`{{steps.<paso>.<campo>}}`, y un pipeline puede declarar `stages:` con `mode: parallel`.

Todo pipeline se puede simular con `--dry-run`: no ejecuta nada y muestra el argv de cada paso.

## Sincronización entre equipos

```bash
ai-hub sync --host xeon-x99 --dry-run
```

Empuja `rclone.conf` (escritura remota atómica, con `umask 077` y renombrado) y las skills del
repo. En el ThinkPad es donde se extraen las cookies y se renuevan los OAuth.

## Desarrollo

```bash
uv pip install -e ".[dev]"
pytest -q
```

## Estructura

    src/ai_hub/            cli, config, doctor, pipelines, tools, skills, init, auth/, mcp/, sync/
    config/                configuración local (gitignored) + plantillas públicas
    skills/                skills del repo (fuente de verdad)
    systemd/               unidades de sincronización
    tests/                 suite de pytest
    docs/DOCKER.md         uso en contenedor
