#!/bin/bash
# Descarga (modo desatendido) todos los vídeos aprobados y pendientes
# de todos los JSON en Data/.

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$PROJECT_DIR" || exit 1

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

log_msg "DOWNLOADER: iniciando" "DOWNLOADER: starting"
"$VENV_PYTHON" Downloader.py
log_msg "DOWNLOADER: terminado" "DOWNLOADER: finished"
