"""
server.py — Servidor local para TikCurator
Expone los JSON de la carpeta Data/ vía HTTP y sirve la web estática.

Uso:
    python server.py              # puerto de config.json (8080 por defecto)
    python server.py --port 9000  # puerto personalizado

Luego abre en el navegador:
    http://localhost:8080          (mismo equipo)
    http://<IP-del-equipo>:8080    (otro equipo en la red local)
"""

import argparse
import json
import os
import shutil
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

from i18n import idioma_desde_accept_language, tr

try:
    from config_runtime import cargar_config
    _puerto_cfg = int(cargar_config().get("web", {}).get("puerto", 8080))
    DEFAULT_PORT = _puerto_cfg if 1 <= _puerto_cfg <= 65535 else 8080
except Exception:
    DEFAULT_PORT = 8080

# ── Rutas ──────────────────────────────────────────────────────────────────
BASE_DIR      = Path(__file__).parent
DATA_DIR      = BASE_DIR / "Data"
WEB_FILE      = BASE_DIR / "tiktok-curator.html"
MANIFEST_FILE = BASE_DIR / "manifest.json"
SW_FILE       = BASE_DIR / "sw.js"
UI_I18N_FILE  = BASE_DIR / "ui_i18n.js"
ICONS_DIR     = BASE_DIR / "icons"

DATA_DIR.mkdir(exist_ok=True)

# Archivos estáticos servidos tal cual, cada uno con su content-type.
# Necesarios para que la web sea instalable como PWA (Añadir a pantalla de inicio).
STATIC_FILES = {
    "/manifest.json": (MANIFEST_FILE, "application/manifest+json"),
    "/sw.js":         (SW_FILE, "application/javascript"),
    "/ui_i18n.js":    (UI_I18N_FILE, "application/javascript"),
}


def safe_path(filename: str) -> Path | None:
    """Valida que el archivo esté dentro de Data/ y sea un .json seguro."""
    name = Path(unquote(filename)).name   # strip any path traversal
    if not name.endswith(".json") or ".." in name or "/" in name or "\\" in name:
        return None
    return DATA_DIR / name


