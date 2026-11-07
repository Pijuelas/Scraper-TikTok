"""
main.py · TikCurator en Raspberry Pi Pico W
-------------------------------------------
Servidor HTTP mínimo + API de estado. La Pico NO parsea el estado
completo: sirve state.jsonl / changes.jsonl y el navegador los mezcla.

Rutas
  GET  /                        UI
  GET  /app.js /style.css       recursos
  GET  /api/state               state.jsonl (NDJSON)
  GET  /api/changes             changes.jsonl (NDJSON)
  GET  /api/meta                meta.jsonl (NDJSON)
  GET  /api/health              estado de la SD
  GET  /api/videos              lista de MP4 (NDJSON: id y tamaño)
  POST /api/changes             añade uno o varios registros
  PUT  /api/state               sube el estado compactado a state.tmp
  POST /api/compact             confirma state.tmp y vacía changes.jsonl
  PUT  /api/meta                sube meta.jsonl
  GET/PUT/DELETE /api/videos/<id>.mp4
  GET/PUT/DELETE /api/unmatched/<n>.mp4
"""

import sys
import os
import gc
import time
import json

# MicroPython antiguo solo tiene uasyncio.
try:
    import asyncio  # noqa: F401
except ImportError:
    import uasyncio as asyncio
    sys.modules["asyncio"] = asyncio

import machine
import sdcard
from microdot import Microdot, Response, Request

try:
    import secrets as _cfg
except ImportError:
    _cfg = None

# ── configuración ────────────────────────────────────────────────────────
SD_MOUNT = "/sd"
WWW_DIR = "/www"
VIDEOS_DIR = SD_MOUNT + "/videos"
UNMATCHED_DIR = VIDEOS_DIR + "/unmatched"

SPI_ID = getattr(_cfg, "SD_SPI_ID", 0) if _cfg else 0
PIN_SCK = getattr(_cfg, "SD_SCK", 18) if _cfg else 18
PIN_MOSI = getattr(_cfg, "SD_MOSI", 19) if _cfg else 19
PIN_MISO = getattr(_cfg, "SD_MISO", 16) if _cfg else 16
PIN_CS = getattr(_cfg, "SD_CS", 17) if _cfg else 17
SD_BAUDRATE = getattr(_cfg, "SD_BAUDRATE", 4000000) if _cfg else 4000000

STATE = SD_MOUNT + "/state.jsonl"
CHANGES = SD_MOUNT + "/changes.jsonl"
META = SD_MOUNT + "/meta.jsonl"
STATE_TMP = STATE + ".tmp"
META_TMP = META + ".tmp"

STATUSES = ("new", "pending", "approved", "rejected", "uploaded", "error")

# Subidas de vídeo: hasta 64 MB por petición, en streaming.
Request.max_content_length = 64 * 1024 * 1024
Request.max_body_length = 16 * 1024
Response.send_file_buffer_size = 2048

app = Microdot()

# ── SD ───────────────────────────────────────────────────────────────────

def mount_sd():
    """Monta la microSD. Reintenta por si el módulo tarda en estabilizar."""
    try:
        os.mkdir(SD_MOUNT)
    except OSError:
        pass
    last = None
    for _ in range(6):
        try:
            spi = machine.SPI(
                SPI_ID,
                baudrate=SD_BAUDRATE,
                polarity=0,
                phase=0,
                sck=machine.Pin(PIN_SCK),
                mosi=machine.Pin(PIN_MOSI),
                miso=machine.Pin(PIN_MISO),
            )
            sd = sdcard.SDCard(spi, machine.Pin(PIN_CS), baudrate=SD_BAUDRATE)
            os.mount(sd, SD_MOUNT)
            return True
        except Exception as exc:  # noqa: BLE001
            last = exc
            time.sleep(1)
    print("SD: no se pudo montar:", last)
    return False


def touch(path):
    try:
        os.stat(path)
    except OSError:
        with open(path, "w") as fh:
            fh.write("")


def ensure_layout():
    for path in (VIDEOS_DIR, UNMATCHED_DIR):
        try:
            os.mkdir(path)
        except OSError:
            pass
    touch(STATE)
    touch(CHANGES)
    touch(META)


def clean_tmp():
    """Un corte de luz deja .tmp a medias; se borran al arrancar."""
    for folder in (SD_MOUNT, VIDEOS_DIR, UNMATCHED_DIR):
        try:
            names = os.listdir(folder)
        except OSError:
            continue
        for name in names:
            if name.endswith(".tmp"):
                try:
                    os.remove(folder + "/" + name)
                except OSError:
                    pass


def count_lines(path):
    n = 0
    try:
        with open(path, "rb") as fh:
            while fh.readline():
                n += 1
    except OSError:
        pass
    return n


def file_size(path):
    try:
        return os.stat(path)[6]
    except OSError:
        return 0


def free_bytes():
    try:
        st = os.statvfs(SD_MOUNT)
        return st[0] * st[4]
    except Exception:
        return 0


