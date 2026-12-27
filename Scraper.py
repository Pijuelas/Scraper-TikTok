"""
TikTok Scraper — búsqueda por palabra clave o por cuenta de TikTok
Sesión: cookies exportadas de tu Chrome real (sin detección de bot)

────────────────────────────────────────────────────────────
PRIMERA VEZ — elige UNO de estos dos métodos para el login:

  Método A (recomendado — Chrome Debug):
    python Scraper.py --login
    → Abre TU Chrome real con un puerto de depuración.
      Inicia sesión en TikTok normalmente, luego pulsa ENTER.

  Método B (alternativo — exportar cookies manualmente):
    1. Instala la extensión "Cookie-Editor" en Chrome/Firefox
    2. Ve a tiktok.com (logueado) y exporta las cookies como JSON
    3. Guarda el archivo como  tiktok_cookies.json  junto al script

BÚSQUEDA NORMAL (tras hacer login):
    python Scraper.py "baile viral"
    python Scraper.py "gaming" --limit 50
    python Scraper.py "recetas" --output cocina.json
    python Scraper.py --cuenta @usuario
    python Scraper.py --cuenta https://www.tiktok.com/@usuario --output Data/@usuario.json
    python Scraper.py --check-login
────────────────────────────────────────────────────────────
"""

import argparse
import json
import logging
import os
import platform
import random
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path
from urllib.parse import quote

from i18n import idioma_actual, tr

_DOC_EN = """
TikTok Scraper — keyword search or TikTok account scraping
Session: cookies exported from your real Chrome (no bot detection)

────────────────────────────────────────────────────────────
FIRST TIME — choose ONE of these two login methods:

  Method A (recommended — Chrome Debug):
    python Scraper.py --login
    → Opens YOUR real Chrome with a debugging port.
      Sign in to TikTok normally, then press ENTER.

  Method B (alternative — export cookies manually):
    1. Install the "Cookie-Editor" extension in Chrome/Firefox
    2. Go to tiktok.com (logged in) and export the cookies as JSON
    3. Save the file as  tiktok_cookies.json  next to the script

NORMAL SEARCH (after logging in):
    python Scraper.py "viral dance"
    python Scraper.py "gaming" --limit 50
    python Scraper.py "recipes" --output recipes.json
    python Scraper.py --account @user
    python Scraper.py --account https://www.tiktok.com/@user --output Data/@user.json
    python Scraper.py --check-login
────────────────────────────────────────────────────────────
"""


def _ayuda() -> str:
    return __doc__ if idioma_actual() == "es" else _DOC_EN

# ── Dependencias ───────────────────────────────────────────────────────────────
try:
    from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout
except ImportError:
    print(tr("ERROR: Playwright no está instalado.", "ERROR: Playwright is not installed."))
    print("  pip install playwright")
    print("  playwright install chromium")
    sys.exit(1)

try:
    from playwright_stealth import stealth_sync
    STEALTH_AVAILABLE = True
except ImportError:
    STEALTH_AVAILABLE = False

# Notificaciones de error por Telegram — compartido con Downloader.py y
# subir_youtube.py (mismas plantillas en Data/Parametros/errores.json).
try:
    from telegram_notifier import (
        limpiar_errores,
        notificar_error_general,
        notificar_error_critico,
        enviar_todos_los_errores,
    )
except ImportError:
    print(tr("⚠️ telegram_notifier.py no encontrado. No se enviarán notificaciones de error.",
             "⚠️ telegram_notifier.py not found. Error notifications will not be sent."))
    def limpiar_errores(): pass
    def notificar_error_general(*a, **k): pass
    def notificar_error_critico(*a, **k): pass
    def enviar_todos_los_errores(): return True

FUENTE = "Scraper"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-7s  %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("tiktok-scraper")


# ══════════════════════════════════════════════════════════════════════════════
#  CONFIGURACIÓN
# ══════════════════════════════════════════════════════════════════════════════

COOKIES_FILE = Path(__file__).parent / "Credenciales" / "tiktok_cookies.json"

# Puerto para Chrome DevTools Protocol (modo debug)
CDP_PORT = 9222

SESSION_COOKIE_NAMES = {
    "sessionid", "sessionid_ss", "sid_guard", "sid_tt",
    "uid_tt", "uid_tt_ss",
}

USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36",
]

VIEWPORT = {"width": 1366, "height": 768}


# ══════════════════════════════════════════════════════════════════════════════
#  DETECTAR CHROME REAL INSTALADO
# ══════════════════════════════════════════════════════════════════════════════

def find_chrome() -> str | None:
    """
    Busca el ejecutable de Google Chrome (o Chromium) instalado en el sistema.
    Devuelve la ruta o None si no lo encuentra.
    """
    system = platform.system()

    if system == "Windows":
        candidates = [
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
            Path.home() / r"AppData\Local\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files\Chromium\Application\chrome.exe",
        ]
    elif system == "Darwin":  # macOS
        candidates = [
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            "/Applications/Chromium.app/Contents/MacOS/Chromium",
        ]
    else:  # Linux
        candidates = [
            "/usr/bin/google-chrome",
            "/usr/bin/google-chrome-stable",
            "/usr/bin/chromium-browser",
            "/usr/bin/chromium",
            "/snap/bin/chromium",
        ]

    for c in candidates:
        path = Path(c)
        if path.exists():
            log.info(tr(f"Chrome encontrado: {path}", f"Chrome found: {path}"))
            return str(path)

    # Intentar con which/where
    for name in ("google-chrome", "google-chrome-stable", "chromium-browser", "chromium"):
        found = shutil.which(name)
        if found:
            log.info(tr(f"Chrome encontrado en PATH: {found}", f"Chrome found in PATH: {found}"))
            return found

    # Último recurso: el Chromium que instala Playwright
    ruta = ruta_chromium_playwright()
    if ruta:
        log.info(tr(f"Chrome encontrado (Playwright): {ruta}", f"Chrome found (Playwright): {ruta}"))
        return ruta

    return None