class Handler(BaseHTTPRequestHandler):

    # Sin esto, una conexión colgada (móvil que se queda abierto, red que
    # corta a medias, etc.) se queda esperando datos para siempre. Al ser
    # un servidor de un solo hilo por defecto, eso bloqueaba TODA la web
    # para el resto de usuarios hasta reiniciar el servicio manualmente.
    timeout = 30

    def log_message(self, fmt, *args):
        # Log limpio sin spam de requests estáticos
        if not any(x in args[0] for x in ("favicon", ".css", ".js", ".png")):
            print(f"  {self.address_string()}  {args[0]}")

    def send_json(self, code: int, data):
        body = json.dumps(data, ensure_ascii=False, indent=2).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", len(body))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def _m(self, es: str, en: str) -> str:
        """Mensaje de error en el idioma del navegador (Accept-Language)."""
        idioma = idioma_desde_accept_language(self.headers.get("Accept-Language"))
        return en if idioma == "en" else es

    def send_error_json(self, code: int, msg: str):
        self.send_json(code, {"error": msg})

    def do_OPTIONS(self):
        self.send_response(200)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_GET(self):
        parsed = urlparse(self.path)
        path   = parsed.path.rstrip("/") or "/"

        # ── Servir la web ──────────────────────────────────────────────────
        if path in ("/", "/index.html", "/tiktok-curator.html"):
            if not WEB_FILE.exists():
                self.send_error_json(404, self._m(f"No se encontró {WEB_FILE.name}", f"File not found: {WEB_FILE.name}"))
                return
            body = WEB_FILE.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", len(body))
            self.end_headers()
            self.wfile.write(body)
            return

        # ── PWA: manifest.json / sw.js ───────────────────────────────────────
        if path in STATIC_FILES:
            fpath, content_type = STATIC_FILES[path]
            if not fpath.exists():
                self.send_error_json(404, self._m(f"No se encontró {fpath.name}", f"File not found: {fpath.name}"))
                return
            body = fpath.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", f"{content_type}; charset=utf-8")
            self.send_header("Content-Length", len(body))
            # El service worker debe controlar todo el scope ("/"); sin esta
            # cabecera el navegador lo restringiría a la carpeta donde vive.
            if path == "/sw.js":
                self.send_header("Service-Worker-Allowed", "/")
            self.end_headers()
            self.wfile.write(body)
            return

        # ── PWA: iconos ────────────────────────────────────────────────────
        if path.startswith("/icons/"):
            name = Path(unquote(path)).name
            if not name.endswith(".png") or ".." in name or "/" in name:
                self.send_error_json(400, self._m("Nombre de icono no válido", "Invalid icon name"))
                return
            fpath = ICONS_DIR / name
            if not fpath.exists():
                self.send_error_json(404, self._m(f"Icono no encontrado: {name}", f"Icon not found: {name}"))
                return
            body = fpath.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Content-Length", len(body))
            self.send_header("Cache-Control", "public, max-age=604800")
            self.end_headers()
            self.wfile.write(body)
            return

        # ── API: listar archivos ───────────────────────────────────────────
        if path == "/api/files":
            files = []
            for f in sorted(DATA_DIR.glob("*.json")):
                stat = f.stat()
                files.append({
                    "name":     f.name,
                    "size":     stat.st_size,
                    "modified": datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M"),
                })
            self.send_json(200, files)
            return

        # ── API: leer un archivo ───────────────────────────────────────────
        if path.startswith("/api/files/"):
            filename = path[len("/api/files/"):]
            fpath    = safe_path(filename)
            if fpath is None:
                self.send_error_json(400, self._m("Nombre de archivo no válido", "Invalid file name"))
                return
            if not fpath.exists():
                self.send_error_json(404, self._m(f"Archivo no encontrado: {filename}", f"File not found: {filename}"))
                return
            body = fpath.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", len(body))
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(body)
            return

        self.send_error_json(404, self._m(f"Ruta no encontrada: {path}", f"Route not found: {path}"))

    def do_PUT(self):
        parsed = urlparse(self.path)
        path   = parsed.path

        # ── API: guardar / sobreescribir un archivo ────────────────────────
        if path.startswith("/api/files/"):
            filename = path[len("/api/files/"):]
            fpath    = safe_path(filename)
            if fpath is None:
                self.send_error_json(400, self._m("Nombre de archivo no válido", "Invalid file name"))
                return

            length  = int(self.headers.get("Content-Length", 0))
            body    = self.rfile.read(length)

            # Validar que es JSON válido antes de sobreescribir
            try:
                json.loads(body)
            except json.JSONDecodeError as e:
                self.send_error_json(400, self._m(f"JSON inválido: {e}", f"Invalid JSON: {e}"))
                return

            # Backup automático antes de sobreescribir
            if fpath.exists():
                ts     = datetime.now().strftime("%Y%m%d_%H%M%S")
                backup = DATA_DIR / "backups" / f"{fpath.stem}_backup_{ts}.json"
                backup.parent.mkdir(exist_ok=True)
                shutil.copy2(fpath, backup)

            fpath.write_bytes(body)
            print(tr(f"  💾 Guardado: {fpath.name}  ({len(body):,} bytes)", f"  💾 Saved: {fpath.name}  ({len(body):,} bytes)"))
            self.send_json(200, {"ok": True, "file": filename, "bytes": len(body)})
            return

        self.send_error_json(404, self._m("Ruta no encontrada", "Route not found"))

    def do_POST(self):
        parsed = urlparse(self.path)
        path   = parsed.path

        # ── API: crear un archivo nuevo ────────────────────────────────────
        if path == "/api/files":
            length = int(self.headers.get("Content-Length", 0))
            body   = self.rfile.read(length)
            try:
                req = json.loads(body)
            except Exception:
                self.send_error_json(400, self._m("Body JSON inválido", "Invalid JSON body"))
                return

            filename = req.get("name", "").strip()
            if not filename:
                self.send_error_json(400, self._m("Falta el campo 'name'", "Missing 'name' field"))
                return
            if not filename.endswith(".json"):
                filename += ".json"

            fpath = safe_path(filename)
            if fpath is None:
                self.send_error_json(400, self._m("Nombre de archivo no válido", "Invalid file name"))
                return
            if fpath.exists():
                self.send_error_json(409, self._m(f"Ya existe: {filename}", f"Already exists: {filename}"))
                return

            # Archivo vacío con estructura base
            initial = {"videos": []}
            fpath.write_text(json.dumps(initial, indent=2), encoding="utf-8")
            print(tr(f"  ✨ Creado: {fpath.name}", f"  ✨ Created: {fpath.name}"))
            self.send_json(201, {"ok": True, "file": filename})
            return

        self.send_error_json(404, self._m("Ruta no encontrada", "Route not found"))

    def do_DELETE(self):
        parsed = urlparse(self.path)
        path   = parsed.path

        if path.startswith("/api/files/"):
            filename = path[len("/api/files/"):]
            fpath    = safe_path(filename)
            if fpath is None or not fpath.exists():
                self.send_error_json(404, self._m("Archivo no encontrado", "File not found"))
                return
            # Mover a backups en vez de borrar definitivamente
            ts     = datetime.now().strftime("%Y%m%d_%H%M%S")
            backup = DATA_DIR / "backups" / f"{fpath.stem}_deleted_{ts}.json"
            backup.parent.mkdir(exist_ok=True)
            shutil.move(str(fpath), backup)
            print(tr(f"  🗑  Eliminado (backup en backups/): {fpath.name}", f"  🗑  Deleted (backup in backups/): {fpath.name}"))
            self.send_json(200, {"ok": True})
            return

        self.send_error_json(404, self._m("Ruta no encontrada", "Route not found"))


