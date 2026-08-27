#!/bin/bash
# Procesa la cola de subida a YouTube (subir_youtube.py gestiona su propio
# scheduling interno: reparte subidas ~1/hora desde las 19:00).

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$PROJECT_DIR" || exit 1

VENV_PYTHON="$PROJECT_DIR/venv/bin/python"

MAX_UPLOADS=4  # límite diario mientras YouTube restrinja subidas de canales nuevos

echo "[$(date '+%Y-%m-%d %H:%M:%S')] UPLOADER: iniciando (máx. $MAX_UPLOADS vídeos)"
"$VENV_PYTHON" subir_youtube.py --max-uploads "$MAX_UPLOADS"
echo "[$(date '+%Y-%m-%d %H:%M:%S')] UPLOADER: terminado"
