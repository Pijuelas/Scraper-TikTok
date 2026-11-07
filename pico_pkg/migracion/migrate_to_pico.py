#!/usr/bin/env python3
"""
Migra el estado actual de Scraper-TikTok (6 JSON por keyword) al formato
mínimo de la Pico, sin modificar nada del proyecto original.

Salida en /home/piju/Scraper-TikTok-Pico/:
  - state.jsonl        : {id, keywords, status, views, likes}  (IDs únicos)
  - meta.jsonl         : {id, title, description, url}         (sidecar)
  - media_manifest.json: empareja cada MP4 con su id
  - migration_report.json
"""
import json, glob, os, re, collections, hashlib
from difflib import SequenceMatcher

SRC = "/home/piju/Scraper-TikTok"
OUT = "/home/piju/Scraper-TikTok-Pico"
DATA = os.path.join(SRC, "Data")
VIDEOS = os.path.join(SRC, "Videos")

STATUS_PRIORITY = {
    "uploaded": 6,
    "approved": 5,
    "error": 4,
    "rejected": 3,
    "pending": 2,
    "new": 1,
}


def limpiar_nombre(texto):
    texto = re.sub(r'[\\/*?:"<>|]', "", texto or "")
    texto = re.sub(r"\s+", " ", texto).strip()
    return texto[:150]


def status_of(v):
    if v.get("uploaded"):
        return "uploaded"
    if v.get("download_skipped"):
        return "error"
    s = (v.get("status") or "").lower()
    if s == "approved":
        return "approved"
    if s == "rejected":
        return "rejected"
    if s == "pending":
        return "pending" if v.get("seen") else "new"
    return "new"


def review_key(v):
    # Los registros podados no tienen review_date; los demás sí.
    return v.get("review_date") or ""


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def merge_status(records):
    """records: lista de (keyword, dict). Devuelve (status, conflicto)."""
    statuses = {status_of(v) for _, v in records}
    if "uploaded" in statuses:
        return "uploaded", len(statuses) > 1
    if "approved" in statuses:
        return "approved", len(statuses) > 1
    if "error" in statuses:
        return "error", len(statuses) > 1
    if "rejected" in statuses:
        return "rejected", len(statuses) > 1
    if "pending" in statuses:
        return "pending", len(statuses) > 1
    return "new", len(statuses) > 1


