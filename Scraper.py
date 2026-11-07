"""
TikTok Scraper — búsqueda por palabra clave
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

# ── Dependencias ───────────────────────────────────────────────────────────────
try:
    from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout
except ImportError:
    print("ERROR: Playwright no está instalado.")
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
    print("⚠️ telegram_notifier.py no encontrado. No se enviarán notificaciones de error.")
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
    "uid_tt", "uid_tt_ss", "s_v_web_id",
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
            log.info(f"Chrome encontrado: {path}")
            return str(path)

    # Intentar con which/where
    for name in ("google-chrome", "google-chrome-stable", "chromium-browser", "chromium"):
        found = shutil.which(name)
        if found:
            log.info(f"Chrome encontrado en PATH: {found}")
            return found

    return None


# ══════════════════════════════════════════════════════════════════════════════
#  GESTIÓN DE COOKIES
# ══════════════════════════════════════════════════════════════════════════════

def save_cookies(context) -> int:
    cookies = context.cookies()
    tiktok_cookies = [c for c in cookies if "tiktok.com" in c.get("domain", "")]
    COOKIES_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(COOKIES_FILE, "w", encoding="utf-8") as f:
        json.dump(tiktok_cookies, f, indent=2)
    log.info(f"✓ {len(tiktok_cookies)} cookies guardadas → {COOKIES_FILE.name}")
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
        log.info(f"Cookies cargadas: {len(cookies)}  |  sesión: {'✓' if has_session else '✗'}")
        return has_session
    except Exception as e:
        log.warning(f"No se pudieron cargar cookies: {e}")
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
                        if min_expires else "desconocida"),
            "has_session": bool(session_cookies),
        }
    except Exception as e:
        return {"exists": True, "error": str(e)}


# ══════════════════════════════════════════════════════════════════════════════
#  MODO LOGIN — usa Chrome real vía CDP (sin detección)
# ══════════════════════════════════════════════════════════════════════════════

def do_login():
    """
    Estrategia A: lanza TU Chrome real con --remote-debugging-port.
    Playwright se conecta a él vía CDP — Chrome no sabe que está siendo controlado,
    por lo que no hay ninguna huella de automatización.
    """
    chrome_path = find_chrome()

    if not chrome_path:
        print("\n  ✗ No se encontró Google Chrome instalado.")
        print("  Usa el Método B:")
        print("    1. Abre Chrome, ve a tiktok.com e inicia sesión")
        print("    2. Instala la extensión 'Cookie-Editor'")
        print("    3. Exporta las cookies de tiktok.com como JSON")
        print(f"    4. Guarda el archivo como: {COOKIES_FILE.resolve()}")
        return

    # Directorio temporal de perfil para no mezclar con tu perfil real
    # (opcional: puedes apuntar a tu perfil real para reusar logins previos)
    tmp_profile = Path(__file__).parent / "chrome_profile_tiktok"
    tmp_profile.mkdir(exist_ok=True)

    print("\n" + "═" * 62)
    print("  MODO LOGIN — Chrome Real")
    print("═" * 62)
    print(f"  Chrome:   {chrome_path}")
    print(f"  Perfil:   {tmp_profile}")
    print()
    print("  1. Se abrirá tu Chrome real.")
    print("  2. Inicia sesión en TikTok con normalidad.")
    print("     (email, Google, QR — lo que prefieras)")
    print("  3. Cuando estés en la página principal (con tu")
    print("     avatar visible), vuelve aquí y pulsa ENTER.")
    print("═" * 62 + "\n")

    # Lanzar Chrome con depuración remota habilitada
    chrome_args = [
        chrome_path,
        f"--remote-debugging-port={CDP_PORT}",
        f"--user-data-dir={tmp_profile}",
        "--no-first-run",
        "--no-default-browser-check",
        "https://www.tiktok.com/login",
    ]

    log.info("Lanzando Chrome real...")
    proc = subprocess.Popen(
        chrome_args,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    # Esperar a que Chrome levante el puerto CDP
    import socket
    for attempt in range(20):
        time.sleep(1)
        try:
            s = socket.create_connection(("127.0.0.1", CDP_PORT), timeout=1)
            s.close()
            log.info(f"Chrome CDP listo en puerto {CDP_PORT}")
            break
        except (ConnectionRefusedError, OSError):
            if attempt == 19:
                log.error("Chrome no levantó el puerto CDP. Prueba el Método B.")
                proc.terminate()
                return

    input("  Pulsa ENTER cuando hayas iniciado sesión en TikTok... ")

    # Conectarse a Chrome vía CDP y extraer las cookies
    log.info("Conectando a Chrome para extraer cookies...")
    try:
        with sync_playwright() as p:
            # connect_over_cdp se conecta al Chrome REAL ya abierto
            browser = p.chromium.connect_over_cdp(f"http://127.0.0.1:{CDP_PORT}")
            contexts = browser.contexts
            if not contexts:
                log.error("No se pudo obtener el contexto de Chrome.")
                browser.close()
                proc.terminate()
                return

            context = contexts[0]
            n = save_cookies(context)
            browser.close()

        info = cookies_info()
        print()
        if info.get("has_session"):
            print(f"  ✓ Sesión guardada correctamente.")
            print(f"    Cookies:  {n}")
            print(f"    Expira:   {info.get('expires', '?')}")
            print(f"    Archivo:  {COOKIES_FILE.resolve()}")
        else:
            print(f"  ⚠ Se guardaron {n} cookies pero no se detectó sesión.")
            print("    ¿Completaste el login en TikTok?")
    except Exception as e:
        log.error(f"Error conectando vía CDP: {e}")
        print("\n  Si el error persiste, usa el Método B (Cookie-Editor).")
    finally:
        proc.terminate()

    print()
    print("  Ahora puedes usar el scraper:")
    print('  python Scraper.py "tu búsqueda"\n')


# ══════════════════════════════════════════════════════════════════════════════
#  CHECK LOGIN
# ══════════════════════════════════════════════════════════════════════════════

def do_check_login():
    info = cookies_info()
    print("\n" + "═" * 50)
    print("  ESTADO DE LA SESIÓN")
    print("═" * 50)
    if not info.get("exists"):
        print("  ✗ No hay cookies guardadas.")
        print("  → Ejecuta: python Scraper.py --login")
    elif "error" in info:
        print(f"  ✗ Error: {info['error']}")
    else:
        print(f"  Archivo:   {COOKIES_FILE.resolve()}")
        print(f"  Cookies:   {info['total']}")
        s = info["has_session"]
        print(f"  Sesión:    {'✓ Activa' if s else '✗ No detectada'}")
        if info.get("session_cookies"):
            print(f"  Claves:    {', '.join(info['session_cookies'])}")
        print(f"  Expira:    {info.get('expires', '?')}")
        if not s:
            print("\n  → Vuelve a hacer login: python Scraper.py --login")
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


def setup_network_intercept(page) -> list:
    """
    Intercepta las respuestas de la API interna de búsqueda de TikTok.

    TikTok devuelve, en el mismo endpoint de búsqueda, una MEZCLA de tipos
    de contenido (vídeos, sugerencias de usuario, "related searches",
    anuncios, etc). Cada ítem trae un campo 'type' (o lo trae anidado en
    item_list) que identificamos para quedarnos solo con los vídeos reales.
    """
    captured = []
    stats = {"responses": 0, "raw_items": 0, "non_video_skipped": 0}

    def _is_video_item(it: dict) -> bool:
        """Determina si un ítem crudo de la API es realmente un vídeo."""
        if not isinstance(it, dict):
            return False
        v = it.get("item", it)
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

    def on_response(response):
        try:
            url = response.url
            # Ampliar el matching: TikTok usa varias rutas para resultados
            # de búsqueda y su paginación (general/full, item_list, etc.)
            is_search_endpoint = any(p in url for p in (
                "api/search/general/full",
                "api/search/item",
                "api/search/general",
                "api/recommend",
                "/search/general",
            ))
            if not is_search_endpoint or response.status != 200:
                return

            body = response.json()
            if not isinstance(body, dict):
                return

            raw_items = (
                body.get("data")
                or body.get("item_list")
                or body.get("aweme_list")
                or []
            )
            if not raw_items:
                return

            stats["responses"] += 1
            stats["raw_items"] += len(raw_items)

            video_items = [it for it in raw_items if _is_video_item(it)]
            skipped = len(raw_items) - len(video_items)
            stats["non_video_skipped"] += skipped

            if video_items:
                captured.extend(video_items)
                msg = f"  ↳ Red [{url.split('?')[0].split('/')[-1]}]: +{len(video_items)} vídeos"
                if skipped:
                    msg += f"  ({skipped} no-vídeo descartados)"
                msg += f"  | buffer: {len(captured)}"
                log.info(msg)
        except Exception as e:
            log.debug(f"Error procesando respuesta de red: {e}")

    page.on("response", on_response)
    return captured


def scrape_from_dom(page, limit: int) -> list[dict]:
    results, seen_ids = [], set()
    for sel in ['div[data-e2e="search_video-item"]', 'div[class*="DivItemContainerV2"]',
                'div[class*="search-item-container"]', 'article[data-e2e]']:
        count = page.locator(sel).count()
        if count > 0:
            log.info(f"Selector DOM: {sel!r} ({count} tarjetas)")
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
                    desc_el = card.locator('[data-e2e="search-card-desc"],[class*="SpanText"]').first
                    desc = desc_el.inner_text().strip() if desc_el.count() else ""
                    author_el = card.locator('a[href*="/@"]').first
                    creator = ""
                    if author_el.count():
                        raw_a = author_el.get_attribute("href") or ""
                        m2 = re.search(r"/@([\w.]+)", raw_a)
                        creator = f"@{m2.group(1)}" if m2 else ""
                    thumb_el = card.locator("img").first
                    thumb = (thumb_el.get_attribute("src") or "") if thumb_el.count() else ""
                    results.append({
                        "id": vid_id, "url": full_url, "title": desc[:120] or "Sin título",
                        "description": desc, "views": 0, "likes": 0, "shares": 0, "saves": None,
                        "publish_date": "",
                        "creator_name": creator, "creator_id": creator.lstrip("@"),
                        "status": "pending", "notes": "", 
                        "seen": False,
                    })
                except Exception as e:
                    log.debug(f"DOM card error: {e}")
            break
    return results


def normalize_api_item(item: dict) -> dict | None:
    try:
        v = item.get("item", item)
        vid_id = str(v.get("id") or v.get("aweme_id") or "")
        if not vid_id:
            return None
        author = v.get("author") or {}
        stats  = v.get("stats") or v.get("statistics") or {}
        video  = v.get("video") or {}
        desc   = v.get("desc") or v.get("title") or ""
        thumb  = (video.get("cover") or video.get("originCover") or "")
        if isinstance(thumb, dict):
            urls = thumb.get("url_list", [])
            thumb = urls[0] if urls else ""
        ct = v.get("createTime") or v.get("create_time") or 0
        try:
            pub = datetime.fromtimestamp(int(ct), tz=timezone.utc).strftime("%Y-%m-%d")
        except Exception:
            pub = ""
        cname = author.get("uniqueId") or author.get("unique_id") or ""
        if cname and not cname.startswith("@"):
            cname = f"@{cname}"
        def n(k1, k2): return _fmt(stats.get(k1) or stats.get(k2))
        return {
            "id": vid_id, "url": f"https://www.tiktok.com/{cname}/video/{vid_id}",
            "title": desc[:120], "description": desc,
            "views": n("playCount","play_count"), "likes": n("diggCount","digg_count"),
            "shares": n("shareCount","share_count"), "saves": n("collectCount","collect_count") or None,
            "publish_date": pub, 
            "creator_name": cname, "creator_id": cname.lstrip("@"),
            "status": "pending", "notes": "",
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

def scrape(keyword: str, limit: int, headed: bool) -> list[dict]:
    log.info(f"Búsqueda: {keyword!r}  |  límite: {limit}")

    info = cookies_info()
    if not info.get("exists"):
        log.warning("Sin cookies. Ejecuta primero: python Scraper.py --login")
        notificar_error_critico("Sin cookies. Ejecuta primero: python Scraper.py --login", fuente=FUENTE)
    elif not info.get("has_session"):
        log.warning("Cookies sin sesión activa. Considera: python Scraper.py --login")
        notificar_error_general("Cookies sin sesión activa. Considera: python Scraper.py --login", f"Búsqueda: '{keyword}'", fuente=FUENTE)
    else:
        log.info(f"Sesión detectada (expira: {info.get('expires','?')})")

    results, seen_ids = [], set()
    ua = random.choice(USER_AGENTS)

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
        context = browser.new_context(
            user_agent=ua, viewport=VIEWPORT, locale="es-ES",
            timezone_id="Europe/Madrid", has_touch=False,
            extra_http_headers={"Accept-Language": "es-ES,es;q=0.9,en;q=0.8"},
        )
        context.add_init_script("""
            Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
            Object.defineProperty(navigator, 'languages', { get: () => ['es-ES','es','en'] });
            Object.defineProperty(navigator, 'plugins',   { get: () => [1,2,3,4,5] });
            window.chrome = { runtime: {} };
        """)
        has_session = load_cookies(context)
        page = context.new_page()
        if STEALTH_AVAILABLE:
            stealth_sync(page)

        api_buffer = setup_network_intercept(page)

        # Cargar TikTok con las cookies ya inyectadas
        log.info("Abriendo TikTok...")
        try:
            page.goto("https://www.tiktok.com", wait_until="domcontentloaded", timeout=30_000)
        except PWTimeout:
            log.warning("Timeout homepage, continuando...")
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

        # Navegar a la búsqueda
        search_url = f"https://www.tiktok.com/search?q={keyword.replace(' ','%20')}&type=video"
        log.info(f"Buscando: {search_url}")
        try:
            page.goto(search_url, wait_until="networkidle", timeout=35_000)
        except PWTimeout:
            try:
                page.wait_for_load_state("domcontentloaded", timeout=15_000)
            except PWTimeout:
                log.error("No se pudo cargar la búsqueda")
                notificar_error_general("No se pudo cargar la búsqueda", f"Búsqueda: '{keyword}'", fuente=FUENTE)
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
                norm = normalize_api_item(raw)
                if norm and norm["id"] not in seen_ids:
                    seen_ids.add(norm["id"])
                    results.append(norm)
                    added += 1
            api_buffer.clear()
            return added

        # ── Extracción inicial ────────────────────────────────────────────
        for item in extract_from_next_data(page):
            if len(results) >= limit:
                break
            norm = normalize_api_item(item)
            if norm and norm["id"] not in seen_ids:
                seen_ids.add(norm["id"])
                results.append(norm)
        drain_buffer()
        log.info(f"Tras carga inicial: {len(results)} vídeos")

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

        log.info(f"Iniciando scroll (máx. {max_scrolls} pasos)...")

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

            log.info(
                f"  Scroll {scroll_n:>3}/{max_scrolls} | "
                f"+{added} nuevos en buffer | total {len(results)}/{limit} | "
                f"DOM cards: {new_dom_count} | stale={stale}"
            )

            if added == 0 and not dom_grew:
                stale += 1
                if stale >= stale_limit:
                    log.info(
                        f"Sin nuevos resultados en {stale_limit} scrolls. "
                        f"Probable fin de resultados de TikTok."
                    )
                    break
            else:
                stale = 0

        # Drenar residuo final
        drain_buffer()

        if not results:
            log.info("Red no capturó nada. Usando extracción DOM como fallback...")
            results = scrape_from_dom(page, limit)

        save_cookies(context)
        browser.close()

    results = results[:limit]
    log.info(f"Total recopilados: {len(results)}")
    return results


# ══════════════════════════════════════════════════════════════════════════════
#  GUARDAR RESULTADOS
# ══════════════════════════════════════════════════════════════════════════════

def save_results(videos: list[dict], output_path: str, keyword: str):
    """
    Fusiona los vídeos nuevos con el archivo existente.

    Lógica de deduplicación:
    - Un vídeo ya existe si su 'id' está en el archivo → se ignora completamente,
      sin modificar su estado, notas ni ningún campo (el usuario puede haberlo
      clasificado ya en TikCurator).
    - Los vídeos nuevos se añaden con 'seen': False, que TikCurator usa para
      mostrarlos como "no clasificados todavía".

    'seen' se pone a True automáticamente desde TikCurator cuando el usuario
    aprueba, rechaza o marca como pendiente un vídeo.  El scraper NUNCA
    sobreescribe 'seen': si ya era True (clasificado), lo respeta.
    """
    path = Path(output_path)
    existing = []
    if path.exists():
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            existing = data if isinstance(data, list) else data.get("videos", [])
        except Exception as e:
            log.warning(f"No se pudo leer archivo existente: {e}")

    existing_ids = {v["id"] for v in existing}

    # Solo añadir vídeos cuyo ID no aparece ya en el archivo
    new_videos = [v for v in videos if v["id"] not in existing_ids]

    # Asegurarse de que los nuevos tienen los campos de seguimiento
    for v in new_videos:
        v.setdefault("seen", False)

    # Los existentes NO se modifican — sus clasificaciones y notas se conservan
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
    print(f"  Búsqueda:    {keyword!r}")
    print(f"  Nuevos:      {len(new_videos)}   (ignorados por duplicado: {skipped})")
    print(f"  ─────────────────────────────────────────")
    print(f"  Sin ver:     {unseen}  ← los que verás en TikCurator")
    print(f"  Aprobados:   {approved}")
    print(f"  Rechazados:  {rejected}")
    print(f"  Total total: {total}")
    print(f"  Archivo:     {path.resolve()}")
    print("═" * 54 + "\n")


# ══════════════════════════════════════════════════════════════════════════════
#  ENTRY POINT
# ══════════════════════════════════════════════════════════════════════════════

def main():
    parser = argparse.ArgumentParser(
        description="TikTok Scraper → JSON para TikCurator",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Ejemplos:
  python Scraper.py --login               # login con Chrome real (una sola vez)
  python Scraper.py --check-login         # ver estado de la sesión
  python Scraper.py "baile viral"         # búsqueda
  python Scraper.py "gaming" --limit 50
  python Scraper.py "recetas" --output cocina.json --headed
        """,
    )
    parser.add_argument("keyword", nargs="?", help="Palabra o frase de búsqueda")
    parser.add_argument("--login",       action="store_true", help="Iniciar sesión con Chrome real")
    parser.add_argument("--check-login", action="store_true", help="Ver estado de la sesión guardada")
    parser.add_argument("--limit",  "-l", type=int,  default=30,                 help="Máximo de vídeos (default: 30)")
    parser.add_argument("--output", "-o", default="tiktok_videos.json",          help="Archivo de salida")
    parser.add_argument("--headed",       action="store_true",                   help="Mostrar navegador durante el scraping")
    args = parser.parse_args()

    if args.login:
        do_login()
        return

    if args.check_login:
        do_check_login()
        return

    if not args.keyword:
        parser.print_help()
        print("\nError: indica una palabra clave o usa --login")
        sys.exit(1)

    limpiar_errores()
    try:
        videos = scrape(keyword=args.keyword, limit=args.limit, headed=args.headed)
    except Exception as e:
        log.exception(f"Error inesperado durante el scraping de '{args.keyword}'")
        notificar_error_general(str(e), f"Búsqueda: '{args.keyword}'", fuente=FUENTE)
        enviar_todos_los_errores()
        sys.exit(1)

    if videos:
        save_results(videos, args.output, args.keyword)
    else:
        log.error("Sin resultados. Si el problema persiste: python Scraper.py --login")
        notificar_error_general(
            "Sin resultados. Si el problema persiste: python Scraper.py --login",
            f"Búsqueda: '{args.keyword}'", fuente=FUENTE
        )
        enviar_todos_los_errores()
        sys.exit(1)

    enviar_todos_los_errores()


if __name__ == "__main__":
    main()