def replace_file(tmp, dst, bak=None):
    """rename() en FAT no sobrescribe: se aparta el anterior como .bak."""
    if bak:
        try:
            os.remove(bak)
        except OSError:
            pass
        try:
            os.rename(dst, bak)
        except OSError:
            pass
    else:
        try:
            os.remove(dst)
        except OSError:
            pass
    os.rename(tmp, dst)


def json_response(data, code=200):
    return Response(
        body=json.dumps(data),
        status_code=code,
        headers={"Content-Type": "application/json; charset=utf-8"},
    )


def error(msg, code=400):
    return json_response({"error": msg}, code)


# ── UI ───────────────────────────────────────────────────────────────────

@app.get("/")
async def index(req):
    return Response.send_file(WWW_DIR + "/index.html",
                              content_type="text/html; charset=utf-8",
                              max_age=0)


@app.get("/app.js")
async def app_js(req):
    return Response.send_file(WWW_DIR + "/app.js",
                              content_type="application/javascript; charset=utf-8",
                              max_age=0)


@app.get("/style.css")
async def style_css(req):
    return Response.send_file(WWW_DIR + "/style.css",
                              content_type="text/css; charset=utf-8",
                              max_age=0)


@app.get("/favicon.ico")
async def favicon(req):
    return Response(body=b"", status_code=204)


# ── estado ───────────────────────────────────────────────────────────────

@app.get("/api/state")
async def get_state(req):
    return Response.send_file(STATE, content_type="application/x-ndjson", max_age=0)


@app.get("/api/changes")
async def get_changes(req):
    return Response.send_file(CHANGES, content_type="application/x-ndjson", max_age=0)


@app.get("/api/meta")
async def get_meta(req):
    return Response.send_file(META, content_type="application/x-ndjson", max_age=0)


@app.get("/api/health")
async def health(req):
    videos = 0
    try:
        for name in os.listdir(VIDEOS_DIR):
            if name.endswith(".mp4"):
                videos += 1
    except OSError:
        pass
    return json_response({
        "ok": True,
        "free_bytes": free_bytes(),
        "state_bytes": file_size(STATE),
        "changes_bytes": file_size(CHANGES),
        "changes_lines": count_lines(CHANGES),
        "meta_bytes": file_size(META),
        "videos": videos,
    })


def sanitize_record(item):
    if not isinstance(item, dict):
        return None
    vid = str(item.get("id") or "")
    if not vid.isdigit():
        return None
    status = item.get("status")
    if status not in STATUSES:
        return None
    keywords = item.get("keywords") or ""
    if not isinstance(keywords, str):
        return None
    try:
        views = int(item.get("views") or 0)
        likes = int(item.get("likes") or 0)
    except (TypeError, ValueError):
        return None
    if views < 0 or likes < 0:
        return None
    return {"id": vid, "keywords": keywords, "status": status,
            "views": views, "likes": likes}


async def read_body(req, limit=32768):
    """Cuerpo pequeño (cambios). Si supera max_body_length llega en stream."""
    if req.body:
        return req.body
    total = req.content_length
    if total <= 0 or total > limit:
        return b""
    chunks = []
    remain = total
    while remain > 0:
        chunk = await req.stream.read(min(2048, remain))
        if not chunk:
            break
        chunks.append(chunk)
        remain -= len(chunk)
    return b"".join(chunks)


@app.post("/api/changes")
async def post_changes(req):
    body = await read_body(req)
    if not body:
        return error("cuerpo vacío o demasiado grande")
    try:
        data = json.loads(body.decode())
    except Exception:
        return error("JSON inválido")

    items = data if isinstance(data, list) else [data]
    valid = []
    for item in items:
        rec = sanitize_record(item)
        if rec:
            valid.append(rec)
    if not valid:
        return error("ningún registro válido")

    with open(CHANGES, "a") as fh:
        for rec in valid:
            fh.write(json.dumps(rec) + "\n")
        fh.flush()

    return json_response({"ok": True, "appended": len(valid)})


# ── subida / compactación del estado ─────────────────────────────────────

async def receive_to(req, path):
    total = req.content_length
    if total <= 0:
        raise ValueError("Content-Length requerido")
    if total > free_bytes() + 65536:
        raise OSError("no hay espacio en la SD")

    remain = total
    tmp = path + ".tmp"
    fh = open(tmp, "wb")
    try:
        while remain > 0:
            chunk = await req.stream.read(min(4096, remain))
            if not chunk:
                raise OSError("cuerpo incompleto")
            fh.write(chunk)
            remain -= len(chunk)
        fh.flush()
    except Exception:
        try:
            fh.close()
        except Exception:
            pass
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise
    fh.close()
    gc.collect()
    return total


@app.put("/api/state")
async def put_state(req):
    try:
        n = await receive_to(req, STATE)  # escribe en /sd/state.tmp
    except Exception as exc:
        return error("subida fallida: %s" % exc, 500)
    return json_response({"ok": True, "bytes": n, "pending_commit": True})