def main():
    parser = argparse.ArgumentParser(description=tr("Servidor local TikCurator", "TikCurator local server"))
    parser.add_argument("--port", "-p", type=int, default=DEFAULT_PORT)
    parser.add_argument("--host", default="0.0.0.0",
                        help=tr("0.0.0.0 = accesible desde la red local", "0.0.0.0 = reachable from the local network"))
    args = parser.parse_args()

    # ThreadingHTTPServer: cada conexión se atiende en su propio hilo, así
    # una petición lenta o un cliente colgado no bloquea al resto (con el
    # HTTPServer de un solo hilo anterior, eso dejaba la web entera inaccesible
    # hasta reiniciar el servicio).
    server = ThreadingHTTPServer((args.host, args.port), Handler)

    print("\n" + "═" * 52)
    print(tr("  TikCurator — Servidor local", "  TikCurator — Local server"))
    print("═" * 52)
    print(tr(f"  Archivos JSON:  {DATA_DIR.resolve()}", f"  JSON files:     {DATA_DIR.resolve()}"))
    print(tr(f"  Web:            {WEB_FILE.resolve()}", f"  Web:            {WEB_FILE.resolve()}"))
    print()
    print(tr(f"  Acceso local:   http://localhost:{args.port}", f"  Local access:   http://localhost:{args.port}"))
    print(tr(f"  Acceso red:     http://<IP-de-este-equipo>:{args.port}", f"  Network access: http://<this-machine-IP>:{args.port}"))
    print()
    print(tr("  Ctrl+C para detener", "  Ctrl+C to stop"))
    print("═" * 52 + "\n")

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print(tr("\n  Servidor detenido.", "\n  Server stopped."))


if __name__ == "__main__":
    main()