# ══════════════════════════════════════════════════════════════════════════════
#  GESTIÓN DE COOKIES
# ══════════════════════════════════════════════════════════════════════════════

def save_cookies(context) -> int:
    cookies = context.cookies()
    tiktok_cookies = [c for c in cookies if "tiktok.com" in c.get("domain", "")]
    tiktok_cookies.sort(key=lambda c: (c.get("domain", ""), c.get("path", ""),
                                       c.get("name", "")))
    COOKIES_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(COOKIES_FILE, "w", encoding="utf-8") as f:
        json.dump(tiktok_cookies, f, indent=2, ensure_ascii=False)
    try:
        os.chmod(COOKIES_FILE, 0o600)
    except OSError:
        pass
    log.info(tr(f"✓ {len(tiktok_cookies)} cookies guardadas → {COOKIES_FILE.name}",
               f"✓ {len(tiktok_cookies)} cookies saved → {COOKIES_FILE.name}"))
    return len(tiktok_cookies)


def load_cookies(context) -> bool:
    if not COOKIES_FILE.exists():
        return False
    try:
        with open(COOKIES_FILE, encoding="utf-8") as f:
            cookies = json.load(f)
        if not cookies:
            return False
        context.add_cookies(cookies)
        names = {c.get("name", "") for c in cookies}
        has_session = bool(names & SESSION_COOKIE_NAMES)
        log.info(tr(f"Cookies cargadas: {len(cookies)}  |  sesión: {'✓' if has_session else '✗'}",
                   f"Cookies loaded: {len(cookies)}  |  session: {'✓' if has_session else '✗'}"))
        return has_session
    except Exception as e:
        log.warning(tr(f"No se pudieron cargar cookies: {e}", f"Could not load cookies: {e}"))
        return False


def cookies_info() -> dict:
    if not COOKIES_FILE.exists():
        return {"exists": False}
    try:
        with open(COOKIES_FILE, encoding="utf-8") as f:
            cookies = json.load(f)
        names = {c.get("name", "") for c in cookies}
        session_cookies = names & SESSION_COOKIE_NAMES
        min_expires = None
        for c in cookies:
            if c.get("name") in SESSION_COOKIE_NAMES:
                exp = c.get("expires", -1)
                if exp > 0 and (min_expires is None or exp < min_expires):
                    min_expires = exp
        return {
            "exists": True,
            "total": len(cookies),
            "session_cookies": sorted(session_cookies),
            "expires": (datetime.fromtimestamp(min_expires).strftime("%Y-%m-%d %H:%M")
                        if min_expires else tr("desconocida", "unknown")),
            "has_session": bool(session_cookies),
        }
    except Exception as e:
        return {"exists": True, "error": str(e)}


# ══════════════════════════════════════════════════════════════════════════════
#  MODO LOGIN — usa Chrome real vía CDP (sin detección)
# ══════════════════════════════════════════════════════════════════════════════

from login_helper import (
    preparar_entorno_login,
    esperar_cdp,
    guardar_cookies_via_cdp,
    ejecutar_login_web,
    limpiar_bloqueo_perfil,
    ruta_chromium_playwright,
)
from config_runtime import (
    locale_sistema,
    normalizar_cuenta,
    normalizar_modo,
    zona_horaria_sistema,
)

