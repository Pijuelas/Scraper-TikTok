"""Utilidades compartidas para los logins con navegador (TikTok y YouTube).

Resuelve dos escenarios:

1. Escritorio con pantalla: se abre el navegador real y se pulsa Enter al
   terminar (comportamiento clásico).
2. Servidor Linux sin interfaz gráfica: se arranca automáticamente Xvfb si
   está disponible (o Chromium en modo headless si no) y se levanta una
   pequeña página web local con la pantalla del navegador y controles para
   hacer clic, escribir y pulsar teclas desde el móvil u ordenador del usuario.
   La página se cierra sola al terminar el login y requiere un token aleatorio.

No necesita dependencias adicionales: usa la biblioteca estándar y Playwright.
"""
from __future__ import annotations

import contextlib
import hmac
import html
import json
import os
import queue
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from playwright.sync_api import sync_playwright

from i18n import tr


def limpiar_bloqueo_perfil(perfil) -> None:
    """Elimina bloqueos Singleton* que deja Chromium si se cerró de golpe."""
    try:
        base = Path(perfil)
    except TypeError:
        return
    for nombre in ("SingletonLock", "SingletonSocket", "SingletonCookie"):
        try:
            (base / nombre).unlink()
        except OSError:
            pass


def ruta_chromium_playwright() -> str | None:
    """Busca el Chromium instalado por Playwright sin arrancar el driver.

    Se evita abrir sync_playwright solo para consultar la ruta porque deja una
    tarea asíncrona pendiente que ensucia la salida al cerrar el proceso.
    """
    import platform

    bases = []
    envp = (os.environ.get("PLAYWRIGHT_BROWSERS_PATH") or "").strip()
    if envp and envp != "0":
        bases.append(Path(envp))
    sistema = platform.system()
    if sistema == "Darwin":
        bases.append(Path.home() / "Library" / "Caches" / "ms-playwright")
    elif sistema == "Windows":
        local = os.environ.get("LOCALAPPDATA")
        bases.append((Path(local) if local else Path.home() / "AppData" / "Local") / "ms-playwright")
    else:
        bases.append(Path.home() / ".cache" / "ms-playwright")
        bases.append(Path("/ms-playwright"))

    patrones = (
        "chromium-*/chrome-linux/chrome",
        "chromium-*/chrome-linux64/chrome",
        "chromium-*/chrome-mac/Chromium.app/Contents/MacOS/Chromium",
        "chromium-*/chrome-mac-arm64/Chromium.app/Contents/MacOS/Chromium",
        "chromium-*/chrome-win/chrome.exe",
        "chromium-*/chrome-win64/chrome.exe",
    )
    for base in bases:
        try:
            if not base.is_dir():
                continue
        except OSError:
            continue
        for patron in patrones:
            try:
                encontrados = sorted(base.glob(patron), reverse=True)
            except OSError:
                continue
            for exe in encontrados:
                if exe.is_file() and os.access(exe, os.X_OK):
                    return str(exe)
    return None


def display_utilizable() -> bool:
    """Comprueba si hay una pantalla gráfica visible y operativa."""
    if not sys.platform.startswith("linux"):
        return True
    if os.environ.get("WAYLAND_DISPLAY"):
        return True
    disp = os.environ.get("DISPLAY", "").strip()
    if not disp:
        return False
    if disp.startswith(":"):
        num = disp[1:].split(".")[0]
        ruta = f"/tmp/.X11-unix/X{num}"
        if not os.path.exists(ruta):
            return False
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(0.5)
        try:
            s.connect(ruta)
            return True
        except OSError:
            return False
        finally:
            s.close()
    return True


