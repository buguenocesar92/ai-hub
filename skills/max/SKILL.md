---
name: max
description: Enrutador maestro para infraestructura híbrida (ThinkPad + Xeon X99), modelos LLM y herramientas AI/Drive/Canva/HeyGen.
---

# Skill `max` — Enrutamiento y orquestación unificada

## 0. Regla de oro
Antes de decir que una herramienta no está disponible, corre `ai-hub doctor`: informa el
**canal vivo** de cada herramienta (CLI, MCP o ambos) y qué falta. Una herramienta puede estar
lista por MCP aunque su CLI no exista en el equipo.

## 1. Cascada de modelos / backends (`max`)
- **Prioridad 1:** `claude` (Claude Code).
- **Fallback 2:** `codex`.
- **Fallback 3:** `gemini-ask` (bridge Gemini web, aguanta sin cuota de la API).
- **Opcional si está configurado en entorno:** `minimax`.
- **Revisión cruzada:** los MCPs `gemini` / `gemini2` (misma cuenta, sesiones distintas).

## 2. Jerarquía por herramienta
- **Contexto propio / manuales / Biblia_Maestra / CAS Graneros:** `gemini-notebook-mcp` (`nlm`) primero.
  Cuadernos reales: `Biblia_Maestra` (1 fuente) y `CAS Graneros - Manuales` (18 fuentes),
  todas sincronizadas con Drive.
- **Archivos, carpetas, backups y entregables:** `rclone` (`gdrive_main:`, `gdrive_edu2:`, `DriveUnion:`).
  `DriveUnion:` es la unión exacta de los otros dos.
- **Segunda opinión / investigación rápida / fallback de cuota:** `gemini`, `gemini2`, `gemini-ask`.
- **Diseños, carruseles, flyers y exports PNG/PDF/PPTX:** MCP `canva` o `canva api ... --lite`
  (la CLI es `@canva/cli`; el MCP va por OAuth propio y funciona sin ella).
- **Videos con avatar, doblaje o reels desde guion:** MCP `heygen` (o CLI `heygen` / API REST v3
  en lotes). **El binario se llama `heygen`, no `heygen-cli`.**
- **Regla de oro:** ante cualquier fallo de sesión o binario, ejecutar `ai-hub doctor` antes de asumir que la herramienta cayó.

## 3. Flujos encadenados (un comando)

**Gotcha de Drive:** hay dos carpetas `04_Municipal_Graneros` en `gdrive_main:`. La de la raíz está **vacía**;
la que tiene los 8 documentos cuelga de `Hefesto_NextIA_Organizado/04_Municipal_Graneros`. rclone resuelve
por nombre, no por ID: usar la ruta anidada o el pipeline audita cero documentos.

`ai-hub pipeline <nombre> --param clave=valor` ejecuta un flujo completo. Los pipelines vivos:

| Pipeline | Qué encadena |
|---|---|
| `research_to_notebook` | Drive (listar) → NotebookLM (sincronizar fuentes) → NotebookLM (consultar) |
| `design_to_video` | Canva (exportar diseño) → HeyGen (generar) → HeyGen (descargar) → Drive (subir) |
| `muni_audit` | Drive (manuales municipales) → NotebookLM (manual CAS) → Drive (informe) |
| `proposal_factory` | NotebookLM (Biblia_Maestra) → modelo (redactar) → Drive (Propuestas) |
| `radar_daily` | Drive (bandeja `_INBOX_AI`) → `ai-hub-radar` (resumen diario) |
| `full_infra_audit` | diagnóstico completo (auth + MCP + hosts) |

`--dry-run` no ejecuta nada: muestra el argv de cada paso. `--param` alimenta los parámetros.

## 4. Operación del hub
- `ai-hub doctor` — qué está vivo y por qué canal.
- `ai-hub auth status` / `ai-hub auth login <tool>` — inspección e inicio de sesión por tipo
  (`api_key`, `chrome_cookie`, `oauth_file`, `oauth_http`). Las claves se guardan en
  `~/.config/ai-hub/secrets/<tool>.env` (600) y nunca se imprimen.
- `ai-hub mcp status` / `ai-hub mcp sync` — registro de los MCP en Claude, Codex y Antigravity.
- `ai-hub tools list|add|remove` — alta y baja de herramientas en `config/tools.yaml`.
- `ai-hub skill list|sync` — instala las skills del repo en `~/.claude/skills`.
- `ai-hub sync --host <host>` — empuja `rclone.conf` y las skills al host remoto.

## 5. Sincronización híbrida
- Extraer cookies y renovar OAuth en `thinkpad` (único equipo con navegador gráfico).
- Empujar hacia `xeon-x99` mediante `ai-hub sync --host xeon-x99`.
- El radar diario (`ai-hub-radar`, timer de systemd de usuario) procesa `gdrive_main:_INBOX_AI`
  mientras el ThinkPad está apagado y publica en `gdrive_main:_REPORTES_AI`.