def do_login():
    """
    Login con Chrome/Chromium real vía CDP (sin huellas de automatización).

    - Con pantalla visible: se abre el navegador y se pulsa ENTER al terminar.
    - Sin pantalla (servidor Linux): se arranca Xvfb si existe o Chromium en
      modo headless, y se ofrece una página web local para controlar el
      navegador desde el móvil u otro ordenador de la misma red.
    """
    chrome_path = find_chrome()

    if not chrome_path:
        print(tr("\n  ✗ No se encontró Chrome/Chromium instalado.",
                 "\n  ✗ Chrome/Chromium is not installed."))
        print(tr("  Instala Google Chrome o Chromium, o ejecuta:",
                 "  Install Google Chrome or Chromium, or run:"))
        print("    python -m playwright install chromium")
        print(tr("  Después vuelve a ejecutar: python Scraper.py --login\n",
                 "  Then run again: python Scraper.py --login\n"))
        return

    # Directorio temporal de perfil para no mezclar con tu perfil real
    tmp_profile = Path(__file__).parent / "chrome_profile_tiktok"
    tmp_profile.mkdir(exist_ok=True)
    limpiar_bloqueo_perfil(tmp_profile)

    with preparar_entorno_login() as entorno:
        print("\n" + "═" * 62)
        print(tr("  MODO LOGIN — Chrome Real", "  LOGIN MODE — Real Chrome"))
        print("═" * 62)
        print(tr(f"  Chrome:   {chrome_path}", f"  Chrome:   {chrome_path}"))
        print(tr(f"  Perfil:   {tmp_profile}", f"  Profile:  {tmp_profile}"))
        print()
        if entorno["usar_web"]:
            print(tr("  Este equipo no tiene una pantalla visible para el navegador.",
                     "  This machine has no visible display for the browser."))
            print(tr("  Se habilitará una página web local con la pantalla del",
                     "  A local web page showing the browser screen will be enabled"))
            print(tr("  navegador para que inicies sesión desde tu móvil u otro",
                     "  so you can sign in from your phone or another computer"))
            print(tr("  ordenador de la misma red (o mediante un túnel SSH).",
                     "  on the same network (or through an SSH tunnel)."))
            print(tr("  La dirección aparecerá en unos segundos.",
                     "  The address will appear in a few seconds."))
        else:
            print(tr("  1. Se abrirá tu Chrome real.", "  1. Your real Chrome will open."))
            print(tr("  2. Inicia sesión en TikTok con normalidad.",
                     "  2. Sign in to TikTok normally."))
            print(tr("     (email, Google, QR — lo que prefieras)",
                     "     (email, Google, QR — whatever you prefer)"))
            print(tr("  3. Cuando estés en la página principal (con tu",
                     "  3. When you are on the home page (with your"))
            print(tr("     avatar visible), vuelve aquí y pulsa ENTER.",
                     "     avatar visible), come back here and press ENTER."))
        print("═" * 62 + "\n", flush=True)

        chrome_args = [
            chrome_path,
            f"--remote-debugging-port={CDP_PORT}",
            f"--user-data-dir={tmp_profile}",
            "--no-first-run",
            "--no-default-browser-check",
        ]
        if entorno["headless"]:
            chrome_args.extend(["--headless=new", "--disable-gpu", "--window-size=1366,768"])
        chrome_args.append("https://www.tiktok.com/login")
        if Path("/.dockerenv").exists() or os.environ.get("CHROME_NO_SANDBOX") == "1":
            chrome_args.extend(["--no-sandbox", "--disable-dev-shm-usage"])

        log.info(tr("Lanzando Chrome real...", "Launching real Chrome..."))
        proc = subprocess.Popen(
            chrome_args,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

        try:
            if not esperar_cdp(CDP_PORT, proc, timeout=30):
                log.error(tr("Chrome no levantó el puerto CDP.",
                             "Chrome did not open the CDP port."))
                print(tr("  Comprueba que Chrome/Chromium puede ejecutarse en este equipo.",
                         "  Check that Chrome/Chromium can run on this machine."))
                return
            log.info(tr(f"Chrome CDP listo en puerto {CDP_PORT}",
                        f"Chrome CDP ready on port {CDP_PORT}"))

            if entorno["usar_web"]:
                n = ejecutar_login_web(CDP_PORT, "TikTok", save_cookies)
            else:
                try:
                    input(tr("  Pulsa ENTER cuando hayas iniciado sesión en TikTok... ",
                             "  Press ENTER once you have signed in to TikTok... "))
                except EOFError:
                    print(tr("\n  Entrada cerrada; no se puede esperar el login en modo con pantalla.",
                             "\n  Input closed; cannot wait for login in headed mode."))
                    return
                log.info(tr("Conectando a Chrome para extraer cookies...",
                            "Connecting to Chrome to extract cookies..."))
                n = guardar_cookies_via_cdp(CDP_PORT, save_cookies)

            if n is None:
                log.error(tr("No se pudieron extraer las cookies de TikTok.",
                             "Could not extract TikTok cookies."))
                print(tr("  Si el error persiste, usa el Método B (Cookie-Editor).",
                         "  If the error persists, use Method B (Cookie-Editor)."))
                return
        finally:
            try:
                proc.terminate()
                proc.wait(timeout=5)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass

    info = cookies_info()
    print()
    if info.get("has_session"):
        print(tr("  ✓ Sesión guardada correctamente.", "  ✓ Session saved successfully."))
        print(tr(f"    Cookies:  {n}", f"    Cookies:  {n}"))
        print(tr(f"    Expira:   {info.get('expires', '?')}", f"    Expires:  {info.get('expires', '?')}"))
        print(tr(f"    Archivo:  {COOKIES_FILE.resolve()}", f"    File:     {COOKIES_FILE.resolve()}"))
    else:
        print(tr(f"  ⚠ Se guardaron {n} cookies pero no se detectó sesión.",
                 f"  ⚠ {n} cookies were saved but no session was detected."))
        print(tr("    ¿Completaste el login en TikTok?",
                 "    Did you complete the TikTok login?"))

    print()
    print(tr("  Ahora puedes usar el scraper:", "  You can now use the scraper:"))
    print(tr('  python Scraper.py "tu búsqueda"',
             '  python Scraper.py "your search"'))
    print(tr('  python Scraper.py --cuenta @usuario\n',
             '  python Scraper.py --account @user\n'))


# ══════════════════════════════════════════════════════════════════════════════
#  CHECK LOGIN
# ══════════════════════════════════════════════════════════════════════════════

def do_check_login():
    info = cookies_info()
    print("\n" + "═" * 50)
    print(tr("  ESTADO DE LA SESIÓN", "  SESSION STATUS"))
    print("═" * 50)
    if not info.get("exists"):
        print(tr("  ✗ No hay cookies guardadas.", "  ✗ No saved cookies."))
        print(tr("  → Ejecuta: python Scraper.py --login",
                 "  → Run: python Scraper.py --login"))
    elif "error" in info:
        print(tr(f"  ✗ Error: {info['error']}", f"  ✗ Error: {info['error']}"))
    else:
        print(tr(f"  Archivo:   {COOKIES_FILE.resolve()}", f"  File:      {COOKIES_FILE.resolve()}"))
        print(tr(f"  Cookies:   {info['total']}", f"  Cookies:   {info['total']}"))
        s = info["has_session"]
        print(tr(f"  Sesión:    {'✓ Activa' if s else '✗ No detectada'}",
                 f"  Session:   {'✓ Active' if s else '✗ Not detected'}"))
        if info.get("session_cookies"):
            print(tr(f"  Claves:    {', '.join(info['session_cookies'])}",
                     f"  Keys:      {', '.join(info['session_cookies'])}"))
        print(tr(f"  Expira:    {info.get('expires', '?')}", f"  Expires:   {info.get('expires', '?')}"))
        if not s:
            print(tr("\n  → Vuelve a hacer login: python Scraper.py --login",
                     "\n  → Sign in again: python Scraper.py --login"))
    print("═" * 50 + "\n")


# ══════════════════════════════════════════════════════════════════════════════
#  EXTRACCIÓN DE DATOS
# ══════════════════════════════════════════════════════════════════════════════

def extract_from_next_data(page) -> list[dict]:
    try:
        raw = page.evaluate("""
            () => { const el = document.getElementById('__NEXT_DATA__');
                    return el ? el.textContent : null; }
        """)
        if not raw:
            return []
        data = json.loads(raw)
        return (data.get("props", {}).get("pageProps", {}).get("items", [])
                or data.get("props", {}).get("pageProps", {}).get("searchVideoList", []))
    except Exception as e:
        log.debug(f"__NEXT_DATA__: {e}")
        return []


def extract_profile_ssr(page) -> list[dict]:
    """Lee los vídeos iniciales del perfil desde el JSON SSR de TikTok."""
    try:
        raw = page.evaluate("""
            () => { const el = document.getElementById('__UNIVERSAL_DATA_FOR_REHYDRATION__');
                    return el ? el.textContent : null; }
        """)
        if not raw:
            return []
        data = json.loads(raw)
        scope = data.get("__DEFAULT_SCOPE__") if isinstance(data, dict) else None
        if not isinstance(scope, dict):
            return []
        detalle = scope.get("webapp.user-detail") or {}
        if not isinstance(detalle, dict):
            return []
        items = detalle.get("itemList") or detalle.get("item_list") or []
        return items if isinstance(items, list) else []
    except Exception as e:
        log.debug(f"SSR perfil: {e}")
        return []


def url_busqueda(keyword: str) -> str:
    return f"https://www.tiktok.com/search?q={quote(keyword, safe='')}&type=video"


def url_perfil(cuenta: str) -> str:
    canon = normalizar_cuenta(cuenta)
    if not canon:
        raise ValueError(f"Cuenta no válida: {cuenta!r}")
    return f"https://www.tiktok.com/{canon}"


def setup_network_intercept(page, modo: str = "keyword",
                            cuenta: str | None = None) -> list:
    """
    Intercepta las respuestas de la API interna de TikTok.

    - Modo keyword: búsqueda (/api/search/...), que mezcla vídeos con
      sugerencias de usuario, "related searches", anuncios, etc.
    - Modo cuenta: publicaciones del perfil (/api/post/item_list/).

    Cada ítem capturado se normaliza después con normalize_api_item.
    """
    captured = []
    stats = {"responses": 0, "raw_items": 0, "non_video_skipped": 0}
    es_cuenta = modo == "cuenta"
    cuenta_limpia = (cuenta or "").lstrip("@").lower()

    def _is_video_item(it: dict) -> bool:
        """Determina si un ítem crudo de la API es realmente un vídeo."""
        if not isinstance(it, dict):
            return False
        v = it.get("item", it)
        if not isinstance(v, dict):
            return False
        # Un vídeo real siempre trae id/aweme_id + el bloque 'video'
        has_id    = bool(v.get("id") or v.get("aweme_id"))
        has_video = bool(v.get("video"))
        # Descarta tipos conocidos de "no vídeo" que a veces vienen mezclados
        type_field = it.get("type", v.get("type"))
        if type_field not in (None, 1, "1", "video"):
            # type 1 = vídeo normal en la mayoría de respuestas de search;
            # otros valores suelen ser usuarios sugeridos / related search
            if not (has_id and has_video):
                return False
        return has_id and has_video

    def _es_de_la_cuenta(it: dict) -> bool:
        """En modo cuenta descarta vídeos de otros autores si los hubiera."""
        if not es_cuenta:
            return True
        v = it.get("item", it) if isinstance(it, dict) else None
        author = v.get("author") if isinstance(v, dict) else None
        if not isinstance(author, dict):
            return True
        uid = (author.get("uniqueId") or author.get("unique_id") or "").lstrip("@").lower()
        return not uid or not cuenta_limpia or uid == cuenta_limpia

    def on_response(response):
        try:
            url = response.url
            if es_cuenta:
                is_endpoint = "/api/post/item_list" in url
            else:
                # TikTok usa varias rutas para resultados de búsqueda y su
                # paginación (general/full, item_list, etc.)
                is_endpoint = any(p in url for p in (
                    "api/search/general/full",
                    "api/search/item",
                    "api/search/general",
                    "api/recommend",
                    "/search/general",
                ))
            if not is_endpoint or response.status != 200:
                return

            body = response.json()
            if not isinstance(body, dict):
                return

            if es_cuenta:
                raw_items = (
                    body.get("itemList")
                    or body.get("item_list")
                    or body.get("aweme_list")
                    or body.get("data")
                    or []
                )
            else:
                raw_items = (
                    body.get("data")
                    or body.get("item_list")
                    or body.get("aweme_list")
                    or []
                )
            if not isinstance(raw_items, list) or not raw_items:
                return

            if es_cuenta:
                raw_items = [it for it in raw_items if _es_de_la_cuenta(it)]
                if not raw_items:
                    return

            stats["responses"] += 1
            stats["raw_items"] += len(raw_items)

            video_items = [it for it in raw_items if _is_video_item(it)]
            skipped = len(raw_items) - len(video_items)
            stats["non_video_skipped"] += skipped

            if video_items:
                captured.extend(video_items)
                nombre = url.split("?")[0].rstrip("/").split("/")[-1]
                if idioma_actual() == "es":
                    msg = f"  ↳ Red [{nombre}]: +{len(video_items)} vídeos"
                    if skipped:
                        msg += f"  ({skipped} no-vídeo descartados)"
                else:
                    msg = f"  ↳ Net [{nombre}]: +{len(video_items)} videos"
                    if skipped:
                        msg += f"  ({skipped} non-video skipped)"
                msg += f"  | buffer: {len(captured)}"
                log.info(msg)
        except Exception as e:
            log.debug(tr(f"Error procesando respuesta de red: {e}",
                         f"Error processing network response: {e}"))

    page.on("response", on_response)
    return captured


def scrape_from_dom(page, limit: int, modo: str = "keyword",
                    cuenta: str | None = None) -> list[dict]:
    results, seen_ids = [], set()
    es_cuenta = modo == "cuenta"
    if es_cuenta:
        selectors = [
            '[data-e2e="user-post-item"]',
            '[data-e2e="user-post-item-list"] > div',
            'div[class*="DivItemContainerV2"]',
            'article[data-e2e]',
        ]
        sel_desc = '[data-e2e="user-post-item-desc"], [class*="SpanText"]'
    else:
        selectors = [
            'div[data-e2e="search_video-item"]',
            'div[class*="DivItemContainerV2"]',
            'div[class*="search-item-container"]',
            'article[data-e2e]',
        ]
        sel_desc = '[data-e2e="search-card-desc"],[class*="SpanText"]'
    for sel in selectors:
        count = page.locator(sel).count()
        if count > 0:
            log.info(tr(f"Selector DOM: {sel!r} ({count} tarjetas)",
                        f"DOM selector: {sel!r} ({count} cards)"))
            for card in page.locator(sel).all():
                if len(results) >= limit:
                    break
                try:
                    link = card.locator("a[href*='/video/']").first
                    href = link.get_attribute("href") if link.count() else ""
                    m = re.search(r"/video/(\d+)", href or "")
                    if not m:
                        continue
                    vid_id = m.group(1)
                    if vid_id in seen_ids:
                        continue
                    seen_ids.add(vid_id)
                    full_url = href if href.startswith("http") else f"https://www.tiktok.com{href}"
                    desc_el = card.locator(sel_desc).first
                    desc = desc_el.inner_text().strip() if desc_el.count() else ""
                    if not desc:
                        img = card.locator("img[alt]").first
                        if img.count():
                            desc = (img.get_attribute("alt") or "").strip()
                    author_el = card.locator('a[href*="/@"]').first
                    creator = ""
                    if author_el.count():
                        raw_a = author_el.get_attribute("href") or ""
                        m2 = re.search(r"/@([\w.]+)", raw_a)
                        creator = f"@{m2.group(1)}" if m2 else ""
                    if not creator and es_cuenta and cuenta:
                        creator = cuenta if cuenta.startswith("@") else f"@{cuenta}"
                    results.append({
                        "id": vid_id, "url": full_url,
                        "title": desc[:120] or tr("Sin título", "Untitled"),
                        "description": desc, "views": 0, "likes": 0, "shares": 0, "saves": None,
                        "publish_date": "",
                        "creator_id": creator.lstrip("@"),
                        "status": "pending",
                        "seen": False,
                    })
                except Exception as e:
                    log.debug(tr(f"DOM card error: {e}", f"DOM card error: {e}"))
            break
    return results


def normalize_api_item(item: dict, default_creator: str | None = None) -> dict | None:
    try:
        v = item.get("item", item)
        if not isinstance(v, dict):
            return None
        vid_id = str(v.get("id") or v.get("aweme_id") or "")
        if not vid_id:
            return None
        author = v.get("author") or {}
        stats  = v.get("stats") or v.get("statistics") or {}
        video  = v.get("video") or {}
        desc   = v.get("desc") or v.get("title") or ""
        ct = v.get("createTime") or v.get("create_time") or 0
        try:
            pub = datetime.fromtimestamp(int(ct), tz=timezone.utc).strftime("%Y-%m-%d")
        except Exception:
            pub = ""
        cname = author.get("uniqueId") or author.get("unique_id") or ""
        if not cname and default_creator:
            cname = (normalizar_cuenta(default_creator) or default_creator).lstrip("@")
        if cname and not cname.startswith("@"):
            cname = f"@{cname}"
        def n(k1, k2): return _fmt(stats.get(k1) or stats.get(k2))
        return {
            "id": vid_id, "url": f"https://www.tiktok.com/{cname}/video/{vid_id}",
            "title": desc[:120], "description": desc,
            "views": n("playCount","play_count"), "likes": n("diggCount","digg_count"),
            "shares": n("shareCount","share_count"), "saves": n("collectCount","collect_count") or None,
            "publish_date": pub, 
            "creator_id": cname.lstrip("@"),
            "status": "pending",
            "seen": False,
        }
    except Exception as e:
        log.debug(f"normalize error: {e}")
        return None

def _fmt(n):
    if n is None: return 0
    s = str(n).strip().replace(",","")
    try:
        if s.upper().endswith("M"): return int(float(s[:-1])*1_000_000)
        if s.upper().endswith("K"): return int(float(s[:-1])*1_000)
        return int(float(s))
    except: return 0


# ══════════════════════════════════════════════════════════════════════════════
#  SCRAPER PRINCIPAL
# ══════════════════════════════════════════════════════════════════════════════

def scrape(objetivo: str, limit: int, headed: bool,
           modo: str = "keyword") -> list[dict]:
    modo = normalizar_modo(modo)
    es_cuenta = modo == "cuenta"
    if es_cuenta:
        cuenta = normalizar_cuenta(objetivo)
        if not cuenta:
            raise ValueError(tr(f"Cuenta no válida: {objetivo!r}",
                                f"Invalid account: {objetivo!r}"))
        objetivo = cuenta
        log.info(tr(f"Cuenta: {objetivo!r}  |  límite: {limit}",
                    f"Account: {objetivo!r}  |  limit: {limit}"))
        contexto = tr(f"Cuenta: '{objetivo}'", f"Account: '{objetivo}'")
    else:
        log.info(tr(f"Búsqueda: {objetivo!r}  |  límite: {limit}",
                    f"Search: {objetivo!r}  |  limit: {limit}"))
        contexto = tr(f"Búsqueda: '{objetivo}'", f"Search: '{objetivo}'")

    info = cookies_info()
    if not info.get("exists"):
        msg = tr("Sin cookies. Ejecuta primero: python Scraper.py --login",
                 "No cookies. First run: python Scraper.py --login")
        log.warning(msg)
        notificar_error_critico(msg, fuente=FUENTE)
    elif not info.get("has_session"):
        msg = tr("Cookies sin sesión activa. Considera: python Scraper.py --login",
                 "Cookies with no active session. Consider: python Scraper.py --login")
        log.warning(msg)
        notificar_error_general(msg, contexto, fuente=FUENTE)
    else:
        log.info(tr(f"Sesión detectada (expira: {info.get('expires','?')})",
                    f"Session detected (expires: {info.get('expires','?')})"))

    results, seen_ids = [], set()
    ua = random.choice(USER_AGENTS)
    default_creator = objetivo if es_cuenta else None

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=not headed,
            args=[
                "--no-sandbox",
                "--disable-setuid-sandbox",
                "--disable-blink-features=AutomationControlled",
                "--disable-dev-shm-usage",
                "--window-size=1366,768",
            ],
        )
        loc = locale_sistema()
        lang = loc.split("-")[0]
        idiomas = [loc] + ([lang] if lang != loc else []) + (["en"] if lang != "en" else [])
        accept = f"{loc},en;q=0.9" if lang == "en" else f"{loc},{lang};q=0.9,en;q=0.8"
        context = browser.new_context(
            user_agent=ua, viewport=VIEWPORT, locale=loc,
            timezone_id=zona_horaria_sistema(), has_touch=False,
            extra_http_headers={"Accept-Language": accept},
        )
        idiomas_js = json.dumps(idiomas)
        context.add_init_script(f"""
            Object.defineProperty(navigator, 'webdriver', {{ get: () => undefined }});
            Object.defineProperty(navigator, 'languages', {{ get: () => {idiomas_js} }});
            Object.defineProperty(navigator, 'plugins',   {{ get: () => [1,2,3,4,5] }});
            window.chrome = {{ runtime: {{}} }};
        """)
        has_session = load_cookies(context)
        page = context.new_page()
        if STEALTH_AVAILABLE:
            stealth_sync(page)

        api_buffer = setup_network_intercept(page, modo=modo, cuenta=default_creator)

        # Cargar TikTok con las cookies ya inyectadas
        log.info(tr("Abriendo TikTok...", "Opening TikTok..."))
        try:
            page.goto("https://www.tiktok.com", wait_until="domcontentloaded", timeout=30_000)
        except PWTimeout:
            log.warning(tr("Timeout homepage, continuando...",
                           "Homepage timeout, continuing..."))
        time.sleep(random.uniform(2, 3.5))

        # Guardar cookies actualizadas (TikTok puede refrescar tokens)
        if has_session:
            save_cookies(context)

        # Cerrar banner de cookies
        for sel in ['button[id*="accept"]', 'button:has-text("Accept all")',
                    'button:has-text("Aceptar")', 'button[data-e2e="cookie-banner-accept"]']:
            try:
                btn = page.locator(sel).first
                if btn.is_visible(timeout=2000):
                    btn.click()
                    time.sleep(random.uniform(0.8, 1.5))
                    break
            except Exception:
                pass

        # Navegar a la búsqueda o al perfil
        if es_cuenta:
            destino = url_perfil(objetivo)
            log.info(tr(f"Abriendo perfil: {destino}", f"Opening profile: {destino}"))
            error_carga = tr("No se pudo cargar el perfil", "Could not load the profile")
        else:
            destino = url_busqueda(objetivo)
            log.info(tr(f"Buscando: {destino}", f"Searching: {destino}"))
            error_carga = tr("No se pudo cargar la búsqueda", "Could not load the search")

        if es_cuenta:
            try:
                page.goto(destino, wait_until="domcontentloaded", timeout=35_000)
            except PWTimeout:
                log.error(error_carga)
                notificar_error_general(error_carga, contexto, fuente=FUENTE)
                browser.close()
                return []
            try:
                page.wait_for_selector(
                    '[data-e2e="user-post-item"], [data-e2e="user-post-item-list"]',
                    timeout=10_000,
                )
            except PWTimeout:
                pass
        else:
            try:
                page.goto(destino, wait_until="networkidle", timeout=35_000)
            except PWTimeout:
                try:
                    page.wait_for_load_state("domcontentloaded", timeout=15_000)
                except PWTimeout:
                    log.error(error_carga)
                    notificar_error_general(error_carga, contexto, fuente=FUENTE)
                    browser.close()
                    return []

        time.sleep(random.uniform(2.5, 4))
        save_cookies(context)  # guardar tokens frescos

        def drain_buffer():
            """Vacía api_buffer hacia results. Devuelve cuántos nuevos se añadieron."""
            added = 0
            for raw in list(api_buffer):
                if len(results) >= limit:
                    break
                norm = normalize_api_item(raw, default_creator=default_creator)
                if norm and norm["id"] not in seen_ids:
                    seen_ids.add(norm["id"])
                    results.append(norm)
                    added += 1
            api_buffer.clear()
            return added

        # ── Extracción inicial ────────────────────────────────────────────
        items_iniciales = (extract_profile_ssr(page) if es_cuenta
                           else extract_from_next_data(page))
        for item in items_iniciales:
            if len(results) >= limit:
                break
            norm = normalize_api_item(item, default_creator=default_creator)
            if norm and norm["id"] not in seen_ids:
                seen_ids.add(norm["id"])
                results.append(norm)
        drain_buffer()
        log.info(tr(f"Tras carga inicial: {len(results)} vídeos",
                    f"After initial load: {len(results)} videos"))

        # ── Scroll robusto ────────────────────────────────────────────────
        #
        # El problema con TikTok Search: el documento tiene overflow:hidden
        # en <html>/<body>, así que window.scrollY siempre es 0 y cualquier
        # scrollBy/scrollTo sobre window no tiene efecto visible.
        #
        # TikTok usa un IntersectionObserver sobre el último elemento del
        # feed para disparar la carga del siguiente batch. La estrategia
        # correcta es:
        #   1. Localizar el último item de vídeo visible en el DOM.
        #   2. Hacer scrollIntoView sobre él — esto mueve el contenedor
        #      correcto (sea cual sea) y dispara el observer.
        #   3. Esperar a que lleguen nuevos items por red.
        #   4. Repetir desde el nuevo último item.
        #
        # Selectores conocidos de TikTok Search (probados 2024-2025):
        if es_cuenta:
            CARD_SELECTORS = [
                '[data-e2e="user-post-item"]',
                '[data-e2e="user-post-item-list"] > div',
                '[class*="DivItemContainerV2"]',
                'article[data-e2e]',
            ]
        else:
            CARD_SELECTORS = [
                '[data-e2e="search_video-item"]',
                '[class*="DivItemContainerV2"]',
                '[class*="search-item-container"]',
                'article[data-e2e]',
                '[class*="VideoFeedV2"] > div',
                '[class*="DivSearchResultContainer"] > div',
            ]

        def find_last_card():
            """Devuelve el índice del último card visible o None."""
            for sel in CARD_SELECTORS:
                try:
                    count = page.locator(sel).count()
                    if count > 0:
                        return sel, count
                except Exception:
                    pass
            return None, 0

        def scroll_to_last_card(sel, count):
            """Hace scrollIntoView sobre el último card del feed."""
            try:
                last = page.locator(sel).nth(count - 1)
                last.scroll_into_view_if_needed(timeout=3000)
                return True
            except Exception:
                return False

        def count_dom_cards():
            for sel in CARD_SELECTORS:
                try:
                    c = page.locator(sel).count()
                    if c > 0:
                        return sel, c
                except Exception:
                    pass
            return None, 0

        max_scrolls = max(30, limit * 4)
        stale_limit = 8
        scroll_n    = 0
        stale       = 0
        prev_dom_count = 0

        log.info(tr(f"Iniciando scroll (máx. {max_scrolls} pasos)...",
                    f"Starting scroll (max {max_scrolls} steps)..."))

        while len(results) < limit and scroll_n < max_scrolls:

            # Encontrar el último card en DOM y hacer scroll hasta él
            sel, dom_count = count_dom_cards()
            scrolled = False
            if sel and dom_count > 0:
                scrolled = scroll_to_last_card(sel, dom_count)
                if not scrolled:
                    # Fallback: mouse wheel en el centro de la página
                    try:
                        page.mouse.move(683, 400)
                        page.mouse.wheel(0, 1200)
                    except Exception:
                        pass
            else:
                # Sin cards en DOM aún — scroll genérico
                try:
                    page.mouse.move(683, 400)
                    page.mouse.wheel(0, 1200)
                except Exception:
                    pass

            scroll_n += 1

            # Espera adaptativa
            wait = random.uniform(2.5, 4.0) if stale < 3 else random.uniform(4.5, 7.0)
            time.sleep(wait)

            added = drain_buffer()

            # ¿Creció el DOM? (TikTok puede añadir cards antes de que
            # llegue la respuesta de red completa)
            _, new_dom_count = count_dom_cards()
            dom_grew = new_dom_count > prev_dom_count
            prev_dom_count = new_dom_count

            log.info(tr(
                f"  Scroll {scroll_n:>3}/{max_scrolls} | "
                f"+{added} nuevos en buffer | total {len(results)}/{limit} | "
                f"DOM cards: {new_dom_count} | stale={stale}",
                f"  Scroll {scroll_n:>3}/{max_scrolls} | "
                f"+{added} new in buffer | total {len(results)}/{limit} | "
                f"DOM cards: {new_dom_count} | stale={stale}"
            ))

            if added == 0 and not dom_grew:
                stale += 1
                if stale >= stale_limit:
                    log.info(tr(
                        f"Sin nuevos resultados en {stale_limit} scrolls. "
                        f"Probable fin de resultados de TikTok.",
                        f"No new results after {stale_limit} scrolls. "
                        f"Likely end of TikTok results."
                    ))
                    break
            else:
                stale = 0

        # Drenar residuo final
        drain_buffer()

        if not results:
            log.info(tr("Red no capturó nada. Usando extracción DOM como fallback...",
                        "Network captured nothing. Using DOM extraction as fallback..."))
            results = scrape_from_dom(page, limit, modo=modo, cuenta=default_creator)
            if not results and es_cuenta:
                log.info(tr("Comprueba que la cuenta existe, es pública y tiene vídeos.",
                            "Check that the account exists, is public and has videos."))

        save_cookies(context)
        browser.close()

    results = results[:limit]
    log.info(tr(f"Total recopilados: {len(results)}",
                f"Total collected: {len(results)}"))
    return results