@app.put("/api/meta")
async def put_meta(req):
    try:
        n = await receive_to(req, META)  # escribe en /sd/meta.tmp
    except Exception as exc:
        return error("subida fallida: %s" % exc, 500)
    return json_response({"ok": True, "bytes": n, "pending_commit": True})


@app.post("/api/compact")
async def compact(req):
    if file_size(STATE_TMP) <= 0:
        return error("no hay state.tmp pendiente")
    records = count_lines(STATE_TMP)
    if records == 0:
        return error("state.tmp está vacío")
    try:
        replace_file(STATE_TMP, STATE, STATE + ".bak")
        with open(CHANGES, "w") as fh:
            fh.write("")
        gc.collect()
    except Exception as exc:
        return error("no se pudo compactar: %s" % exc, 500)
    return json_response({"ok": True, "records": records})


@app.post("/api/commit-meta")
async def commit_meta(req):
    if file_size(META_TMP) <= 0:
        return error("no hay meta.tmp pendiente")
    try:
        replace_file(META_TMP, META, META + ".bak")
        gc.collect()
    except Exception as exc:
        return error("no se pudo confirmar meta: %s" % exc, 500)
    return json_response({"ok": True, "bytes": file_size(META)})


# ── vídeos ───────────────────────────────────────────────────────────────

def safe_mp4(name):
    if not name:
        return None
    if name.endswith(".mp4"):
        base = name[:-4]
    else:
        base = name
    if base.isdigit():
        return base + ".mp4"
    # no emparejados: u0001.mp4
    if base[:1] == "u" and base[1:].isdigit():
        return base + ".mp4"
    return None


@app.get("/api/videos")
async def list_videos(req):
    rows = []
    try:
        names = os.listdir(VIDEOS_DIR)
    except OSError:
        names = []
    for name in names:
        if name.endswith(".mp4"):
            rows.append('{"id":"%s","size":%d}' % (name[:-4],
                                                   file_size(VIDEOS_DIR + "/" + name)))
    body = "\n".join(rows)
    return Response(body=body, headers={"Content-Type": "application/x-ndjson"})


@app.get("/api/videos/<name>")
async def get_video(req, name):
    fname = safe_mp4(name)
    if not fname:
        return error("nombre no válido", 400)
    path = VIDEOS_DIR + "/" + fname
    if not file_size(path):
        return error("no existe", 404)
    return Response.send_file(path, content_type="video/mp4", max_age=0)


@app.put("/api/videos/<name>")
async def put_video(req, name):
    fname = safe_mp4(name)
    if not fname:
        return error("nombre no válido", 400)
    path = VIDEOS_DIR + "/" + fname
    try:
        n = await receive_to(req, path)
        replace_file(path + ".tmp", path, None)
    except Exception as exc:
        return error("subida fallida: %s" % exc, 500)
    return json_response({"ok": True, "id": fname[:-4], "bytes": n})


@app.delete("/api/videos/<name>")
async def delete_video(req, name):
    fname = safe_mp4(name)
    if not fname:
        return error("nombre no válido", 400)
    try:
        os.remove(VIDEOS_DIR + "/" + fname)
    except OSError:
        return error("no existe", 404)
    return json_response({"ok": True})


@app.get("/api/unmatched")
async def list_unmatched(req):
    rows = []
    try:
        names = os.listdir(UNMATCHED_DIR)
    except OSError:
        names = []
    for name in names:
        if name.endswith(".mp4"):
            rows.append('{"name":"%s","size":%d}' % (name[:-4],
                                                     file_size(UNMATCHED_DIR + "/" + name)))
    return Response(body="\n".join(rows),
                    headers={"Content-Type": "application/x-ndjson"})


@app.get("/api/unmatched/<name>")
async def get_unmatched(req, name):
    fname = safe_mp4(name)
    if not fname:
        return error("nombre no válido", 400)
    path = UNMATCHED_DIR + "/" + fname
    if not file_size(path):
        return error("no existe", 404)
    return Response.send_file(path, content_type="video/mp4", max_age=0)


@app.put("/api/unmatched/<name>")
async def put_unmatched(req, name):
    fname = safe_mp4(name)
    if not fname:
        return error("nombre no válido", 400)
    path = UNMATCHED_DIR + "/" + fname
    try:
        n = await receive_to(req, path)
        replace_file(path + ".tmp", path, None)
    except Exception as exc:
        return error("subida fallida: %s" % exc, 500)
    return json_response({"ok": True, "name": fname, "bytes": n})


# ── arranque ─────────────────────────────────────────────────────────────

def start():
    if not mount_sd():
        print("Sin SD no hay estado. Reinicia con la tarjeta insertada.")
        return
    ensure_layout()
    clean_tmp()
    print("Estado: %d registros | %d cambios | %d bytes libres" % (
        count_lines(STATE), count_lines(CHANGES), free_bytes()))
    gc.collect()
    app.run(host="0.0.0.0", port=80)


if __name__ == "__main__":
    start()
