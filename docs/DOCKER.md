# Uso de `ai-hub` con Docker

> **Aviso de seguridad:** la imagen de `ai-hub` **no contiene secretos, tokens ni credenciales**.
> Todas las credenciales viven en el host y se montan en tiempo de ejecución mediante volúmenes.

## Arranque rápido

El servicio mantiene `tty` y `stdin_open` porque `init` y `auth login` son interactivos:

```bash
# Diagnóstico del entorno (herramientas, canales vivos, hosts)
docker compose run --rm ai-hub doctor

# Estado de los servidores MCP en cada cliente de IA
docker compose run --rm ai-hub mcp status

# Simulación de un pipeline sin tocar nada
docker compose run --rm ai-hub pipeline full_infra_audit --dry-run

# Inicio de sesión interactivo de una herramienta
docker compose run --rm ai-hub auth login heygen

# Configuración inicial del hub
docker compose run --rm ai-hub init
```

## Qué se monta desde el host

| Origen en el host | Destino en el contenedor | Modo | Para qué |
|---|---|---|---|
| `~/.config/rclone` | `/home/app/.config/rclone` | solo lectura | `rclone.conf` con los remotos de Drive |
| `~/.config/ai-hub` | `/home/app/.config/ai-hub` | lectura/escritura | configuración del hub y secretos de `auth login` |
| `~/.claude/.config.json` | `/home/app/.claude/.config.json` | solo lectura | registro de MCP de Claude Code (`ai-hub mcp status`) |
| `./workspace` | `/workspace` | lectura/escritura | entregables y archivos de trabajo |

Las cookies de Chrome (las necesita `nlm` en modo navegador) se montan a mano y
**solo en lectura**. Ojo: un volumen de solo lectura no impide la lectura,
la imagen ve lo que el host expone:

```yaml
    volumes:
      - type: bind
        source: ${HOME}/.config/google-chrome/Default/Cookies
        target: /home/app/.config/google-chrome/Default/Cookies
        read_only: true
```

> Evita montar un perfil completo de Chrome si contiene sesiones de cuentas ajenas
> al propósito del hub. Un volumen de solo lectura no impide la lectura: solo
> impide la escritura.

## Qué funciona dentro del contenedor y qué no

| Capacidad | Dentro | Notas |
|---|---|---|
| `doctor`, `init`, `tools`, `skill`, `pipeline`, `mcp status` | **Sí** | No necesitan binarios del host. |
| `rclone` (Google Drive) | **Parcial** | El binario `rclone` no va en la imagen: instálalo en el contenedor o usa el host. El `rclone.conf` sí está montado. |
| `nlm` (NotebookLM) | **Parcial** | Requiere el binario `nlm` y las cookies montadas. El MCP de NotebookLM es un servidor local del host: desde el contenedor se reaches por HTTP. |
| Canva y HeyGen | **Parcial** | Sus MCP son HTTP remotos: funcionan si el contenedor tiene red. La CLI (`canva`, `heygen`) no va en la imagen. |
| `sync --host` (SSH) | **Limitado** | Necesita red y las llaves SSH montadas; el `systemd` del host no corre dentro del contenedor. |
| `auth login` | **Sí, con cuidado** | El prompt de la clave funciona con `tty`; la clave queda en `~/.config/ai-hub/secrets` del host (montado), nunca en la imagen. |

## Publicar y actualizar la imagen

La CI publica en GitHub Container Registry con cada `push` a `main` o a un tag `v*`:

```bash
docker compose pull          # trae la última publicada
docker compose build --pull  # o construye desde el código
```

```bash
docker pull ghcr.io/buguenocesar92/ai-hub:latest
```

## Notas de la imagen

- El contenedor corre como usuario no root (`app`, uid 1000).
- `AI_HUB_CONFIG_DIR` apunta a `/home/app/.config/ai-hub/config`: es donde el
  hub lee y escribe `tools.yaml`, `hosts.yaml` y `pipelines.yaml`.
- `RCLONE_CONFIG` y `CLAUDE_CONFIG_DIR` son las variables que ya entienden
  `rclone` y Claude Code.
- La imagen no incluye `rclone`, `nlm`, `canva` ni `heygen`: son credenciales
  y binarios del host, no del paquete.