# ══════════════════════════════════════════════════════════════════════════════
#  GUARDAR RESULTADOS
# ══════════════════════════════════════════════════════════════════════════════

def save_results(videos: list[dict], output_path: str, objetivo: str,
                 modo: str = "keyword"):
    """
    Fusiona los vídeos nuevos con el archivo existente.

    Lógica de deduplicación:
    - Un vídeo ya existe si su 'id' está en el archivo → se ignora completamente,
      sin modificar su estado ni ningún otro campo (el usuario puede haberlo
      clasificado ya en TikCurator).
    - Los vídeos nuevos se añaden con 'seen': False, que TikCurator usa para
      mostrarlos como "no clasificados todavía".

    'seen' se pone a True automáticamente desde TikCurator cuando el usuario
    aprueba, rechaza o marca como pendiente un vídeo.  El scraper NUNCA
    sobreescribe 'seen': si ya era True (clasificado), lo respeta.
    """
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    existing = []
    if path.exists():
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            existing = data if isinstance(data, list) else data.get("videos", [])
        except Exception as e:
            log.warning(tr(f"No se pudo leer archivo existente: {e}",
                           f"Could not read existing file: {e}"))

    existing_ids = {v["id"] for v in existing}

    # Solo añadir vídeos cuyo ID no aparece ya en el archivo
    new_videos = [v for v in videos if v["id"] not in existing_ids]

    # Asegurarse de que los nuevos tienen los campos de seguimiento
    for v in new_videos:
        v.setdefault("seen", False)

    # Los existentes NO se modifican — sus clasificaciones se conservan
    merged = existing + new_videos

    with open(path, "w", encoding="utf-8") as f:
        json.dump(merged, f, ensure_ascii=False, indent=2)

    # Estadísticas de clasificación del archivo completo
    total     = len(merged)
    unseen    = sum(1 for v in merged if not v.get("seen", False))
    approved  = sum(1 for v in merged if v.get("status") == "approved")
    rejected  = sum(1 for v in merged if v.get("status") == "rejected")
    skipped   = len(videos) - len(new_videos)

    print("\n" + "═" * 54)
    if modo == "cuenta":
        print(tr(f"  Cuenta:      {objetivo!r}", f"  Account:     {objetivo!r}"))
    else:
        print(tr(f"  Búsqueda:    {objetivo!r}", f"  Search:      {objetivo!r}"))
    print(tr(f"  Nuevos:      {len(new_videos)}   (ignorados por duplicado: {skipped})",
             f"  New:         {len(new_videos)}   (duplicates ignored: {skipped})"))
    print("  ─────────────────────────────────────────")
    print(tr(f"  Sin ver:     {unseen}  ← los que verás en TikCurator",
             f"  Unseen:      {unseen}  ← the ones you will see in TikCurator"))
    print(tr(f"  Aprobados:   {approved}", f"  Approved:    {approved}"))
    print(tr(f"  Rechazados:  {rejected}", f"  Rejected:    {rejected}"))
    print(tr(f"  Total total: {total}", f"  Grand total: {total}"))
    print(tr(f"  Archivo:     {path.resolve()}", f"  File:        {path.resolve()}"))
    print("═" * 54 + "\n")


