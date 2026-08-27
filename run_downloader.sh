#!/bin/bash
# Descarga (modo desatendido) todos los vídeos aprobados y pendientes
# de todos los JSON en Data/.

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$PROJECT_DIR" || exit 1

VENV_PYTHON="$PROJECT_DIR/venv/bin/python"

echo "[$(date '+%Y-%m-%d %H:%M:%S')] DOWNLOADER: iniciando"
"$VENV_PYTHON" Downloader.py
echo "[$(date '+%Y-%m-%d %H:%M:%S')] DOWNLOADER: terminado"
