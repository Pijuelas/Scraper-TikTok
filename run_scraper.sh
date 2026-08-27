#!/bin/bash
# Lanza el Scraper.py para cada keyword configurada.
# Cada keyword guarda/actualiza su propio Data/<Keyword>.json (merge seguro,
# no pisa clasificaciones ya hechas en TikCurator).

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$PROJECT_DIR" || exit 1

VENV_PYTHON="$PROJECT_DIR/venv/bin/python"

KEYWORDS=(KaiCenat IshowSpeed Auronplay Agustin51 Pereira JoseNogales)
LIMIT=10

mkdir -p Data

for kw in "${KEYWORDS[@]}"; do
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] SCRAPER: buscando '$kw'"
    "$VENV_PYTHON" Scraper.py "$kw" --limit "$LIMIT" --output "Data/${kw}.json"
    if [ $? -ne 0 ]; then
        echo "[$(date '+%Y-%m-%d %H:%M:%S')] ✗ Error scrapeando '$kw' (sigo con el resto)"
    fi
done

echo "[$(date '+%Y-%m-%d %H:%M:%S')] SCRAPER: ronda completa"
