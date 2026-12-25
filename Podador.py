#!/usr/bin/env python3
"""Poda los vídeos ya "terminados" en Data/<Keyword>.json a su mínima
expresión, para que los archivos dejen de crecer sin límite.

Un vídeo se considera terminado cuando ya no hace falta su metadata completa
(título, descripción, stats...) para nada del pipeline:

  - status == "rejected"                         -> {id, status}
  - status == "approved" and uploaded == True     -> {id, status, uploaded, youtube_url}
  - cualquier otro caso (pending, o approved       -> se deja completo, tal cual
    todavía sin subir)

Se conserva 'status' en los dos casos podados (no solo 'id') para que
TikCurator siga clasificando correctamente el vídeo si se reabre el
archivo — sin 'status' la web lo trataría como "pending" (sin título) y
volvería a aparecer como pendiente de revisar.

El campo 'id' es el único que Scraper.py necesita para su deduplicación
(`existing_ids = {v["id"] for v in existing}`), así que podar el resto no
rompe la detección de "ya visto" en scrapeos futuros.

Uso:
  python3 Podador.py            # dry-run — solo muestra qué haría
  python3 Podador.py --apply    # aplica de verdad (con backup automático)
"""
import json
import glob
import sys
import shutil
from pathlib import Path
from datetime import datetime

from i18n import tr

DRY_RUN = "--apply" not in sys.argv

DATA_DIR = Path("Data")
BACKUP_DIR = DATA_DIR / "backups"


def get_videos(contenido):
    return contenido if isinstance(contenido, list) else contenido.get("videos", [])


def podar_video(v):
    """Devuelve una versión reducida del vídeo si aplica, o None si no se toca."""
    status = v.get("status")

    if status == "rejected":
        return {"id": v["id"], "status": "rejected"}

    if status == "approved" and v.get("uploaded") is True:
        out = {"id": v["id"], "status": "approved", "uploaded": True}
        if v.get("youtube_url"):
            out["youtube_url"] = v["youtube_url"]
        return out

    return None  # se deja tal cual (pending, o approved sin subir todavía)


def main():
    files = sorted(glob.glob(str(DATA_DIR / "*.json")))
    files = [f for f in files if ".bak" not in f]

    total_antes = total_despues = 0
    total_podados = 0

    for fname in files:
        path = Path(fname)
        raw_antes = path.stat().st_size
        contenido = json.load(open(path, encoding="utf-8"))
        videos = get_videos(contenido)

        podados_aqui = 0
        for i, v in enumerate(videos):
            nuevo = podar_video(v)
            if nuevo is not None:
                videos[i] = nuevo
                podados_aqui += 1

        if podados_aqui == 0:
            print(tr(f"{fname}: nada que podar ({len(videos)} vídeos)",
                     f"{fname}: nothing to prune ({len(videos)} videos)"))
            total_antes += raw_antes
            total_despues += raw_antes
            continue

        nuevo_json = json.dumps(contenido, ensure_ascii=False, indent=2)
        raw_despues = len(nuevo_json.encode("utf-8"))

        print(tr(f"{fname}: {podados_aqui}/{len(videos)} vídeos podados  "
                 f"({raw_antes/1024:.1f} KB -> {raw_despues/1024:.1f} KB)",
                 f"{fname}: {podados_aqui}/{len(videos)} videos pruned  "
                 f"({raw_antes/1024:.1f} KB -> {raw_despues/1024:.1f} KB)"))

        total_antes += raw_antes
        total_despues += raw_despues
        total_podados += podados_aqui

        if not DRY_RUN:
            BACKUP_DIR.mkdir(exist_ok=True)
            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            backup = BACKUP_DIR / f"{path.stem}_backup_{ts}.json"
            shutil.copy2(path, backup)
            with open(path, "w", encoding="utf-8") as out:
                out.write(nuevo_json)

    print()
    print(tr(f"Total podados: {total_podados} vídeos",
             f"Total pruned: {total_podados} videos"))
    print(tr(f"Tamaño total: {total_antes/1024:.1f} KB -> {total_despues/1024:.1f} KB "
             f"({(1 - total_despues/max(total_antes,1))*100:.0f}% menos)",
             f"Total size: {total_antes/1024:.1f} KB -> {total_despues/1024:.1f} KB "
             f"({(1 - total_despues/max(total_antes,1))*100:.0f}% smaller)"))

    if DRY_RUN:
        print(tr("\n(DRY RUN — no se ha escrito nada. Ejecuta con --apply para aplicar.)",
                 "\n(DRY RUN — nothing was written. Run with --apply to apply.)"))


if __name__ == "__main__":
    main()
