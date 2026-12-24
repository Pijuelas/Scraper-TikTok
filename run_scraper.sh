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
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] SCRAPER: no hay keywords configuradas."
    echo "  Ejecuta ./setup para indicar al menos un tema de búsqueda."
    exit 0
fi

mkdir -p Data

for kw in "${KEYWORDS[@]}"; do
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] SCRAPER: buscando '$kw' (límite $LIMIT)"
    "$VENV_PYTHON" Scraper.py "$kw" --limit "$LIMIT" --output "Data/${kw}.json"
    if [ $? -ne 0 ]; then
        echo "[$(date '+%Y-%m-%d %H:%M:%S')] ✗ Error scrapeando '$kw' (sigo con el resto)"
    fi
done

echo "[$(date '+%Y-%m-%d %H:%M:%S')] SCRAPER: ronda completa"