# ══════════════════════════════════════════════════════════════════════════════
#  ENTRY POINT
# ══════════════════════════════════════════════════════════════════════════════

def main():
    es = idioma_actual() == "es"
    parser = argparse.ArgumentParser(
        description=tr("TikTok Scraper → JSON para TikCurator",
                      "TikTok Scraper → JSON for TikCurator"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=tr("""
Ejemplos:
  python Scraper.py --login               # login con Chrome real (una sola vez)
  python Scraper.py --check-login         # ver estado de la sesión
  python Scraper.py "baile viral"         # búsqueda por palabra clave
  python Scraper.py "gaming" --limit 50
  python Scraper.py "recetas" --output cocina.json --headed
  python Scraper.py --cuenta @usuario     # vídeos de una cuenta de TikTok
  python Scraper.py --cuenta https://www.tiktok.com/@usuario --limit 20
        """, """
Examples:
  python Scraper.py --login               # log in with real Chrome (once)
  python Scraper.py --check-login         # check session status
  python Scraper.py "viral dance"         # keyword search
  python Scraper.py "gaming" --limit 50
  python Scraper.py "recipes" --output recipes.json --headed
  python Scraper.py --account @user       # videos from a TikTok account
  python Scraper.py --account https://www.tiktok.com/@user --limit 20
        """),
    )
    parser.add_argument("keyword", nargs="?",
                        help=tr("Palabra o frase de búsqueda", "Search word or phrase"))
    parser.add_argument("--cuenta", "--account", dest="cuenta", metavar="USUARIO",
                        help=tr("Cuenta de TikTok (@usuario o URL del perfil)",
                                "TikTok account (@user or profile URL)"))
    parser.add_argument("--login",       action="store_true",
                        help=tr("Iniciar sesión con Chrome real", "Log in with real Chrome"))
    parser.add_argument("--check-login", action="store_true",
                        help=tr("Ver estado de la sesión guardada", "Show saved session status"))
    parser.add_argument("--limit",  "-l", type=int,  default=30,
                        help=tr("Máximo de vídeos (default: 30)", "Maximum videos (default: 30)"))
    parser.add_argument("--output", "-o", default=None,
                        help=tr("Archivo de salida (por defecto: tiktok_videos.json "
                                "o Data/@cuenta.json)",
                                "Output file (default: tiktok_videos.json "
                                "or Data/@account.json)"))
    parser.add_argument("--headed",       action="store_true",
                        help=tr("Mostrar navegador durante el scraping", "Show browser while scraping"))
    args = parser.parse_args()

    if args.login:
        do_login()
        return

    if args.check_login:
        do_check_login()
        return

    if args.keyword and args.cuenta:
        parser.print_help()
        print(tr("\nError: indica una palabra clave o --cuenta, no ambas.",
                 "\nError: specify a keyword or --account, not both."))
        sys.exit(1)

    if args.cuenta:
        modo = "cuenta"
        objetivo = normalizar_cuenta(args.cuenta)
        if not objetivo:
            print(tr(f"\nError: cuenta de TikTok no válida: {args.cuenta!r}",
                     f"\nError: invalid TikTok account: {args.cuenta!r}"))
            print(tr("Usa @usuario, usuario o la URL del perfil.",
                     "Use @user, user or the profile URL."))
            sys.exit(1)
    elif args.keyword:
        modo = "keyword"
        objetivo = args.keyword
    else:
        parser.print_help()
        print(tr("\nError: indica una palabra clave, --cuenta o usa --login",
                 "\nError: specify a keyword, --account or use --login"))
        sys.exit(1)

    if args.output is None:
        if modo == "cuenta":
            output = str(Path("Data") / f"{objetivo}.json")
        else:
            output = "tiktok_videos.json"
    else:
        output = args.output

    if modo == "cuenta":
        contexto = tr(f"Cuenta: '{objetivo}'", f"Account: '{objetivo}'")
    else:
        contexto = tr(f"Búsqueda: '{objetivo}'", f"Search: '{objetivo}'")

    limpiar_errores()
    try:
        videos = scrape(objetivo=objetivo, limit=args.limit,
                        headed=args.headed, modo=modo)
    except Exception as e:
        log.exception(tr(f"Error inesperado durante el scraping de '{objetivo}'",
                         f"Unexpected error while scraping '{objetivo}'"))
        notificar_error_general(str(e), contexto, fuente=FUENTE)
        enviar_todos_los_errores()
        sys.exit(1)

    if videos:
        save_results(videos, output, objetivo, modo=modo)
    else:
        if modo == "cuenta":
            msg = tr("Sin resultados. Comprueba que la cuenta existe, es pública y tiene vídeos.",
                     "No results. Check that the account exists, is public and has videos.")
        else:
            msg = tr("Sin resultados. Si el problema persiste: python Scraper.py --login",
                     "No results. If the problem persists: python Scraper.py --login")
        log.error(msg)
        notificar_error_general(msg, contexto, fuente=FUENTE)
        enviar_todos_los_errores()
        sys.exit(1)

    enviar_todos_los_errores()


if __name__ == "__main__":
    main()
