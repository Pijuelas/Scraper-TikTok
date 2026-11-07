#!/usr/bin/env python3
"""
transfer_to_pico.py · copia el estado y los MP4 a la Raspberry Pi Pico W
-----------------------------------------------------------------------
Se ejecuta en la Raspberry Pi 4 (o en cualquier equipo que tenga los
ficheros) y habla con la API de la Pico por LAN.

Uso:
  python3 transfer_to_pico.py --host 192.168.1.50
  python3 transfer_to_pico.py --host 192.168.4.1          # modo AP de la Pico
  python3 transfer_to_pico.py --host 192.168.1.50 --dry-run
  python3 transfer_to_pico.py --host 192.168.1.50 --only state
  python3 transfer_to_pico.py --host 192.168.1.50 --only videos

Reanudable: si un MP4 ya está en la Pico con el mismo tamaño, se salta.
Cada fichero se verifica por tamaño al terminar.
"""

import argparse
import http.client
import json
import os
import sys
import time

STAGING = "/home/piju/Scraper-TikTok-Pico"
VIDEOS = "/home/piju/Scraper-TikTok/Videos"
CHUNK = 64 * 1024


class PicoError(RuntimeError):
    pass


class Pico:
    def __init__(self, host, port=80, timeout=300):
        self.host = host
        self.port = port
        self.timeout = timeout

    def _open(self):
        return http.client.HTTPConnection(self.host, self.port, timeout=self.timeout)

    def request(self, method, path, body=None, headers=None, retries=3):
        headers = dict(headers or {})
        headers.setdefault("Connection", "close")
        last = None
        for attempt in range(1, retries + 1):
            conn = self._open()
            try:
                conn.request(method, path, body=body, headers=headers)
                resp = conn.getresponse()
                data = resp.read()
                if resp.status >= 400:
                    raise PicoError("%s %s → HTTP %s: %s" % (
                        method, path, resp.status, data.decode("utf-8", "replace")[:200]))
                if not data:
                    return {}
                try:
                    return json.loads(data.decode("utf-8"))
                except ValueError:
                    return {"raw": data.decode("utf-8", "replace")}
            except (OSError, http.client.HTTPException) as exc:
                last = exc
                if attempt == retries:
                    break
                time.sleep(2 * attempt)
            finally:
                conn.close()
        raise PicoError("%s %s falló tras %d intentos: %s" % (
            method, path, retries, last))

    def text(self, path, retries=3):
        """GET que devuelve el cuerpo tal cual (NDJSON, etc.)."""
        last = None
        for attempt in range(1, retries + 1):
            conn = self._open()
            try:
                conn.request("GET", path, headers={"Connection": "close"})
                resp = conn.getresponse()
                data = resp.read()
                if resp.status >= 400:
                    raise PicoError("GET %s → HTTP %s" % (path, resp.status))
                return data.decode("utf-8", "replace")
            except (OSError, http.client.HTTPException) as exc:
                last = exc
                if attempt == retries:
                    break
                time.sleep(2 * attempt)
            finally:
                conn.close()
        raise PicoError("GET %s falló tras %d intentos: %s" % (path, retries, last))

    def put_file(self, path, filepath, content_type, retries=3):
        size = os.path.getsize(filepath)
        last = None
        for attempt in range(1, retries + 1):
            conn = self._open()
            try:
                conn.putrequest("PUT", path)
                conn.putheader("Content-Length", str(size))
                conn.putheader("Content-Type", content_type)
                conn.putheader("Connection", "close")
                conn.endheaders()
                sent = 0
                with open(filepath, "rb") as fh:
                    while True:
                        chunk = fh.read(CHUNK)
                        if not chunk:
                            break
                        conn.send(chunk)
                        sent += len(chunk)
                resp = conn.getresponse()
                data = resp.read()
                if resp.status >= 400:
                    raise PicoError("PUT %s → HTTP %s: %s" % (
                        path, resp.status, data.decode("utf-8", "replace")[:200]))
                return json.loads(data.decode("utf-8"))
            except (OSError, http.client.HTTPException) as exc:
                last = exc
                if attempt == retries:
                    break
                print("    reintento %d/%d (%s)" % (attempt, retries, exc))
                time.sleep(2 * attempt)
            finally:
                conn.close()
        raise PicoError("PUT %s falló tras %d intentos: %s" % (path, retries, last))