def main():
    os.makedirs(OUT, exist_ok=True)

    by_id = collections.defaultdict(list)
    per_keyword = {}
    total_records = 0
    field_counts = collections.Counter()

    for f in sorted(glob.glob(os.path.join(DATA, "*.json"))):
        kw = os.path.basename(f)[:-5]
        with open(f, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, dict):
            data = data.get("videos", [])
        per_keyword[kw] = data
        total_records += len(data)
        for v in data:
            field_counts.update(v.keys())
            by_id[v["id"]].append((kw, v))

    state_rows = []
    meta_rows = []
    status_counts = collections.Counter()
    keyword_counts = collections.Counter()
    conflicts = []

    for vid, records in by_id.items():
        status, conflict = merge_status(records)
        if conflict:
            conflicts.append({
                "id": vid,
                "keywords": sorted({kw for kw, _ in records}),
                "statuses": {kw: status_of(v) for kw, v in records},
                "elegido": status,
            })

        keywords = sorted({kw for kw, _ in records})
        for kw in keywords:
            keyword_counts[kw] += 1

        views = max([int(v.get("views") or 0) for _, v in records] or [0])
        likes = max([int(v.get("likes") or 0) for _, v in records] or [0])

        state_rows.append({
            "id": vid,
            "keywords": ",".join(keywords),
            "status": status,
            "views": views,
            "likes": likes,
        })
        status_counts[status] += 1

        # Sidecar: elegir el registro con review_date más reciente, o el
        # primero que tenga título/url.
        best = max(records, key=lambda kv: review_key(kv[1]))
        title = best[1].get("title") or ""
        description = best[1].get("description") or ""
        url = best[1].get("url") or ""
        if not title and not description and not url:
            for _, v in records:
                title = title or (v.get("title") or "")
                description = description or (v.get("description") or "")
                url = url or (v.get("url") or "")
                if title or description or url:
                    break
        meta_rows.append({
            "id": vid,
            "title": title,
            "description": description,
            "url": url,
        })

    state_rows.sort(key=lambda r: r["id"])
    meta_rows.sort(key=lambda r: r["id"])

    with open(os.path.join(OUT, "state.jsonl"), "w", encoding="utf-8") as fh:
        for row in state_rows:
            fh.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")

    with open(os.path.join(OUT, "meta.jsonl"), "w", encoding="utf-8") as fh:
        for row in meta_rows:
            fh.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")

    # ── Emparejar MP4 con ids ─────────────────────────────────────────────
    # Índice por keyword: título limpio -> [(id, status), ...]
    kw_index = collections.defaultdict(list)
    for kw, data in per_keyword.items():
        for v in data:
            t = limpiar_nombre(v.get("title") or "")
            if t:
                kw_index[kw].append((v["id"], status_of(v), t))

    all_index = []
    for kw, data in per_keyword.items():
        for v in data:
            t = limpiar_nombre(v.get("title") or "")
            if t:
                all_index.append((v["id"], status_of(v), t, kw))

    manifest = []
    unmatched = []
    for path in sorted(glob.glob(os.path.join(VIDEOS, "**", "*.mp4"), recursive=True)):
        rel = os.path.relpath(path, VIDEOS)
        parts = rel.split(os.sep)
        kw = parts[0] if len(parts) > 1 else ""
        stem = os.path.splitext(os.path.basename(path))[0]
        # Quitar prefijos de tags: "*Upload Automatico* - "
        title_part = re.sub(r"^(\*[^*]+\*\s*)+-\s*", "", stem).strip()

        chosen = None
        score = None
        how = None

        # 1) Exacto en la misma keyword.
        candidates = kw_index.get(kw, [])
        exact = [(vid, st, t) for vid, st, t in candidates if t == title_part]
        if exact:
            exact.sort(key=lambda x: (-STATUS_PRIORITY.get(x[1], 0), x[0]))
            chosen, score, how = exact[0][0], 1.0, "exact"
        else:
            # 2) Exacto en cualquier keyword.
            global_exact = [x for x in all_index if x[2] == title_part] if title_part else []
            if global_exact:
                global_exact.sort(key=lambda x: (-STATUS_PRIORITY.get(x[1], 0), x[0]))
                chosen, score, how = global_exact[0][0], 1.0, "exact_global"
            elif title_part:
                # 3) Fuzzy solo si la parte anterior al primer '#' coincide
                #    exactamente (evita confundir "w fabiana" con "w agutin").
                pref = title_part.split("#")[0].strip().lower()
                best = None
                if pref:
                    for vid, st, t, _kw in all_index:
                        pref_t = t.split("#")[0].strip().lower()
                        if pref_t != pref:
                            continue
                        r = SequenceMatcher(None, t, title_part).ratio()
                        if r >= 0.85 and (best is None or r > best[0]):
                            best = (r, vid, st)
                if best:
                    chosen, score, how = best[1], best[0], "fuzzy"

        entry = {
            "file": rel,
            "keyword": kw,
            "size": os.path.getsize(path),
            "sha256": sha256_file(path),
            "title": title_part,
        }
        if chosen:
            entry.update({"id": chosen, "match": how, "score": round(score, 3),
                          "dest": "videos/%s.mp4" % chosen})
            manifest.append(entry)
        else:
            entry.update({"id": None, "match": "unmatched", "score": None,
                          "dest": "videos/unmatched/%s" % os.path.basename(path)})
            unmatched.append(entry)

    # Duplicados: un mismo id con varios MP4. Se queda el de mayor tamaño
    # como videos/<id>.mp4; si el contenido es idéntico se omite la copia,
    # y si es distinto se guarda en videos/duplicates/.
    by_video_id = collections.defaultdict(list)
    for m in manifest:
        by_video_id[m["id"]].append(m)
    duplicate_ids = {}
    identical_duplicates = []
    for vid, items in by_video_id.items():
        if len(items) > 1:
            items.sort(key=lambda x: (-x["size"], x["file"]))
            duplicate_ids[vid] = [x["file"] for x in items]
            main = items[0]
            for extra in items[1:]:
                if extra["sha256"] == main["sha256"]:
                    extra["dest"] = None
                    extra["duplicate_identical"] = True
                    identical_duplicates.append(extra["file"])
                else:
                    extra["dest"] = "videos/duplicates/%s__%s" % (
                        vid, os.path.basename(extra["file"]))

    with open(os.path.join(OUT, "media_manifest.json"), "w", encoding="utf-8") as fh:
        json.dump({"videos": manifest, "unmatched": unmatched}, fh,
                  ensure_ascii=False, indent=2)

    # Plan de transferencia (una línea por fichero) para el script de copia.
    plan_path = os.path.join(OUT, "transfer_plan.jsonl")
    with open(plan_path, "w", encoding="utf-8") as fh:
        for m in manifest:
            if not m.get("dest"):
                continue
            fh.write(json.dumps({"src": m["file"], "dest": m["dest"],
                                 "id": m["id"], "size": m["size"],
                                 "sha256": m["sha256"]},
                                ensure_ascii=False) + "\n")
        for m in unmatched:
            fh.write(json.dumps({"src": m["file"], "dest": m["dest"],
                                 "id": None, "size": m["size"],
                                 "sha256": m["sha256"]},
                                ensure_ascii=False) + "\n")

    approved_without_title = [
        r["id"] for r in meta_rows
        if r["id"] in {s["id"] for s in state_rows if s["status"] in ("approved", "error")}
        and not r["title"]
    ]

    report = {
        "fuente": SRC,
        "destino": OUT,
        "registros_totales": total_records,
        "ids_unicos": len(by_id),
        "duplicados_entre_keywords": total_records - len(by_id),
        "estado": dict(status_counts),
        "por_keyword": dict(keyword_counts),
        "conflictos_de_estado": len(conflicts),
        "conflictos": conflicts,
        "mp4_totales": len(manifest) + len(unmatched),
        "mp4_emparejados": len(manifest),
        "mp4_exactos": sum(1 for m in manifest if m["match"] == "exact"),
        "mp4_exactos_global": sum(1 for m in manifest if m["match"] == "exact_global"),
        "mp4_fuzzy": sum(1 for m in manifest if m["match"] == "fuzzy"),
        "mp4_sin_emparejar": len(unmatched),
        "mp4_sin_emparejar_lista": unmatched,
        "ids_con_varios_mp4": duplicate_ids,
        "mp4_duplicados_identicos": len(identical_duplicates),
        "mp4_duplicados_identicos_lista": identical_duplicates,
        "mp4_a_transferir": len([m for m in manifest if m.get("dest")]) + len(unmatched),
        "approved_o_error_sin_titulo": approved_without_title,
        "campos_origen": dict(field_counts),
    }
    with open(os.path.join(OUT, "migration_report.json"), "w", encoding="utf-8") as fh:
        json.dump(report, fh, ensure_ascii=False, indent=2)

    print("=== MIGRACIÓN ===")
    print("Registros origen:", total_records)
    print("IDs únicos:", len(by_id))
    print("Duplicados entre keywords:", total_records - len(by_id))
    print("Estados:", dict(status_counts))
    print("Conflictos de estado:", len(conflicts))
    print("MP4:", len(manifest) + len(unmatched),
          "| exactos:", report["mp4_exactos"],
          "| exactos global:", report["mp4_exactos_global"],
          "| fuzzy:", report["mp4_fuzzy"],
          "| sin emparejar:", len(unmatched),
          "| ids con varios MP4:", len(duplicate_ids),
          "| duplicados idénticos omitidos:", len(identical_duplicates),
          "| a transferir:", report["mp4_a_transferir"])
    print("Approved/error sin título:", len(approved_without_title))
    print("Salida:", OUT)


if __name__ == "__main__":
    main()