def _arrancar_xvfb():
    """Arranca un Xvfb libre si está instalado. Devuelve (proc, display) o (None, None)."""
    xvfb = shutil.which("Xvfb") or ("/usr/bin/Xvfb" if os.path.exists("/usr/bin/Xvfb") else None)
    if not xvfb:
        return None, None
    for num in range(99, 130):
        sock = f"/tmp/.X11-unix/X{num}"
        if os.path.exists(sock):
            continue
        try:
            proc = subprocess.Popen(
                [xvfb, f":{num}", "-screen", "0", "1366x768x24", "-ac", "-nolisten", "tcp"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
        except OSError:
            return None, None
        for _ in range(40):
            time.sleep(0.1)
            if proc.poll() is not None:
                break
            if os.path.exists(sock):
                return proc, f":{num}"
        try:
            proc.terminate()
        except Exception:
            pass
    return None, None


@contextlib.contextmanager
def preparar_entorno_login():
    """Prepara pantalla/navegador según el entorno.

    Devuelve un dict con:
      - headless: True si hay que lanzar Chromium sin ventana (--headless=new).
      - usar_web: True si el login se controla desde la página web remota.
      - virtual: True si se ha arrancado un Xvfb propio.
    """
    info = {"headless": False, "usar_web": False, "virtual": False}
    xvfb_proc = None
    try:
        if sys.platform.startswith("linux"):
            force_web = os.environ.get("LOGIN_FORCE_WEB", "").strip() == "1"
            visible = display_utilizable()
            if visible and not force_web:
                yield info
                return
            info["usar_web"] = True
            if visible and force_web:
                # Pantalla disponible pero se pide explícitamente usar la web
                # (p. ej. Xvfb del host en un contenedor o servidor remoto).
                yield info
                return
            xvfb_proc, display = _arrancar_xvfb()
            if xvfb_proc:
                os.environ["DISPLAY"] = display
                info["virtual"] = True
            else:
                info["headless"] = True
        yield info
    finally:
        if xvfb_proc is not None:
            try:
                xvfb_proc.terminate()
                xvfb_proc.wait(timeout=5)
            except Exception:
                try:
                    xvfb_proc.kill()
                except Exception:
                    pass


def esperar_cdp(puerto: int, proc, timeout: float = 30.0) -> bool:
    """Espera a que el proceso de Chrome abra su puerto CDP."""
    limite = time.time() + timeout
    while time.time() < limite:
        if proc is not None and proc.poll() is not None:
            return False
        try:
            s = socket.create_connection(("127.0.0.1", puerto), timeout=1)
            s.close()
            return True
        except OSError:
            time.sleep(0.5)
    return False


def guardar_cookies_via_cdp(puerto_cdp: int, save_cookies) -> int | None:
    """Conecta por CDP al Chrome abierto, ejecuta save_cookies(context) y devuelve cuántas."""
    try:
        with sync_playwright() as p:
            browser = p.chromium.connect_over_cdp(f"http://127.0.0.1:{puerto_cdp}")
            if not browser.contexts:
                browser.close()
                return None
            n = save_cookies(browser.contexts[0])
            browser.close()
            return n
    except Exception:
        return None


# ──────────────────────────────────────────────────────────────────────────────
#  Página web de control remoto del navegador (servidores sin pantalla)
# ──────────────────────────────────────────────────────────────────────────────

def _ip_local() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


_HTML = """<!doctype html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1">
<title data-es="Iniciar sesión — __SERVICE__" data-en="Sign in — __SERVICE__">Iniciar sesión — __SERVICE__</title>
<style>
  * { box-sizing: border-box; }
  body { margin: 0; background: #0f172a; color: #e2e8f0;
         font-family: system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; }
  .wrap { max-width: 1120px; margin: 0 auto; padding: 12px; }
  h1 { font-size: 1.15rem; margin: 0 0 6px; }
  .hint { font-size: .88rem; color: #94a3b8; margin: 0 0 10px; line-height: 1.35; }
  #pantalla { display: block; width: 100%; height: auto; background: #1e293b;
              border-radius: 8px; border: 1px solid #334155; cursor: pointer;
              min-height: 180px; touch-action: manipulation; }
  .fila { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px; }
  button, input { font-size: 1rem; padding: 9px 12px; border-radius: 8px;
                  border: 1px solid #475569; background: #1e293b; color: #f1f5f9; }
  button { cursor: pointer; touch-action: manipulation; }
  button:active { background: #334155; }
  button.primary { background: #2563eb; border-color: #2563eb; font-weight: 600; }
  button.done { background: #16a34a; border-color: #16a34a; font-weight: 600; }
  input { flex: 1 1 200px; min-width: 0; }
  #estado { font-size: .78rem; color: #94a3b8; margin-top: 8px;
            white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  #final { display: none; margin-top: 10px; padding: 10px; border-radius: 8px;
           background: #064e3b; color: #d1fae5; }
</style>
</head>
<body>
<div class="wrap">
  <h1 data-es="Iniciar sesión en __SERVICE__" data-en="Sign in to __SERVICE__">Iniciar sesión en __SERVICE__</h1>
  <p class="hint" data-es="Esta es la pantalla del navegador del servidor. Toca la imagen para hacer clic. Para escribir: haz clic en el campo de la imagen, escribe en la caja de texto y pulsa «Escribir». Cuando termines de iniciar sesión pulsa «✓ He terminado»."
     data-en="This is the server browser screen. Tap the image to click. To type: click the field in the image, type in the text box and press «Type». When you finish signing in, press «✓ Done».">
    Esta es la pantalla del navegador del servidor. Toca la imagen para hacer clic.
    Para escribir: haz clic en el campo de la imagen, escribe en la caja de texto y
    pulsa «Escribir». Cuando termines de iniciar sesión pulsa «✓ He terminado».
  </p>
  <img id="pantalla" data-es="Pantalla del navegador del servidor" data-en="Server browser screen" alt="Pantalla del navegador del servidor">
  <div class="fila">
    <button type="button" onclick="enviarTecla('Enter')">Enter</button>
    <button type="button" onclick="enviarTecla('Tab')">Tab</button>
    <button type="button" onclick="enviarTecla('Backspace')" data-es="⌫ Borrar" data-en="⌫ Delete">⌫ Borrar</button>
    <button type="button" onclick="enviarTecla('Escape')">Esc</button>
    <button type="button" onclick="recargar()" data-es="↻ Recargar" data-en="↻ Reload">↻ Recargar</button>
    <button type="button" onclick="atras()" data-es="← Atrás" data-en="← Back">← Atrás</button>
    <button type="button" onclick="scroll(-600)" data-es="↑ Subir" data-en="↑ Up">↑ Subir</button>
    <button type="button" onclick="scroll(600)" data-es="↓ Bajar" data-en="↓ Down">↓ Bajar</button>
  </div>
  <form class="fila" id="formTexto" autocomplete="off">
    <input id="texto" type="text" placeholder="Texto para escribir en la página…" data-es="Texto para escribir en la página…" data-en="Text to type on the page…"
           autocapitalize="off" autocorrect="off" spellcheck="false">
    <button type="submit" class="primary" data-es="Escribir" data-en="Type">Escribir</button>
  </form>
  <div class="fila">
    <button type="button" class="done" onclick="terminar()" data-es="✓ He terminado" data-en="✓ Done">✓ He terminado / Done</button>
  </div>
  <div id="final" data-es="✓ Login completado. Ya puedes cerrar esta ventana y volver a la terminal." data-en="✓ Login complete. You can close this window and return to the terminal.">✓ Login completado. Ya puedes cerrar esta ventana y volver a la terminal.</div>
  <div id="estado" data-es="Conectando…" data-en="Connecting…">Conectando…</div>
</div>
<script>
const LANG = ((navigator.language || 'en').toLowerCase().startsWith('es')) ? 'es' : 'en';
document.documentElement.lang = LANG;
document.querySelectorAll('[data-es]').forEach(el => {
  const val = el.dataset[LANG] || el.dataset.es;
  if (el.tagName === 'INPUT' || el.tagName === 'TEXTAREA') el.placeholder = val;
  else el.textContent = val;
});
function L(es, en){ return LANG === 'es' ? es : en; }
const TOKEN = __TOKEN__;
const img = document.getElementById('pantalla');
const estado = document.getElementById('estado');
const finalBox = document.getElementById('final');
let terminado = false;

async function enviar(cmd) {
  try {
    await fetch('/cmd?token=' + encodeURIComponent(TOKEN), {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(cmd)
    });
  } catch (e) {}
}
function enviarTecla(key) { enviar({type: 'key', key: key}); }
function recargar() { enviar({type: 'reload'}); }
function atras() { enviar({type: 'back'}); }
function scroll(dy) { enviar({type: 'scroll', dy: dy}); }
function terminar() { terminado = true; enviar({type: 'done'}); }
document.getElementById('formTexto').addEventListener('submit', function(ev) {
  ev.preventDefault();
  const input = document.getElementById('texto');
  if (input.value !== '') {
    enviar({type: 'text', text: input.value});
    input.value = '';
  }
});
img.addEventListener('click', function(ev) {
  const r = img.getBoundingClientRect();
  if (!r.width || !r.height) return;
  const nx = Math.max(0, Math.min(1, (ev.clientX - r.left) / r.width));
  const ny = Math.max(0, Math.min(1, (ev.clientY - r.top) / r.height));
  enviar({type: 'click', nx: nx, ny: ny});
});

async function bucle() {
  try {
    const st = await (await fetch('/state?token=' + encodeURIComponent(TOKEN))).json();
    estado.textContent = st.url ? (L('Página actual: ', 'Current page: ') + st.url) : L('Cargando…', 'Loading…');
    if (st.done && !terminado) {
      terminado = true;
      finalBox.style.display = 'block';
    }
    if (!terminado) {
      const res = await fetch('/frame?token=' + encodeURIComponent(TOKEN) + '&t=' + Date.now());
      if (res.ok) {
        const blob = await res.blob();
        const url = URL.createObjectURL(blob);
        img.onload = () => URL.revokeObjectURL(url);
        img.src = url;
      }
    }
  } catch (e) {}
  if (!terminado) setTimeout(bucle, 550);
}
bucle();
</script>
</body>
</html>
"""


def _pagina_actual(context):
    for page in reversed(context.pages):
        try:
            if not page.is_closed():
                return page
        except Exception:
            pass
    return context.new_page()


def _viewport(page) -> tuple[int, int]:
    try:
        vp = page.viewport_size
        if vp and vp.get("width") and vp.get("height"):
            return int(vp["width"]), int(vp["height"])
    except Exception:
        pass
    try:
        datos = page.evaluate("() => ({width: window.innerWidth, height: window.innerHeight})")
        if datos and datos.get("width") and datos.get("height"):
            return int(datos["width"]), int(datos["height"])
    except Exception:
        pass
    return 1366, 768


def ejecutar_login_web(puerto_cdp: int, servicio: str, save_cookies) -> int | None:
    """Abre la interfaz web de login remoto y guarda las cookies al terminar.

    Devuelve el número de cookies guardadas o None si no se pudo conectar.
    """
    token = secrets.token_urlsafe(18)
    done = threading.Event()
    comandos: "queue.Queue[dict]" = queue.Queue()
    candado = threading.Lock()
    estado_frame = {"frame": b"", "width": 1366, "height": 768, "url": ""}

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):
            pass

        def _token_ok(self) -> bool:
            q = parse_qs(urlparse(self.path).query)
            tok = (q.get("token") or [""])[0]
            return hmac.compare_digest(tok, token)

        def _responder(self, codigo: int, ctype: str, cuerpo: bytes):
            self.send_response(codigo)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(cuerpo)))
            self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            try:
                self.wfile.write(cuerpo)
            except BrokenPipeError:
                pass

        def do_GET(self):
            if not self._token_ok():
                self._responder(403, "text/plain; charset=utf-8", b"403")
                return
            ruta = urlparse(self.path).path
            if ruta == "/":
                pagina = (_HTML
                          .replace("__TOKEN__", json.dumps(token))
                          .replace("__SERVICE__", html.escape(servicio)))
                self._responder(200, "text/html; charset=utf-8", pagina.encode("utf-8"))
            elif ruta == "/frame":
                with candado:
                    frame = estado_frame["frame"]
                if not frame:
                    self._responder(503, "text/plain; charset=utf-8", b"Esperando imagen...")
                else:
                    self._responder(200, "image/jpeg", frame)
            elif ruta == "/state":
                with candado:
                    datos = {
                        "width": estado_frame["width"],
                        "height": estado_frame["height"],
                        "url": estado_frame["url"],
                        "done": done.is_set(),
                    }
                self._responder(200, "application/json", json.dumps(datos).encode())
            else:
                self._responder(404, "text/plain; charset=utf-8", b"404")

        def do_POST(self):
            ruta = urlparse(self.path).path
            if ruta != "/cmd" or not self._token_ok():
                self._responder(403, "text/plain; charset=utf-8", b"403")
                return
            try:
                largo = int(self.headers.get("Content-Length", "0") or "0")
            except ValueError:
                largo = 0
            if largo > 1_000_000:
                self._responder(413, "text/plain; charset=utf-8", b"413")
                return
            try:
                cmd = json.loads(self.rfile.read(largo).decode("utf-8"))
            except Exception:
                self._responder(400, "text/plain; charset=utf-8", b"400")
                return
            if not isinstance(cmd, dict):
                self._responder(400, "text/plain; charset=utf-8", b"400")
                return
            if cmd.get("type") == "done":
                done.set()
            else:
                comandos.put(cmd)
            self._responder(200, "application/json", b'{"ok":true}')

    host = os.environ.get("LOGIN_WEB_HOST", "0.0.0.0")
    puerto_pref = 8765
    try:
        puerto_pref = int(os.environ.get("LOGIN_WEB_PORT", "8765"))
    except ValueError:
        pass
    servidor = None
    puerto = puerto_pref
    for p in [puerto_pref] + list(range(puerto_pref + 1, puerto_pref + 20)):
        try:
            servidor = ThreadingHTTPServer((host, p), Handler)
            servidor.daemon_threads = True
            puerto = p
            break
        except OSError:
            continue
    if servidor is None:
        print(tr(f"  ✗ No se pudo abrir ningún puerto web para el login (probado desde {puerto_pref}).",
                 f"  ✗ Could not open any web port for login (tried from {puerto_pref})."))
        return None

    hilo = threading.Thread(target=servidor.serve_forever, daemon=True)
    hilo.start()

    host_publico = os.environ.get("LOGIN_PUBLIC_HOST", "").strip() or _ip_local()
    try:
        puerto_publico = int(os.environ.get("LOGIN_PUBLIC_PORT", str(puerto)))
    except ValueError:
        puerto_publico = puerto
    url_publica = f"http://{host_publico}:{puerto_publico}/?token={token}"
    url_local = f"http://127.0.0.1:{puerto_publico}/?token={token}"

    print("\n" + "═" * 66)
    print(tr(f"  LOGIN REMOTO — {servicio} (servidor sin pantalla visible)",
             f"  REMOTE LOGIN — {servicio} (headless server)"))
    print("═" * 66)
    print(tr("  Abre esta dirección en el navegador de tu móvil u ordenador",
             "  Open this address in your phone or computer browser"))
    print(tr("  (debe estar en la misma red Wi-Fi/LAN):\n",
             "  (it must be on the same Wi-Fi/LAN):\n"))
    print(f"    {url_publica}\n")
    print(tr(f"  En este mismo equipo: {url_local}", f"  On this machine: {url_local}"))
    print(tr("  Si estás conectado por SSH y no puedes acceder desde otro equipo,",
             "  If you are connected via SSH and cannot reach it from another device,"))
    print(tr("  crea un túnel desde tu ordenador y abre la dirección local:\n",
             "  create a tunnel from your computer and open the local address:\n"))
    print(f"    ssh -L {puerto_publico}:127.0.0.1:{puerto_publico} usuario@servidor\n")
    print(tr("  Dentro de la página: toca la pantalla para hacer clic, escribe el",
             "  On the page: tap the screen to click, type the"))
    print(tr("  texto con la caja inferior y pulsa «✓ He terminado» al acabar.",
             "  text in the bottom box and press «✓ Done» when finished."))
    print("═" * 66 + "\n", flush=True)

    n_cookies = None
    try:
        with sync_playwright() as p:
            browser = p.chromium.connect_over_cdp(f"http://127.0.0.1:{puerto_cdp}")
            if not browser.contexts:
                print(tr("  ✗ No se pudo obtener el contexto del navegador.", "  ✗ Could not get the browser context."))
                browser.close()
                return None
            context = browser.contexts[0]
            try:
                timeout_web = int(os.environ.get("LOGIN_WEB_TIMEOUT", "1800"))
            except ValueError:
                timeout_web = 1800
            inicio = time.time()
            ultimo_frame = 0.0
            while not done.is_set() and (time.time() - inicio) < timeout_web:
                page = _pagina_actual(context)
                vw, vh = _viewport(page)
                with candado:
                    estado_frame["width"], estado_frame["height"] = vw, vh
                cargo = False
                while True:
                    try:
                        cmd = comandos.get_nowait()
                    except queue.Empty:
                        break
                    cargo = True
                    try:
                        tipo = cmd.get("type")
                        if tipo == "click":
                            nx = max(0.0, min(1.0, float(cmd.get("nx", 0.5))))
                            ny = max(0.0, min(1.0, float(cmd.get("ny", 0.5))))
                            page.mouse.click(nx * vw, ny * vh)
                        elif tipo == "text":
                            texto = str(cmd.get("text", ""))
                            if texto:
                                page.keyboard.type(texto, delay=8)
                        elif tipo == "key":
                            tecla = str(cmd.get("key", ""))
                            if tecla:
                                page.keyboard.press(tecla)
                        elif tipo == "scroll":
                            dy = float(cmd.get("dy", 0))
                            page.mouse.move(vw / 2, vh / 2)
                            page.mouse.wheel(0, dy)
                        elif tipo == "back":
                            page.go_back(wait_until="domcontentloaded", timeout=15_000)
                        elif tipo == "reload":
                            page.reload(wait_until="domcontentloaded", timeout=15_000)
                    except Exception:
                        pass

                ahora = time.time()
                if cargo:
                    ultimo_frame = 0.0
                if ahora - ultimo_frame >= 0.55:
                    try:
                        jpg = page.screenshot(type="jpeg", quality=65, timeout=8_000)
                        vw2, vh2 = _viewport(page)
                        with candado:
                            estado_frame["frame"] = jpg
                            estado_frame["width"], estado_frame["height"] = vw2, vh2
                            estado_frame["url"] = page.url
                    except Exception:
                        pass
                    ultimo_frame = time.time()
                time.sleep(0.04)

            if not done.is_set():
                print(tr(f"\n  ⚠ Tiempo de espera agotado ({max(1, timeout_web // 60)} minutos).",
                   f"\n  ⚠ Timed out ({max(1, timeout_web // 60)} minutes)."))
            n_cookies = save_cookies(context)
            try:
                browser.close()
            except Exception:
                pass
    except Exception as e:
        print(tr(f"\n  ✗ Error en el login remoto: {e}", f"\n  ✗ Remote login error: {e}"))
        n_cookies = None
    finally:
        try:
            servidor.shutdown()
            servidor.server_close()
        except Exception:
            pass
    return n_cookies