def read_jsonl(path):
    with open(path, "r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                yield json.loads(line)


def human(n):
    if n >= 1024 ** 3:
        return "%.2f GB" % (n / 1024 ** 3)
    if n >= 1024 ** 2:
        return "%.1f MB" % (n / 1024 ** 2)
    if n >= 1024:
        return "%.0f KB" % (n / 1024)
    return "%d B" % n


def upload_state(pico, dry):
    state = os.path.join(STAGING, "state.jsonl")
    meta = os.path.join(STAGING, "meta.jsonl")
    if not os.path.exists(state):
        raise SystemExit("No existe %s" % state)

    size = os.path.getsize(state)
    print("\n[1/2] Estado global: %s (%s)" % (state, human(size)))
    if dry:
        print("      (dry-run) se omite")
    else:
        pico.put_file("/api/state", state, "application/x-ndjson")
        res = pico.request("POST", "/api/compact", body=b"{}",
                           headers={"Content-Type": "application/json"})
        print("      compactado: %s registros" % res.get("records"))

    msize = os.path.getsize(meta)
    print("[2/2] Metadatos: %s (%s)" % (meta, human(msize)))
    if dry:
        print("      (dry-run) se omite")
    else:
        pico.put_file("/api/meta", meta, "application/x-ndjson")
        pico.request("POST", "/api/commit-meta", body=b"{}",
                     headers={"Content-Type": "application/json"})
        print("      metadatos confirmados")


def remote_sizes(pico):
    out = {}
    try:
        for path, prefix in (("/api/videos", ""), ("/api/unmatched", "unmatched/")):
            text = pico.text(path)
            for line in text.splitlines():
                line = line.strip()
                if not line:
                    continue
                item = json.loads(line)
                key = str(item.get("id") or item.get("name"))
                out[prefix + key] = int(item["size"])
    except Exception as exc:
        print("      aviso: no se pudo listar los vídeos remotos (%s)" % exc)
    return out


def upload_videos(pico, dry):
    plan = list(read_jsonl(os.path.join(STAGING, "transfer_plan.jsonl")))
    if not plan:
        raise SystemExit("transfer_plan.jsonl está vacío")

    have = {} if dry else remote_sizes(pico)
    unmatched_map = []
    unmatched_n = 0

    total_bytes = sum(p["size"] for p in plan)
    done_bytes = 0
    copied = 0
    skipped = 0
    failed = []

    print("\nVídeos a transferir: %d (%s)" % (len(plan), human(total_bytes)))
    print("Ya presentes en la Pico: %d" % len(have))

    started = time.time()
    for i, item in enumerate(plan, 1):
        src = os.path.join(VIDEOS, item["src"])
        size = item["size"]
        dest = item["dest"]

        if not os.path.exists(src):
            failed.append((dest, "origen inexistente"))
            print("  [%d/%d] FALTA %s" % (i, len(plan), item["src"]))
            continue

        actual = os.path.getsize(src)
        if actual != size:
            print("  [%d/%d] aviso: tamaño cambió %s (%d → %d)" % (
                i, len(plan), item["src"], size, actual))
            size = actual

        if dest.startswith("videos/unmatched/"):
            unmatched_n += 1
            remote_name = "u%04d" % unmatched_n
            path = "/api/unmatched/%s.mp4" % remote_name
            remote_key = "unmatched/" + remote_name
            unmatched_map.append({"remote": remote_name, "original": item["src"]})
        else:
            vid = item["id"]
            path = "/api/videos/%s.mp4" % vid
            remote_key = vid

        if remote_key in have and have[remote_key] == size:
            skipped += 1
            done_bytes += size
            print("  [%d/%d] ya está  %s" % (i, len(plan), remote_key))
            continue

        if dry:
            print("  [%d/%d] (dry-run) %s → %s (%s)" % (
                i, len(plan), item["src"], path, human(size)))
            done_bytes += size
            copied += 1
            continue

        t0 = time.time()
        try:
            pico.put_file(path, src, "video/mp4")
        except Exception as exc:
            failed.append((dest, str(exc)))
            print("  [%d/%d] ERROR %s: %s" % (i, len(plan), item["src"], exc))
            continue

        done_bytes += size
        copied += 1
        speed = size / max(0.001, time.time() - t0)
        pct = 100.0 * done_bytes / max(1, total_bytes)
        eta = (total_bytes - done_bytes) / max(1.0, done_bytes / max(0.001, time.time() - started))
        print("  [%d/%d] %5.1f%%  %-14s %s  %s/s  ETA %s" % (
            i, len(plan), pct, remote_key, human(size), human(speed),
            "%dm%02ds" % (int(eta) // 60, int(eta) % 60)))

    if unmatched_map:
        out = os.path.join(STAGING, "unmatched_map.json")
        with open(out, "w", encoding="utf-8") as fh:
            json.dump(unmatched_map, fh, ensure_ascii=False, indent=2)
        print("\nMapa de no emparejados: %s" % out)

    print("\n=== RESUMEN VÍDEOS ===")
    print("  copiados : %d" % copied)
    print("  ya estaban: %d" % skipped)
    print("  fallidos : %d" % len(failed))
    for dest, why in failed:
        print("    - %s: %s" % (dest, why))
    return failed


def verify(pico):
    print("\n=== VERIFICACIÓN ===")
    health = pico.request("GET", "/api/health")
    print("  state: %s | changes: %s | meta: %s | libres: %s | MP4: %s" % (
        human(health.get("state_bytes", 0)),
        human(health.get("changes_bytes", 0)),
        human(health.get("meta_bytes", 0)),
        human(health.get("free_bytes", 0)),
        health.get("videos", "?")))

    plan_path = os.path.join(STAGING, "transfer_plan.jsonl")
    if not os.path.exists(plan_path):
        return True
    plan = [p for p in read_jsonl(plan_path)
            if not p["dest"].startswith("videos/unmatched/")]
    have = remote_sizes(pico)
    missing = [p for p in plan if str(p["id"]) not in have]
    bad = [p for p in plan if str(p["id"]) in have and have[str(p["id"])] != p["size"]]
    print("  plan (emparejados): %d | presentes: %d | faltan: %d | tamaño distinto: %d" % (
        len(plan), len(plan) - len(missing), len(missing), len(bad)))
    if missing:
        print("  faltan:", ", ".join(str(p["id"]) for p in missing[:10]))
    if bad:
        print("  tamaño distinto:", ", ".join(str(p["id"]) for p in bad[:10]))
    return not missing and not bad


def main():
    global STAGING, VIDEOS

    ap = argparse.ArgumentParser(description="Copia el estado y los MP4 a la Pico W")
    ap.add_argument("--host", required=True, help="IP de la Pico (o 192.168.4.1 en modo AP)")
    ap.add_argument("--port", type=int, default=80)
    ap.add_argument("--only", choices=["all", "state", "videos"], default="all")
    ap.add_argument("--staging", default=STAGING, help="carpeta con state.jsonl y planes")
    ap.add_argument("--videos", default=VIDEOS, help="carpeta Videos original")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--skip-verify", action="store_true")
    args = ap.parse_args()

    STAGING = args.staging
    VIDEOS = args.videos

    pico = Pico(args.host, args.port)

    print("Conectando con la Pico en %s:%d …" % (args.host, args.port))
    health = pico.request("GET", "/api/health")
    print("OK · SD libre: %s · MP4 actuales: %s" % (
        human(health.get("free_bytes", 0)), health.get("videos", "?")))

    if args.only in ("all", "state"):
        upload_state(pico, args.dry_run)

    failed = []
    if args.only in ("all", "videos"):
        failed = upload_videos(pico, args.dry_run)

    ok = True
    if not args.dry_run and not args.skip_verify and args.only != "state":
        ok = verify(pico)

    print("\n%s" % ("TRANSFERENCIA COMPLETA" if ok and not failed else
                    "TRANSFERENCIA CON INCIDENCIAS"))
    return 0 if ok and not failed else 1


if __name__ == "__main__":
    sys.exit(main())
