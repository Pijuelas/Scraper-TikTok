#!/bin/bash
# Procesa la cola de subida a YouTube y de paso poda del JSON los vídeos ya
# "terminados" (rechazados, o aprobados y ya subidos).
#
# Se ejecuta a las 22:00, al arrancar el equipo y después de cada descarga
# (OnSuccess= en tiktok-downloader.service). Es idempotente: solo sube lo
# necesario para cubrir los huecos libres de la rejilla configurada, con topes
# semanal, de 24 h y por ejecución. Todos los valores se leen de
# Data/Parametros/config.json (gestionado con ./setup).

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$PROJECT_DIR" || exit 1

# Evitar dos subidas a la vez (p.ej. arranque + fin de descarga)
exec 9>"/tmp/tiktok-uploader.lock"
if ! flock -n 9; then
    log_msg "UPLOADER: ya hay otra ejecución en curso, salgo" "UPLOADER: another run is already in progress, exiting"
    exit 0
fi

VENV_PYTHON="$PROJECT_DIR/venv/bin/python"

lang_es() {
    local loc="${TIKTOK_LANG:-${LC_ALL:-${LC_MESSAGES:-$LANG}}}"
    case "${loc,,}" in es*) return 0;; esac
    return 1
}

msg() {
    local text
    if lang_es; then text="$1"; else text="$2"; fi
    echo "$text"
}

log_msg() {
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] $(if lang_es; then echo "$1"; else echo "$2"; fi)"
}
CONFIG_RUNTIME="$PROJECT_DIR/config_runtime.py"

cfg_get() {
    local clave="$1" defecto="$2" valor=""
    if [ -x "$VENV_PYTHON" ] && [ -f "$CONFIG_RUNTIME" ]; then
        valor=$("$VENV_PYTHON" "$CONFIG_RUNTIME" --get "$clave" 2>/dev/null || true)
    fi
    if [[ "$valor" =~ ^[0-9]+$ ]]; then
        echo "$valor"
    else
        echo "$defecto"
    fi
}

MAX_UPLOADS=$(cfg_get uploader.max_uploads_por_ejecucion 1)
HORIZONTE_DIAS=$(cfg_get uploader.horizonte_dias 1)
MAX_SUBIDAS_24H=$(cfg_get uploader.max_subidas_24h 1)
MAX_SUBIDAS_SEMANA=$(cfg_get uploader.videos_por_semana 7)
MAX_INTENTOS=$(cfg_get uploader.max_intentos 3)

log_msg "UPLOADER: iniciando (máx. $MAX_SUBIDAS_SEMANA vídeos/7 días, $MAX_SUBIDAS_24H/24h, $MAX_UPLOADS por ejecución, horizonte $HORIZONTE_DIAS día(s))" "UPLOADER: starting (max $MAX_SUBIDAS_SEMANA videos/7 days, $MAX_SUBIDAS_24H/24h, $MAX_UPLOADS per run, horizon $HORIZONTE_DIAS day(s))"
"$VENV_PYTHON" subir_youtube.py \
    --max-uploads "$MAX_UPLOADS" \
    --max-subidas-24h "$MAX_SUBIDAS_24H" \
    --max-subidas-semana "$MAX_SUBIDAS_SEMANA" \
    --horizonte-dias "$HORIZONTE_DIAS" \
    --max-intentos "$MAX_INTENTOS"
log_msg "UPLOADER: terminado" "UPLOADER: finished"

log_msg "PODADOR: podando vídeos ya terminados" "PODADOR: pruning finished videos"
"$VENV_PYTHON" Podador.py --apply
log_msg "PODADOR: terminado" "PODADOR: finished"
