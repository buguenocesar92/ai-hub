# ai-hub: CLI unificada de herramientas de IA (Drive, NotebookLM, Canva, HeyGen).
# La imagen NO lleva credenciales: se montan desde el host en tiempo de ejecución.
FROM python:3.12-slim

LABEL org.opencontainers.image.title="ai-hub" \
      org.opencontainers.image.description="CLI + MCP + Skills unificado para la infraestructura híbrida" \
      org.opencontainers.image.source="https://github.com/buguenocesar92/ai-hub"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    HOME=/home/app

# Utilidades mínimas: tar y ca-certificates (SSH y TLS). El resto de las CLIs
# (rclone, nlm, canva, heygen) viven en el host y se acceden por MCP o por
# binarios montados.
RUN apt-get update \
    && apt-get install --no-install-recommends -y ca-certificates tar openssh-client \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir . \
    && groupadd --gid 1000 app \
    && useradd --uid 1000 --gid 1000 --create-home --shell /usr/sbin/nologin app \
    && mkdir -p /workspace \
    && chown -R app:app /workspace /home/app

USER app
WORKDIR /workspace

HEALTHCHECK --interval=30s --timeout=15s --start-period=10s --retries=3 \
    CMD ai-hub doctor --json | python -c "import json,sys; d=json.load(sys.stdin); sys.exit(0 if isinstance(d,dict) else 1)" || exit 1

ENTRYPOINT ["ai-hub"]
CMD ["doctor", "--json"]
