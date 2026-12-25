#!/bin/bash
# Lanza el Scraper.py para cada keyword configurada.
# Cada keyword guarda/actualiza su propio Data/<Keyword>.json (merge seguro,
# no pisa clasificaciones ya hechas en TikCurator).
#
# Keywords y vídeos por búsqueda se leen de Data/Parametros/config.json
# (gestionado con ./setup). Si faltan, se usan los valores por defecto.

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
CONFIG_RUNTIME="$PROJECT_DIR/config_runtime.py"

KEYWORDS=()
LIMIT=10

if [ -x "$VENV_PYTHON" ] && [ -f "$CONFIG_RUNTIME" ]; then
    while IFS= read -r kw; do
        [ -n "$kw" ] && KEYWORDS+=("$kw")
    done < <("$VENV_PYTHON" "$CONFIG_RUNTIME" --keywords 2>/dev/null || true)

    LIMIT_CFG=$("$VENV_PYTHON" "$CONFIG_RUNTIME" --get scraper.videos_por_busqueda 2>/dev/null || true)
    if [[ "$LIMIT_CFG" =~ ^[0-9]+$ ]] && [ "$LIMIT_CFG" -ge 1 ]; then
        LIMIT="$LIMIT_CFG"
    fi
fi

if [ ${#KEYWORDS[@]} -eq 0 ]; then
    log_msg "SCRAPER: no hay keywords configuradas." "SCRAPER: no keywords configured."
    msg "  Ejecuta ./setup para indicar al menos un tema de búsqueda." "  Run ./setup to set at least one search topic."
    exit 0
fi

mkdir -p Data

for kw in "${KEYWORDS[@]}"; do
    log_msg "SCRAPER: buscando '$kw' (límite $LIMIT)" "SCRAPER: searching '$kw' (limit $LIMIT)"
    "$VENV_PYTHON" Scraper.py "$kw" --limit "$LIMIT" --output "Data/${kw}.json"
    if [ $? -ne 0 ]; then
        log_msg "✗ Error scrapeando '$kw' (sigo con el resto)" "✗ Error scraping '$kw' (continuing with the rest)"
    fi
done

log_msg "SCRAPER: ronda completa" "SCRAPER: round complete"
