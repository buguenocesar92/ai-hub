---
name: max
description: Enrutador maestro para infraestructura híbrida (ThinkPad + Xeon X99), modelos LLM y herramientas AI/Drive/Canva/HeyGen.
---

# Skill `max` — Enrutamiento y orquestación unificada

## 1. Cascada de modelos / backends (`max`)
- **Prioridad 1:** `claude` (Claude Code).
- **Fallback 2:** `codex`.
- **Fallback 3:** `gemini-ask`.
- **Opcional si está configurado en entorno:** `minimax`.

## 2. Jerarquía por herramienta
- **Contexto propio / manuales / Biblia_Maestra / CAS Graneros:** `gemini-notebook-mcp` (`nlm`) primero.
- **Archivos, carpetas, backups y entregables:** `rclone` (`gdrive_main:`, `gdrive_edu2:`, `DriveUnion:`).
- **Segunda opinión / investigación rápida / fallback de cuota:** `gemini`, `gemini2`, `gemini-ask`.
- **Diseños, carruseles, flyers, banners y exports PNG/PDF/PPTX:** MCP `canva` o `canva api --lite`.
- **Videos con avatar, doblaje o reels desde guion:** MCP `heygen` (o `heygen-cli` / API v3 en lotes).
- **Regla de oro:** ante cualquier fallo de sesión o binario, ejecutar `ai-hub doctor` antes de asumir que la herramienta cayó.

## 3. Sincronización híbrida
- Extraer cookies y renovar OAuth en `thinkpad` (único equipo con navegador gráfico).
- Empujar hacia `xeon-x99` mediante `ai-hub sync --host xeon-x99`.
