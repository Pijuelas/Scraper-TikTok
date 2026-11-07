#!/bin/bash
# Procesa la cola de subida a YouTube y de paso poda del JSON los vídeos ya
# "terminados" (rechazados, o aprobados y ya subidos).
#
# Se ejecuta a las 22:00, al arrancar el equipo y después de cada descarga
# (OnSuccess= en tiktok-downloader.service). Es idempotente: solo sube lo
# necesario para cubrir los huecos libres de hoy y mañana (franjas 14, 16,
# 18, 20 y 22 h de Madrid), con un tope de MAX_UPLOADS subidas en 24 h.

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$PROJECT_DIR" || exit 1

# Evitar dos subidas a la vez (p.ej. arranque + fin de descarga)
exec 9>"/tmp/tiktok-uploader.lock"
if ! flock -n 9; then
    echo "[$(date "+%Y-%m-%d %H:%M:%S")] UPLOADER: ya hay otra ejecución en curso, salgo"
    exit 0
fi

VENV_PYTHON="$PROJECT_DIR/venv/bin/python"

MAX_UPLOADS=5     # tope por ejecución y por cada 24 h
HORIZONTE_DIAS=1  # rellenar huecos de hoy y mañana

echo "[$(date "+%Y-%m-%d %H:%M:%S")] UPLOADER: iniciando (máx. $MAX_UPLOADS vídeos/24h, horizonte $HORIZONTE_DIAS día)"
"$VENV_PYTHON" subir_youtube.py --max-uploads "$MAX_UPLOADS" \
    --max-subidas-24h "$MAX_UPLOADS" --horizonte-dias "$HORIZONTE_DIAS"
echo "[$(date "+%Y-%m-%d %H:%M:%S")] UPLOADER: terminado"

echo "[$(date "+%Y-%m-%d %H:%M:%S")] PODADOR: podando vídeos ya terminados"
"$VENV_PYTHON" Podador.py --apply
echo "[$(date "+%Y-%m-%d %H:%M:%S")] PODADOR: terminado"
