import argparse
import json
import logging
import os
import platform
import re
import shutil
import socket
import subprocess
import sys
import time
import unicodedata
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Optional, List, Dict, Any

from i18n import tr

try:
    from playwright.sync_api import (
        sync_playwright,
        Page,
        BrowserContext,
        TimeoutError as PWTimeout,
        expect,
    )
except ImportError:
    print(tr("ERROR: Playwright no está instalado.", "ERROR: Playwright is not installed."))
    print("  pip install playwright")
    print("  playwright install chromium")
    sys.exit(1)

try:
    import requests
except ImportError:
    print(tr("⚠️ Módulo requests no instalado. Las notificaciones de Telegram no funcionarán.",
             "⚠️ requests module not installed. Telegram notifications will not work."))
    requests = None

from login_helper import (
    preparar_entorno_login,
    esperar_cdp,
    guardar_cookies_via_cdp,
    ejecutar_login_web,
    limpiar_bloqueo_perfil,
    ruta_chromium_playwright,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-7s  %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("subir-youtube")


# ══════════════════════════════════════════════════════════════════════════
#  CONFIGURACIÓN / RUTAS
# ══════════════════════════════════════════════════════════════════════════

BASE_DIR      = Path(__file__).resolve().parent
CREDENCIALES  = BASE_DIR / "Credenciales"
COOKIES_FILE  = CREDENCIALES / "youtube_cookies.json"
LOGIN_PROFILE = CREDENCIALES / "chrome_login_temp"
SCHEDULE_FILE = BASE_DIR / "Data" / "Parametros" / "upload_schedule.json"

DATA_DIR   = BASE_DIR / "Data"
VIDEOS_DIR = BASE_DIR / "Videos"

LOGS_DIR = BASE_DIR / "logs" / "subidas"

STUDIO_URL = "https://studio.youtube.com"
DEFAULT_TIMEOUT = 20_000  # ms
CDP_PORT = 9223

# Configuración de programación (sobrescribible en Data/Parametros/config.json)
# Los horarios se calculan internamente en UTC para que la planificación no
# dependa del país ni de la zona horaria del servidor. Ajusta hora_inicio_utc
# (0-23) en ./setup según tu público: 12 UTC son las 12:00 en UTC, las 14:00
# en UTC+2 o las 07:00 en UTC-5, por ejemplo.
try:
    from config_runtime import cargar_config, locale_sistema, zona_horaria_sistema
    _CFG_UP = cargar_config().get("uploader", {})
except Exception:
    _CFG_UP = {}

    def locale_sistema() -> str:
        return "en-US"

    def zona_horaria_sistema() -> str:
        return "UTC"


def _cfg_uploader_int(clave: str, defecto):
    valor = _CFG_UP.get(clave)
    if valor is None:
        return defecto
    try:
        return int(valor)
    except (TypeError, ValueError):
        return defecto


# Valores conservadores para un canal nuevo: 1 subida al día.
SCHEDULE_START_HOUR = _cfg_uploader_int("hora_inicio_utc", 12) % 24  # primera subida del día (UTC)
SCHEDULE_SLOTS_PER_DAY = max(1, _cfg_uploader_int("slots_por_dia", 1))  # subidas por día
SCHEDULE_INTERVAL_HOURS = max(1, _cfg_uploader_int("intervalo_horas", 2))  # separación entre subidas (horas)
SCHEDULE_END_HOUR = SCHEDULE_START_HOUR + SCHEDULE_INTERVAL_HOURS * SCHEDULE_SLOTS_PER_DAY  # hora tope (UTC) antes de pasar al día siguiente
SCHEDULE_WINDOW_DAYS = max(1, _cfg_uploader_int("ventana_dias", 14))  # días de planificación

for _d in (CREDENCIALES, LOGS_DIR, SCHEDULE_FILE.parent):
    _d.mkdir(parents=True, exist_ok=True)


# ══════════════════════════════════════════════════════════════════════════
#  TRADUCCIÓN DE ERRORES Y NOTIFICACIONES POR TELEGRAM
#  (módulos compartidos con Scraper.py y Downloader.py — mismas plantillas
#   en Data/Parametros/errores.json y misma config en Credenciales/telegram_config.json)
# ══════════════════════════════════════════════════════════════════════════

from functools import partial
from error_translator import translator
from telegram_notifier import (
    agregar_error,
    limpiar_errores,
    enviar_todos_los_errores,
    notificar_error as _notificar_error,
    notificar_error_general as _notificar_error_general,
    notificar_error_critico as _notificar_error_critico,
)

FUENTE = "Uploader"
notificar_error = partial(_notificar_error, fuente=FUENTE)
notificar_error_general = partial(_notificar_error_general, fuente=FUENTE)
notificar_error_critico = partial(_notificar_error_critico, fuente=FUENTE)


def notificar_sin_videos(json_name: str = "") -> None:
    """Acumula que no hay videos disponibles para subir"""
    mensaje = translator.traducir_para_telegram(
        tr("No hay videos disponibles para subir", "No videos available to upload"), "", FUENTE)
    if json_name:
        mensaje = mensaje.replace(
            tr("No hay videos disponibles", "No videos available"),
            tr(f"No hay videos disponibles en <b>{json_name}</b>",
               f"No videos available in <b>{json_name}</b>"))
    agregar_error(mensaje)


def notificar_no_hay_espacio() -> None:
    """Acumula que el calendario está lleno"""
    agregar_error(translator.traducir_para_telegram("ventana llena", "", FUENTE))


# ══════════════════════════════════════════════════════════════════════════
#  GESTIÓN DE PROGRAMACIÓN DE SUBIDAS
# ══════════════════════════════════════════════════════════════════════════

class UploadScheduler:
    """Gestiona la programación de subidas con límite de 1 video por hora
    y ventana máxima de 2 semanas."""
    
    def __init__(self, schedule_file: Path):
        self.schedule_file = schedule_file
        self.data = self._load_or_create()
        self._clean_old_entries()
    
    def _load_or_create(self) -> Dict[str, Any]:
        if self.schedule_file.exists():
            try:
                with open(self.schedule_file, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                    if 'scheduled_uploads' not in data:
                        data['scheduled_uploads'] = []
                    if 'last_cleanup' not in data:
                        data['last_cleanup'] = datetime.now(timezone.utc).isoformat()
                    return data
            except Exception as e:
                log.warning(tr(f"Error cargando schedule, creando nuevo: {e}",
                               f"Error loading schedule, creating a new one: {e}"))
                return self._create_empty()
        return self._create_empty()
    
    def _create_empty(self) -> Dict[str, Any]:
        return {
            'scheduled_uploads': [],
            'last_cleanup': datetime.now(timezone.utc).isoformat()
        }
    
    def _save(self):
        with open(self.schedule_file, 'w', encoding='utf-8') as f:
            json.dump(self.data, f, indent=2, ensure_ascii=False)
    
    def _clean_old_entries(self):
        now = datetime.now(timezone.utc)
        cutoff = now - timedelta(days=SCHEDULE_WINDOW_DAYS)
        
        original_count = len(self.data['scheduled_uploads'])
        
        self.data['scheduled_uploads'] = [
            entry for entry in self.data['scheduled_uploads']
            if datetime.fromisoformat(entry['scheduled_time']) > cutoff
        ]
        
        self.data['scheduled_uploads'].sort(
            key=lambda x: x['scheduled_time']
        )
        
        self.data['last_cleanup'] = now.isoformat()
        
        if len(self.data['scheduled_uploads']) != original_count:
            log.info(tr(f"Limpieza: {original_count - len(self.data['scheduled_uploads'])} registros antiguos eliminados",
                        f"Cleanup: {original_count - len(self.data['scheduled_uploads'])} old entries removed"))
            self._save()
    
    @staticmethod
    def _slot_en_rejilla(earliest: datetime) -> datetime:
        """Primer hueco de la rejilla diaria (START, START+INTERVAL, ...) no anterior a `earliest`."""
        horas = [SCHEDULE_START_HOUR + i * SCHEDULE_INTERVAL_HOURS for i in range(SCHEDULE_SLOTS_PER_DAY)]
        dia = earliest.replace(hour=0, minute=0, second=0, microsecond=0)
        while True:
            for h in horas:
                slot = dia.replace(hour=h)
                if slot >= earliest:
                    return slot
            dia += timedelta(days=1)

    def get_next_available_slot(self) -> datetime:
        """
        Calcula la próxima hora disponible para subir: el primer hueco de la
        rejilla diaria que esté al menos 2 horas en el futuro y un intervalo
        después de la última programación. Antes se calculaba redondeando y,
        si caía pasada la medianoche UTC (p.ej. una ejecución de recuperación
        tras un reinicio), programaba de madrugada.
        """
        now = datetime.now(timezone.utc)
        earliest = now + timedelta(hours=2)

        if self.data['scheduled_uploads']:
            # Última hora programada (la mayor, no la última de la lista)
            last_time = max(datetime.fromisoformat(e['scheduled_time'])
                            for e in self.data['scheduled_uploads'])
            earliest = max(earliest, last_time + timedelta(hours=SCHEDULE_INTERVAL_HOURS))

        next_slot = self._slot_en_rejilla(earliest)
        log.debug(tr(f"📅 Próximo slot disponible: {next_slot.strftime('%Y-%m-%d %H:%M')}",
                     f"📅 Next available slot: {next_slot.strftime('%Y-%m-%d %H:%M')}"))
        return next_slot

    def huecos_libres_hasta(self, limite: datetime) -> int:
        """Huecos de la rejilla aún sin programar entre el próximo disponible y `limite`."""
        n = 0
        slot = self.get_next_available_slot()
        while slot <= limite:
            n += 1
            slot = self._slot_en_rejilla(slot + timedelta(hours=SCHEDULE_INTERVAL_HOURS))
        return n

    def subidas_ultimas_24h(self) -> int:
        """Vídeos subidos a YouTube (no publicados: subidos) en las últimas 24 horas."""
        corte = datetime.now(timezone.utc) - timedelta(hours=24)
        n = 0
        for e in self.data['scheduled_uploads']:
            try:
                if datetime.fromisoformat(e.get('upload_time', '')) >= corte:
                    n += 1
            except ValueError:
                pass
        return n

    def subidas_ultimos_7_dias(self) -> int:
        """Vídeos subidos a YouTube en los últimos 7 días (ventana móvil)."""
        corte = datetime.now(timezone.utc) - timedelta(days=7)
        n = 0
        for e in self.data['scheduled_uploads']:
            try:
                if datetime.fromisoformat(e.get('upload_time', '')) >= corte:
                    n += 1
            except ValueError:
                pass
        return n

    def get_window_remaining(self) -> int:
        now = datetime.now(timezone.utc)
        window_end = now + timedelta(days=SCHEDULE_WINDOW_DAYS)
        
        if not self.data['scheduled_uploads']:
            return int(SCHEDULE_WINDOW_DAYS * 24)
        
        last_entry = self.data['scheduled_uploads'][-1]
        last_time = datetime.fromisoformat(last_entry['scheduled_time'])
        
        next_slot = last_time + timedelta(hours=SCHEDULE_INTERVAL_HOURS)
        
        remaining_hours = int((window_end - next_slot).total_seconds() / 3600)
        return max(0, remaining_hours)
    
    def can_schedule(self, video_id: str) -> bool:
        for entry in self.data['scheduled_uploads']:
            if entry.get('video_id') == video_id:
                return False
        return self.get_window_remaining() > 0
    
    def schedule_video(self, video_id: str, video_title: str, 
                       scheduled_time: Optional[datetime] = None,
                       youtube_url: str = "") -> bool:
        if not self.can_schedule(video_id):
            log.warning(tr(f"No se puede programar '{video_title}': ventana llena o video ya programado",
                           f"Cannot schedule '{video_title}': window full or video already scheduled"))
            return False
        
        if scheduled_time is None:
            scheduled_time = self.get_next_available_slot()
        
        scheduled_time = scheduled_time.replace(minute=0, second=0, microsecond=0)
        
        now = datetime.now(timezone.utc)
        min_time = now + timedelta(hours=2)
        if scheduled_time < min_time:
            log.warning(tr(f"⚠️ Hora programada {scheduled_time} es demasiado pronto, ajustando...",
                           f"⚠️ Scheduled time {scheduled_time} is too soon, adjusting..."))
            scheduled_time = self.get_next_available_slot()
        
        if scheduled_time.hour >= SCHEDULE_END_HOUR:
            scheduled_time = scheduled_time + timedelta(days=1)
            scheduled_time = scheduled_time.replace(hour=SCHEDULE_START_HOUR, minute=0, second=0, microsecond=0)
        
        entry = {
            'video_id': video_id,
            'video_title': video_title,
            'youtube_url': youtube_url,
            'upload_time': datetime.now(timezone.utc).isoformat(),
            'scheduled_time': scheduled_time.isoformat()
        }
        
        self.data['scheduled_uploads'].append(entry)
        self.data['scheduled_uploads'].sort(key=lambda x: x['scheduled_time'])
        self._save()
        
        log.info(tr(f"📅 Video programado: '{video_title}' → {scheduled_time.strftime('%Y-%m-%d %H:%M UTC')}",
                    f"📅 Video scheduled: '{video_title}' → {scheduled_time.strftime('%Y-%m-%d %H:%M UTC')}"))
        return True
    
    def update_video_url(self, video_id: str, youtube_url: str):
        for entry in self.data['scheduled_uploads']:
            if entry.get('video_id') == video_id:
                entry['youtube_url'] = youtube_url
                self._save()
                return True
        return False
    
    def get_scheduled_videos(self) -> List[Dict[str, Any]]:
        return self.data['scheduled_uploads'].copy()
    
    def get_schedule_summary(self) -> str:
        if not self.data['scheduled_uploads']:
            return tr("No hay videos programados", "No videos scheduled")
        
        total = len(self.data['scheduled_uploads'])
        first = datetime.fromisoformat(self.data['scheduled_uploads'][0]['scheduled_time'])
        last = datetime.fromisoformat(self.data['scheduled_uploads'][-1]['scheduled_time'])
        remaining = self.get_window_remaining()
        
        return tr(
            f"📊 Programados: {total} videos | "
            f"Desde: {first.strftime('%d/%m %H:%M')} | "
            f"Hasta: {last.strftime('%d/%m %H:%M')} | "
            f"Espacio restante: {remaining}h",
            f"📊 Scheduled: {total} videos | "
            f"From: {first.strftime('%d/%m %H:%M')} | "
            f"To: {last.strftime('%d/%m %H:%M')} | "
            f"Remaining space: {remaining}h")


# ══════════════════════════════════════════════════════════════════════════
#  FUNCIONES PARA TRABAJAR CON TU ESTRUCTURA JSON
# ══════════════════════════════════════════════════════════════════════════

def video_esta_descargado(video: Dict[str, Any], json_path: Path) -> bool:
    """Verifica si el video está descargado."""
    if "downloaded" in video:
        return video.get("downloaded") is True
    
    carpeta_videos = VIDEOS_DIR / json_path.stem
    video_id = video.get("id", "")
    video_title = video.get("title", "")
    
    for mp4 in carpeta_videos.glob("*.mp4"):
        if video_id in mp4.stem or video_title in mp4.stem or mp4.stem == video_id:
            return True
    
    return False


def _limpiar_nombre_archivo(texto: str) -> str:
    """Misma limpieza que limpiar_nombre() de Downloader.py (debe coincidir)."""
    texto = re.sub(r'[\\/*?:"<>|]', "", texto)
    texto = re.sub(r"\s+", " ", texto).strip()
    return texto[:150]


def localizar_mp4(video: Dict[str, Any], json_path: Path) -> Optional[Path]:
    """Busca el MP4 descargado de un vídeo en Videos/<keyword>/.

    Primero reconstruye el nombre exacto que genera Downloader.py
    ("<título limpio>.mp4"), ya que el título crudo puede llevar
    caracteres (?, ", espacios finales...) que no están en el nombre de
    archivo. Si no, prueba por ID y por título, aceptando una coincidencia
    parcial solo si es única (para no subir el vídeo equivocado). También
    encuentra los MP4 antiguos que llevaban prefijo de etiqueta.
    """
    carpeta = VIDEOS_DIR / json_path.stem
    if not carpeta.is_dir():
        return None
    archivos = list(carpeta.glob("*.mp4"))
    if not archivos:
        return None

    video_id = str(video.get("id", ""))
    titulo = _limpiar_nombre_archivo(video.get("title") or "")

    # Nombre actual (título vacío → ID) y el antiguo (título vacío → "")
    esperados = []
    for t in (titulo or video_id, titulo):
        esperados.append(t)

    por_stem = {unicodedata.normalize("NFC", " ".join(mp4.stem.split())): mp4 for mp4 in archivos}
    for nombre in esperados:
        nombre = unicodedata.normalize("NFC", " ".join(nombre.split()))
        if nombre and nombre in por_stem:
            return por_stem[nombre]

    if video_id:
        por_id = [mp4 for mp4 in archivos if video_id in mp4.stem]
        if len(por_id) == 1:
            return por_id[0]

    if titulo:
        titulo_n = unicodedata.normalize("NFC", titulo)
        parciales = [mp4 for stem, mp4 in por_stem.items() if titulo_n in stem]
        if len(parciales) == 1:
            return parciales[0]

    return None


def video_ya_subido(video: Dict[str, Any]) -> bool:
    """Verifica si el video ya fue subido."""
    if "uploaded" in video:
        return video.get("uploaded") is True
    
    if video.get("youtube_url"):
        return True
    
    return False


def video_esta_aprobado(video: Dict[str, Any]) -> bool:
    """Verifica si el video está aprobado."""
    return video.get("status") == "approved"


def obtener_titulo_video(video: Dict[str, Any]) -> str:
    """Obtiene el título del video, con fallback al ID."""
    titulo = video.get("title", "")
    if not titulo or titulo.strip() == "":
        titulo = video.get("id", tr("video_sin_titulo", "untitled_video"))
    return titulo[:100]


def obtener_descripcion_video(video: Dict[str, Any]) -> str:
    """Obtiene la descripción del video."""
    desc = video.get("description", "")
    if not desc:
        desc = video.get("title", "")
    return desc


def guardar_video_actualizado(json_path: Path, data: Any, video_actualizado: Dict[str, Any]):
    """Guarda el video actualizado en el JSON manteniendo la estructura original.

    `data` puede ser una lista plana de vídeos (formato real de Data/*.json)
    o un diccionario con clave "videos" — se detecta y se respeta la
    estructura original al reescribir el archivo.
    """
    videos_list = data if isinstance(data, list) else data.setdefault("videos", [])

    for i, video in enumerate(videos_list):
        if video.get("id") == video_actualizado.get("id"):
            videos_list[i] = video_actualizado
            break

    with open(json_path, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def limpiar_carpetas_vacias():
    """Elimina carpetas vacías en Videos/"""
    eliminadas = 0
    for carpeta in VIDEOS_DIR.iterdir():
        if carpeta.is_dir():
            try:
                if not any(carpeta.iterdir()):
                    carpeta.rmdir()
                    eliminadas += 1
                    log.info(tr(f"🗑️ Carpeta vacía eliminada: {carpeta}",
                                f"🗑️ Empty folder removed: {carpeta}"))
            except Exception as e:
                log.warning(tr(f"⚠️ No se pudo eliminar {carpeta}: {e}",
                               f"⚠️ Could not remove {carpeta}: {e}"))
    if eliminadas > 0:
        log.info(tr(f"🗑️ {eliminadas} carpetas vacías eliminadas",
                    f"🗑️ {eliminadas} empty folders removed"))
    return eliminadas


# ══════════════════════════════════════════════════════════════════════════
#  DETECTAR CHROME REAL INSTALADO
# ══════════════════════════════════════════════════════════════════════════

def find_chrome() -> str | None:
    system = platform.system()

    if system == "Windows":
        candidates = [
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
            str(Path.home() / r"AppData\Local\Google\Chrome\Application\chrome.exe"),
        ]
    elif system == "Darwin":
        candidates = [
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            "/Applications/Chromium.app/Contents/MacOS/Chromium",
        ]
    else:
        candidates = [
            "/usr/bin/google-chrome",
            "/usr/bin/google-chrome-stable",
            "/usr/bin/chromium-browser",
            "/usr/bin/chromium",
            "/snap/bin/chromium",
        ]

    for c in candidates:
        if Path(c).exists():
            log.info(tr(f"Chrome encontrado: {c}", f"Chrome found: {c}"))
            return c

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


# ══════════════════════════════════════════════════════════════════════════
#  GESTIÓN DE COOKIES
# ══════════════════════════════════════════════════════════════════════════

def save_cookies(context: BrowserContext) -> int:
    cookies = context.cookies()
    valid_cookies = [
        c for c in cookies
        if any(d in c.get("domain", "") for d in
               (".youtube.com", "youtube.com", ".google.com", "accounts.google.com"))
    ]
    valid_cookies.sort(key=lambda c: (c.get("domain", ""), c.get("path", ""),
                                      c.get("name", "")))
    COOKIES_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(COOKIES_FILE, "w", encoding="utf-8") as f:
        json.dump(valid_cookies, f, indent=2, ensure_ascii=False)
    try:
        os.chmod(COOKIES_FILE, 0o600)
    except OSError:
        pass
    return len(valid_cookies)


def load_cookies(context: BrowserContext) -> bool:
    if not COOKIES_FILE.exists():
        log.warning(tr("⚠️ No existe archivo de cookies", "⚠️ Cookies file does not exist"))
        return False
    try:
        with open(COOKIES_FILE, encoding="utf-8") as f:
            cookies = json.load(f)
        if not cookies:
            log.warning(tr("⚠️ Archivo de cookies vacío", "⚠️ Cookies file is empty"))
            return False
        
        # Filtrar solo cookies importantes de YouTube
        important_domains = ['.youtube.com', 'youtube.com', '.google.com', 'accounts.google.com']
        valid_cookies = []
        for cookie in cookies:
            domain = cookie.get('domain', '')
            for important in important_domains:
                if important in domain:
                    valid_cookies.append(cookie)
                    break
        
        if not valid_cookies:
            log.warning(tr("⚠️ No hay cookies válidas para YouTube", "⚠️ No valid YouTube cookies"))
            return False
        
        log.info(tr(f"🍪 Cargando {len(valid_cookies)} cookies de YouTube/Google",
                    f"🍪 Loading {len(valid_cookies)} YouTube/Google cookies"))
        context.add_cookies(valid_cookies)
        
        # Verificar que las cookies se cargaron
        all_cookies = context.cookies()
        log.info(tr(f"🍪 Total cookies en contexto: {len(all_cookies)}",
                    f"🍪 Total cookies in context: {len(all_cookies)}"))
        
        return True
    except Exception as e:
        log.warning(tr(f"No se pudieron cargar las cookies: {e}",
                       f"Could not load cookies: {e}"))
        return False


# ══════════════════════════════════════════════════════════════════════════
#  LOGIN — Chrome real vía CDP
# ══════════════════════════════════════════════════════════════════════════

def do_login():
    """
    Login con Chrome/Chromium real vía CDP.

    Con pantalla visible abre el navegador y espera ENTER. En servidores sin
    pantalla arranca Xvfb si está disponible (o Chromium headless) y levanta
    una página web local para controlar el navegador desde otro dispositivo.
    """
    chrome_path = find_chrome()
    if not chrome_path:
        print(tr("\n  ✗ No se encontró Chrome/Chromium instalado en el sistema.",
                 "\n  ✗ Chrome/Chromium is not installed on the system."))
        print(tr("    Instala Google Chrome/Chromium o ejecuta:",
                 "    Install Google Chrome/Chromium or run:"))
        print("      python -m playwright install chromium")
        print(tr("    y vuelve a intentarlo.\n", "    and try again.\n"))
        return

    LOGIN_PROFILE.mkdir(parents=True, exist_ok=True)
    limpiar_bloqueo_perfil(LOGIN_PROFILE)

    with preparar_entorno_login() as entorno:
        print("\n" + "═" * 62)
        print(tr("  LOGIN — YouTube (con tu Chrome real)", "  LOGIN — YouTube (with your real Chrome)"))
        print("═" * 62)
        print(tr(f"  Chrome:  {chrome_path}", f"  Chrome:   {chrome_path}"))
        print(tr(f"  Perfil:  {LOGIN_PROFILE}", f"  Profile:  {LOGIN_PROFILE}"))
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
            print(tr("  2. Inicia sesión con tu cuenta de Google/YouTube con normalidad.",
                     "  2. Sign in with your Google/YouTube account normally."))
            print(tr("  3. Cuando veas tu canal en YouTube Studio, vuelve aquí y pulsa ENTER.",
                     "  3. When you see your channel in YouTube Studio, come back here and press ENTER."))
        print("═" * 62 + "\n", flush=True)

        chrome_args = [
            chrome_path,
            f"--remote-debugging-port={CDP_PORT}",
            f"--user-data-dir={LOGIN_PROFILE}",
            "--no-first-run",
            "--no-default-browser-check",
        ]
        if entorno["headless"]:
            chrome_args.extend(["--headless=new", "--disable-gpu", "--window-size=1366,768"])
        chrome_args.append(STUDIO_URL)
        if Path("/.dockerenv").exists() or os.environ.get("CHROME_NO_SANDBOX") == "1":
            chrome_args.extend(["--no-sandbox", "--disable-dev-shm-usage"])

        log.info(tr("Lanzando Chrome real...", "Launching real Chrome..."))
        proc = subprocess.Popen(chrome_args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        try:
            if not esperar_cdp(CDP_PORT, proc, timeout=30):
                log.error(tr("Chrome no levantó el puerto de depuración.",
                             "Chrome did not open the debugging port."))
                print(tr("  Comprueba que Chrome/Chromium puede ejecutarse en este equipo.",
                         "  Check that Chrome/Chromium can run on this machine."))
                return
            log.info(tr(f"Chrome CDP listo en puerto {CDP_PORT}",
                        f"Chrome CDP ready on port {CDP_PORT}"))

            if entorno["usar_web"]:
                n = ejecutar_login_web(CDP_PORT, "YouTube", save_cookies)
            else:
                try:
                    input(tr("  Pulsa ENTER cuando hayas iniciado sesión en YouTube... ",
                             "  Press ENTER once you have signed in to YouTube... "))
                except EOFError:
                    print(tr("\n  Entrada cerrada; no se puede esperar el login en modo con pantalla.",
                             "\n  Input closed; cannot wait for login in headed mode."))
                    return
                log.info(tr("Conectando a Chrome para extraer las cookies...",
                            "Connecting to Chrome to extract cookies..."))
                n = guardar_cookies_via_cdp(CDP_PORT, save_cookies)

            if n is None:
                log.error(tr("No se pudieron extraer las cookies de YouTube.",
                             "Could not extract YouTube cookies."))
                print(tr("  Comprueba que Chrome/Chromium puede ejecutarse y vuelve a intentarlo.",
                         "  Check that Chrome/Chromium can run and try again."))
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

        print()
        if n > 0:
            print(tr(f"  ✓ {n} cookies guardadas → {COOKIES_FILE.name}",
                     f"  ✓ {n} cookies saved → {COOKIES_FILE.name}"))
            print(tr("    Ya puedes ejecutar el uploader normalmente:",
                     "    You can now run the uploader normally:"))
            print("    python subir_youtube.py\n")
        else:
            print(tr("  ⚠ No se detectaron cookies de google.com/youtube.com.\n",
                     "  ⚠ No google.com/youtube.com cookies were detected.\n"))


# ══════════════════════════════════════════════════════════════════════════
#  NAVEGADOR DE PRODUCCIÓN
# ══════════════════════════════════════════════════════════════════════════

def launch_context(playwright, headless: bool = True):
    browser = playwright.chromium.launch(
        headless=headless,
        args=[
            "--no-sandbox",
            "--disable-setuid-sandbox",
            "--disable-dev-shm-usage",
            "--disable-gpu",
            "--window-size=1920,1080",
        ],
    )
    context = browser.new_context(
        viewport={"width": 1920, "height": 1080},
        locale=locale_sistema(),
        timezone_id=zona_horaria_sistema(),
        user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    )
    context.set_default_timeout(DEFAULT_TIMEOUT)
    
    # Cargar cookies
    cookies_loaded = load_cookies(context)
    if cookies_loaded:
        log.info(tr("🍪 Cookies cargadas correctamente", "🍪 Cookies loaded successfully"))
    else:
        log.warning(tr("⚠️ No se pudieron cargar cookies", "⚠️ Could not load cookies"))
    
    return browser, context


def check_session(context: BrowserContext) -> bool:
    """Verifica si hay sesión activa en YouTube Studio."""
    page = context.new_page()
    try:
        log.info(tr("🔍 Verificando sesión en YouTube Studio...",
                    "🔍 Checking session in YouTube Studio..."))
        
        # Ir a YouTube Studio
        page.goto(STUDIO_URL, wait_until="domcontentloaded", timeout=30_000)
        
        # Esperar un poco para que cargue
        time.sleep(5)
        
        # Guardar screenshot para depuración (solo en debug)
        if log.level <= logging.DEBUG:
            try:
                screenshot_path = LOGS_DIR / f"session_check_{datetime.now().strftime('%H%M%S')}.png"
                page.screenshot(path=str(screenshot_path))
                log.debug(f"📸 Screenshot guardado: {screenshot_path}")
            except:
                pass
        
        # Verificar si hay elementos de login (botón de inicio de sesión)
        try:
            # Buscar botón de login de Google
            login_btn = page.locator('a[href*="accounts.google.com/signin"]').first
            if login_btn.count() > 0 and login_btn.is_visible():
                log.error(tr("❌ Se detectó botón de login - sesión NO activa",
                             "❌ Login button detected - session NOT active"))
                return False
        except:
            pass
        
        # Verificar si hay elemento de crear video (indica sesión activa)
        try:
            create_btn = page.get_by_role("button", name=re.compile("Create|Crear", re.I)).first
            if create_btn.count() > 0 and create_btn.is_visible():
                log.info(tr("✅ Sesión activa confirmada (botón 'Crear' visible)",
                            "✅ Active session confirmed ('Create' button visible)"))
                return True
        except:
            pass
        
        # Verificar si hay avatar del usuario
        try:
            avatar = page.locator('#avatar-container, ytcp-avatar, #channel-avatar').first
            if avatar.count() > 0 and avatar.is_visible():
                log.info(tr("✅ Sesión activa (avatar visible)", "✅ Active session (avatar visible)"))
                return True
        except:
            pass
        
        # Verificar el título de la página (si es YouTube Studio)
        try:
            title = page.title()
            if "YouTube Studio" in title:
                log.info(tr("✅ Sesión activa (título de página: YouTube Studio)",
                            "✅ Active session (page title: YouTube Studio)"))
                return True
        except:
            pass
        
        # Verificar si hay elementos del panel de control
        try:
            dashboard = page.locator('#dashboard, .dashboard-container, ytcp-dashboard').first
            if dashboard.count() > 0 and dashboard.is_visible():
                log.info(tr("✅ Sesión activa (dashboard visible)",
                            "✅ Active session (dashboard visible)"))
                return True
        except:
            pass
        
        # Último intento: esperar a que aparezca algún elemento característico
        try:
            page.wait_for_selector('ytcp-button[aria-label*="Crear"], ytcp-button[aria-label*="Create"]', timeout=10_000)
            log.info(tr("✅ Sesión activa (botón Crear encontrado por selector)",
                        "✅ Active session ('Create' button found by selector)"))
            return True
        except:
            pass
        
        log.error(tr("❌ No se detectaron indicadores de sesión activa",
                     "❌ No active session indicators detected"))
        return False
        
    except Exception as e:
        log.error(tr(f"❌ Error verificando sesión: {e}",
                     f"❌ Error checking session: {e}"))
        return False
    finally:
        page.close()


# ══════════════════════════════════════════════════════════════════════════
#  SUBIDA Y PROGRAMACIÓN AUTOMÁTICA
# ══════════════════════════════════════════════════════════════════════════

class UploadError(Exception):
    pass


def _click_button(page: Page, *names: str, timeout: int = DEFAULT_TIMEOUT):
    """Click en un botón buscándolo por texto, probando varias variantes."""
    pattern = re.compile("|".join(re.escape(n) for n in names), re.I)
    
    for attempt in range(3):
        try:
            for name in names:
                btn = page.locator(f'button:has-text("{name}"), ytcp-button button:has-text("{name}")').first
                if btn.count() > 0:
                    btn.wait_for(state="visible", timeout=timeout)
                    is_disabled = btn.get_attribute("disabled") or btn.get_attribute("aria-disabled") == "true"
                    if not is_disabled:
                        btn.click()
                        log.debug(tr(f"✅ Click en botón: {name}", f"✅ Clicked button: {name}"))
                        return
            
            for name in names:
                btn = page.locator(f'ytcp-button:has-text("{name}")').first
                if btn.count() > 0:
                    btn.wait_for(state="visible", timeout=timeout)
                    inner_btn = btn.locator('button').first
                    if inner_btn.count() > 0:
                        is_disabled = inner_btn.get_attribute("disabled") or inner_btn.get_attribute("aria-disabled") == "true"
                        if not is_disabled:
                            inner_btn.click()
                            log.debug(tr(f"✅ Click en ytcp-button: {name}",
                                         f"✅ Clicked ytcp-button: {name}"))
                            return
            
            btn = page.locator('#next-button, #save-button, #publish-button, #schedule-button, #done-button').first
            if btn.count() > 0:
                btn.wait_for(state="visible", timeout=timeout)
                inner_btn = btn.locator('button').first
                if inner_btn.count() > 0:
                    is_disabled = inner_btn.get_attribute("disabled") or inner_btn.get_attribute("aria-disabled") == "true"
                    if not is_disabled:
                        inner_btn.click()
                        log.debug(tr("✅ Click en botón por ID", "✅ Clicked button by ID"))
                        return
            
            for name in names:
                btn = page.locator(f'[aria-label="{name}"], [aria-label*="{name}"]').first
                if btn.count() > 0:
                    btn.wait_for(state="visible", timeout=timeout)
                    btn.click()
                    log.debug(tr(f"✅ Click en botón por aria-label: {name}",
                                 f"✅ Clicked button by aria-label: {name}"))
                    return
            
            btn = page.get_by_role("button", name=pattern).first
            if btn.count() > 0:
                btn.wait_for(state="visible", timeout=timeout)
                btn.click()
                log.debug(tr("✅ Click en botón por role", "✅ Clicked button by role"))
                return
            
            time.sleep(2)
            
        except Exception as e:
            if attempt == 2:
                try:
                    page.evaluate(f"""
                        () => {{
                            const buttons = document.querySelectorAll('button, ytcp-button, [role="button"]');
                            for (const btn of buttons) {{
                                const text = btn.textContent || btn.innerText || '';
                                const names = {list(names)};
                                if (names.some(name => text.includes(name))) {{
                                    if (!btn.disabled && btn.getAttribute('aria-disabled') !== 'true') {{
                                        btn.click();
                                        return true;
                                    }}
                                }}
                            }}
                            return false;
                        }}
                    """)
                    log.debug(tr("✅ Click en botón por JavaScript",
                                 "✅ Clicked button via JavaScript"))
                    return
                except:
                    raise
            time.sleep(2)


def _fill_rich_textbox(page: Page, index: int, text: str):
    box = page.locator("#textbox").nth(index)
    box.wait_for(state="visible")
    box.click()
    page.keyboard.press("Control+A")
    page.keyboard.press("Backspace")
    box.type(text, delay=8)


def set_schedule_datetime(page: Page, scheduled_time: datetime, debug: bool = False):
    """Configura la fecha y hora de publicación en YouTube Studio."""
    log.info(tr(f"⏰ Configurando programación para: {scheduled_time.strftime('%Y-%m-%d %H:%M')}",
                f"⏰ Configuring schedule for: {scheduled_time.strftime('%Y-%m-%d %H:%M')}"))
    
    try:
        try:
            second_container = page.locator('#second-container').first
            if second_container.count() > 0:
                second_container.wait_for(state="visible", timeout=5_000)
                log.info(tr("✅ Sección 'Programar' visible", "✅ 'Schedule' section visible"))
        except:
            pass
        
        time.sleep(1)
        
        # CONFIGURAR FECHA
        log.info(tr("📅 Configurando fecha...", "📅 Configuring date..."))
        
        try:
            date_trigger = page.locator('ytcp-text-dropdown-trigger#datepicker-trigger').first
            if date_trigger.count() > 0:
                date_trigger.wait_for(state="visible", timeout=5_000)
                date_trigger.click()
                log.info(tr("✅ Datepicker trigger clickeado", "✅ Datepicker trigger clicked"))
                time.sleep(1.5)
            else:
                date_trigger = page.locator('.dropdown-trigger-text:has-text("ago"), .dropdown-trigger-text:has-text("Aug")').first
                if date_trigger.count() > 0:
                    date_trigger.click()
                    log.info(tr("✅ Datepicker trigger clickeado (fallback)",
                                "✅ Datepicker trigger clicked (fallback)"))
                    time.sleep(1.5)
        except Exception as e:
            log.warning(tr(f"No se encontró el trigger de fecha: {e}",
                           f"Date trigger not found: {e}"))
        
        target_day = scheduled_time.day
        
        try:
            day_selector = f'.calendar-day:has-text("{target_day}")'
            day_element = page.locator(day_selector).first
            
            if day_element.count() > 0:
                day_element.wait_for(state="visible", timeout=5_000)
                day_element.click()
                log.info(tr(f"✅ Día seleccionado: {target_day}",
                            f"✅ Day selected: {target_day}"))
            else:
                log.info(tr("🔄 Día no visible, navegando en el calendario...",
                            "🔄 Day not visible, navigating the calendar..."))
                for _ in range(5):
                    try:
                        day_element = page.locator(f'.calendar-day:has-text("{target_day}")').first
                        if day_element.count() > 0:
                            day_element.click()
                            log.info(tr(f"✅ Día seleccionado después de navegar: {target_day}",
                                        f"✅ Day selected after navigating: {target_day}"))
                            break
                    except:
                        pass
                    
                    try:
                        next_btn = page.locator('#next-month').first
                        if next_btn.count() > 0:
                            next_btn.click()
                            time.sleep(0.5)
                            log.info(tr("🔄 Navegando al mes siguiente",
                                        "🔄 Navigating to the next month"))
                    except:
                        pass
        except Exception as e:
            log.warning(tr(f"Error seleccionando día: {e}",
                           f"Error selecting day: {e}"))
        
        time.sleep(1)
        
        try:
            page.keyboard.press("Enter")
        except:
            pass
        
        time.sleep(1)
        
        # CONFIGURAR HORA
        log.info(tr("⏰ Configurando hora...", "⏰ Configuring time..."))
        
        time_container = page.locator('ytcp-form-input-container#time-of-day-container').first
        
        if time_container.count() > 0:
            log.info(tr("✅ Contenedor de hora encontrado",
                        "✅ Time container found"))
            time_container.wait_for(state="visible", timeout=5_000)
            
            time_input = time_container.locator('tp-yt-paper-input#textbox input').first
            
            if time_input.count() > 0:
                time_input.wait_for(state="visible", timeout=5_000)
                time_input.click()
                time.sleep(0.5)
                
                target_hour = scheduled_time.hour
                target_minute = scheduled_time.minute
                
                rounded_minute = ((target_minute + 7) // 15) * 15
                if rounded_minute == 60:
                    rounded_minute = 0
                    target_hour = (target_hour + 1) % 24
                
                time_str = f"{target_hour}:{rounded_minute:02d}"
                log.info(tr(f"⏰ Buscando hora: {time_str}",
                            f"⏰ Looking for time: {time_str}"))
                
                try:
                    time_item = page.locator(f'tp-yt-paper-item:has-text("{time_str}")').first
                    if time_item.count() > 0:
                        time_item.wait_for(state="visible", timeout=3_000)
                        time_item.click()
                        log.info(tr(f"✅ Hora seleccionada del menú: {time_str}",
                                    f"✅ Time selected from menu: {time_str}"))
                    else:
                        log.info(tr(f"🔄 Escribiendo hora directamente: {time_str}",
                                    f"🔄 Typing time directly: {time_str}"))
                        time_input.fill(time_str)
                        page.keyboard.press("Enter")
                        log.info(tr(f"✅ Hora escrita: {time_str}",
                                    f"✅ Time typed: {time_str}"))
                except Exception as e:
                    log.warning(tr(f"Error seleccionando hora del menú: {e}",
                                   f"Error selecting time from menu: {e}"))
                    try:
                        time_input.fill(time_str)
                        page.keyboard.press("Enter")
                        log.info(tr(f"✅ Hora escrita (fallback): {time_str}",
                                    f"✅ Time typed (fallback): {time_str}"))
                    except:
                        pass
            else:
                log.warning(tr("⚠️ No se encontró el input de hora",
                               "⚠️ Time input not found"))
        else:
            log.info(tr("🔄 Buscando input de hora por otros selectores...",
                        "🔄 Looking for time input with other selectors..."))
            
            time_selectors = [
                'ytcp-form-input-container input',
                'input[placeholder*="Hora" i]',
                'input[placeholder*="Time" i]',
                'input[aria-label*="Hora" i]',
                'input[aria-label*="Time" i]',
                'input[type="time"]'
            ]
            
            time_input = None
            for selector in time_selectors:
                try:
                    time_input = page.locator(selector).first
                    if time_input.count() > 0:
                        time_input.wait_for(state="visible", timeout=2_000)
                        break
                except:
                    continue
            
            if time_input and time_input.count() > 0:
                time_input.click()
                time.sleep(0.5)
                time_str = scheduled_time.strftime("%H:%M")
                time_input.fill(time_str)
                page.keyboard.press("Enter")
                log.info(tr(f"✅ Hora configurada (fallback): {time_str}",
                            f"✅ Time configured (fallback): {time_str}"))
            else:
                log.info(tr("🔄 Usando JavaScript para configurar la hora...",
                            "🔄 Using JavaScript to set the time..."))
                try:
                    page.evaluate(f"""
                        () => {{
                            const inputs = document.querySelectorAll('input[type="time"], input[placeholder*="Hora"], input[placeholder*="Time"]');
                            for (const input of inputs) {{
                                if (input.offsetParent !== null) {{
                                    input.value = '{scheduled_time.strftime("%H:%M")}';
                                    input.dispatchEvent(new Event('input', {{ bubbles: true }}));
                                    input.dispatchEvent(new Event('change', {{ bubbles: true }}));
                                    return true;
                                }}
                            }}
                            return false;
                        }}
                    """)
                    log.info(tr(f"✅ Hora configurada por JavaScript: {scheduled_time.strftime('%H:%M')}",
                                f"✅ Time configured via JavaScript: {scheduled_time.strftime('%H:%M')}"))
                except Exception as e:
                    log.warning(tr(f"No se pudo configurar la hora: {e}",
                                   f"Could not configure the time: {e}"))
        
        time.sleep(2)
        
        scheduled_indicators = [
            "Programado para",
            "Scheduled for",
            "Programado",
            "Vídeo programado",
            "Hasta que se publique"
        ]
        
        found_indicator = False
        for indicator in scheduled_indicators:
            try:
                if page.get_by_text(re.compile(indicator, re.I)).count() > 0:
                    found_indicator = True
                    log.info(tr(f"✅ Confirmación encontrada: '{indicator}'",
                                f"✅ Confirmation found: '{indicator}'"))
                    break
            except:
                continue
        
        if found_indicator:
            log.info(tr(f"✅ Programación configurada correctamente: {scheduled_time.strftime('%Y-%m-%d %H:%M')}",
                        f"✅ Schedule configured successfully: {scheduled_time.strftime('%Y-%m-%d %H:%M')}"))
        else:
            log.info(tr("✅ Programación configurada (verificación visual no disponible)",
                        "✅ Schedule configured (visual verification not available)"))
        
        return True
        
    except Exception as e:
        log.error(tr(f"Error configurando programación: {e}",
                     f"Error configuring schedule: {e}"))
        if debug:
            try:
                screenshot_path = LOGS_DIR / f"schedule_error_{datetime.now().strftime('%H%M%S')}.png"
                page.screenshot(path=str(screenshot_path))
                log.info(tr(f"📸 Screenshot guardado: {screenshot_path}",
                            f"📸 Screenshot saved: {screenshot_path}"))
            except:
                pass
        return False


def upload_video_with_schedule(page: Page, video: dict, video_path: Path, 
                               scheduled_time: datetime, debug: bool = False) -> str:
    """Sube un video a YouTube Studio y lo programa para una fecha/hora específica."""
    titulo = obtener_titulo_video(video)
    descripcion = obtener_descripcion_video(video)
    
    try:
        page.goto(STUDIO_URL, wait_until="domcontentloaded")
        time.sleep(3)

        _click_button(page, "Create", "Crear")
        time.sleep(1)
        page.get_by_role(
            "menuitem", name=re.compile("Upload videos|Subir v[ií]deos", re.I)
        ).click()
        time.sleep(2)

        file_input = page.locator('input[type="file"]')
        file_input.set_input_files(str(video_path))
        log.info(tr("📤 Archivo seleccionado, esperando procesamiento...",
                    "📤 File selected, waiting for processing..."))
        time.sleep(5)

        page.locator("#textbox").first.wait_for(state="visible", timeout=120_000)
        log.info(tr("✅ Formulario de detalles cargado", "✅ Details form loaded"))
        time.sleep(3)

        _fill_rich_textbox(page, 0, titulo)
        if descripcion:
            _fill_rich_textbox(page, 1, descripcion)
        log.info(tr(f"📝 Título: {titulo[:50]}...", f"📝 Title: {titulo[:50]}..."))

        target = "VIDEO_MADE_FOR_KIDS_NOT_MFK"
        if video.get("made_for_kids"):
            target = "VIDEO_MADE_FOR_KIDS_MFK"
        page.locator(f'tp-yt-paper-radio-button[name="{target}"]').click()
        log.info(tr("👶 Contenido infantil: NO", "👶 Made for kids: NO"))
        time.sleep(1)

        log.info(tr("⏳ Paso 1/3: Elementos del vídeo...",
                    "⏳ Step 1/3: Video elements..."))
        _click_button(page, "Siguiente", "Next", timeout=30_000)
        time.sleep(3)

        log.info(tr("⏳ Paso 2/3: Comprobaciones...", "⏳ Step 2/3: Checks..."))
        _click_button(page, "Siguiente", "Next", timeout=30_000)
        time.sleep(3)

        log.info(tr("⏳ Navegando a Visibilidad usando el stepper...",
                    "⏳ Navigating to Visibility using the stepper..."))
        
        try:
            page.locator('ytcp-stepper, .step-and-separator').first.wait_for(
                state="visible", timeout=15_000
            )
            log.info(tr("✅ Stepper visible", "✅ Stepper visible"))
        except PWTimeout:
            log.warning(tr("⚠️ No se encontró el stepper, intentando con 'Siguiente'...",
                           "⚠️ Stepper not found, trying 'Next'..."))
            _click_button(page, "Siguiente", "Next", timeout=30_000)
            time.sleep(3)
        
        visibility_btn_found = False
        
        try:
            visibility_btn = page.locator('button[test-id="REVIEW"], button[id*="step-badge-3"]').first
            if visibility_btn.count() > 0:
                visibility_btn.wait_for(state="visible", timeout=5_000)
                visibility_btn.click()
                visibility_btn_found = True
                log.info(tr("✅ Click en botón 'Visibilidad' por test-id",
                            "✅ Clicked 'Visibility' button by test-id"))
        except:
            pass
        
        if not visibility_btn_found:
            try:
                visibility_btn = page.locator('.step-title:has-text("Visibilidad"), .step-title:has-text("Visibility")').first
                if visibility_btn.count() > 0:
                    parent_btn = visibility_btn.locator('xpath=ancestor::button')
                    if parent_btn.count() > 0:
                        parent_btn.click()
                        visibility_btn_found = True
                        log.info(tr("✅ Click en botón 'Visibilidad' por título",
                                    "✅ Clicked 'Visibility' button by title"))
            except:
                pass
        
        if not visibility_btn_found:
            try:
                visibility_btn = page.locator('button:has-text("Visibilidad"), button:has-text("Visibility")').first
                if visibility_btn.count() > 0:
                    visibility_btn.click()
                    visibility_btn_found = True
                    log.info(tr("✅ Click en botón 'Visibilidad' por texto",
                                "✅ Clicked 'Visibility' button by text"))
            except:
                pass
        
        if not visibility_btn_found:
            log.warning(tr("⚠️ No se encontró el botón 'Visibilidad', usando 'Siguiente'...",
                           "⚠️ 'Visibility' button not found, using 'Next'..."))
            _click_button(page, "Siguiente", "Next", timeout=30_000)
            time.sleep(3)
        
        log.info(tr("⏳ Esperando que cargue la widget de visibilidad...",
                    "⏳ Waiting for the visibility widget to load..."))
        time.sleep(3)
        
        try:
            page.locator('#visibility-container, ytcp-video-visibility-select').first.wait_for(
                state="visible", timeout=20_000
            )
            log.info(tr("✅ Widget de visibilidad cargada",
                        "✅ Visibility widget loaded"))
        except PWTimeout:
            log.warning(tr("⚠️ No se encontró el contenedor de visibilidad",
                           "⚠️ Visibility container not found"))
        
        time.sleep(2)

        log.info(tr(f"📅 Configurando publicación para: {scheduled_time.strftime('%Y-%m-%d %H:%M UTC')}",
                    f"📅 Configuring publication for: {scheduled_time.strftime('%Y-%m-%d %H:%M UTC')}"))
        
        schedule_found = False
        
        for option in ["Programado", "Schedule", "Programar"]:
            try:
                radio = page.locator(f'tp-yt-paper-radio-button:has-text("{option}")').first
                if radio.count() > 0:
                    radio.wait_for(state="visible", timeout=5_000)
                    radio.click()
                    schedule_found = True
                    log.info(tr(f"✅ Seleccionado: {option}", f"✅ Selected: {option}"))
                    break
            except:
                pass
        
        if not schedule_found:
            try:
                second_container = page.locator('#second-container').first
                if second_container.count() > 0:
                    second_container.wait_for(state="visible", timeout=5_000)
                    expand_btn = second_container.locator('ytcp-icon-button[id*="expand"]').first
                    if expand_btn.count() > 0 and expand_btn.is_visible():
                        expand_btn.click()
                        time.sleep(1)
                    schedule_found = True
                    log.info(tr("✅ Sección 'Programar' expandida",
                                "✅ 'Schedule' section expanded"))
            except:
                pass
        
        if not schedule_found:
            log.warning(tr("⚠️ No se encontró 'Programado', intentando con 'Privado'...",
                           "⚠️ 'Schedule' not found, trying 'Private'..."))
            try:
                page.locator('tp-yt-paper-radio-button:has-text("Privado"), tp-yt-paper-radio-button:has-text("Private")').first.click()
                time.sleep(2)
                for option in ["Programado", "Schedule", "Programar"]:
                    try:
                        radio = page.locator(f'tp-yt-paper-radio-button:has-text("{option}")').first
                        if radio.count() > 0:
                            radio.click()
                            schedule_found = True
                            log.info(tr(f"✅ Seleccionado: {option} (después de Privado)",
                                        f"✅ Selected: {option} (after Private)"))
                            break
                    except:
                        pass
            except:
                pass
        
        time.sleep(2)
        
        if schedule_found:
            log.info(tr("⏰ Configurando fecha y hora...",
                        "⏰ Configuring date and time..."))
            try:
                page.locator('ytcp-datetime-picker, ytcp-visibility-scheduler').first.wait_for(
                    state="visible", timeout=10_000
                )
                set_schedule_datetime(page, scheduled_time, debug)
            except Exception as e:
                log.warning(tr(f"⚠️ Error configurando fecha/hora: {e}",
                               f"⚠️ Error configuring date/time: {e}"))
        else:
            log.warning(tr("⚠️ No se pudo seleccionar 'Programado', el video se publicará como 'Privado'",
                           "⚠️ Could not select 'Schedule', the video will be published as 'Private'"))
            try:
                page.locator('tp-yt-paper-radio-button:has-text("Privado"), tp-yt-paper-radio-button:has-text("Private")').first.click()
            except:
                pass

        log.info(tr("⏳ Publicando/Programando video...",
                    "⏳ Publishing/Scheduling video..."))
        _click_button(page, "Siguiente", "Next", timeout=30_000)
        time.sleep(3)

        if schedule_found:
            log.info(tr("📤 Programando video...", "📤 Scheduling video..."))
            try:
                done_btn = page.locator('#done-button').first
                if done_btn.count() > 0:
                    done_btn.wait_for(state="visible", timeout=10_000)
                    done_btn.click()
                    log.info(tr("✅ Click en botón 'Programar' por ID (#done-button)",
                                "✅ Clicked 'Schedule' button by ID (#done-button)"))
                else:
                    done_btn = page.locator('ytcp-button:has-text("Programar"), ytcp-button:has-text("Schedule")').first
                    if done_btn.count() > 0:
                        done_btn.wait_for(state="visible", timeout=10_000)
                        inner_btn = done_btn.locator('button').first
                        if inner_btn.count() > 0:
                            inner_btn.click()
                        else:
                            done_btn.click()
                        log.info(tr("✅ Click en botón 'Programar' por texto",
                                    "✅ Clicked 'Schedule' button by text"))
                    else:
                        raise Exception(tr("No se encontró botón 'Programar'",
                                           "Could not find 'Schedule' button"))
            except Exception as e:
                log.warning(tr(f"⚠️ Error con botón 'Programar': {e}, intentando fallback...",
                               f"⚠️ Error with 'Schedule' button: {e}, trying fallback..."))
                _click_button(page, "Programar", "Schedule", timeout=30_000)
        else:
            log.info(tr("📤 Publicando como privado...",
                        "📤 Publishing as private..."))
            _click_button(page, "Publicar", "Publish", "Guardar", "Save", timeout=30_000)

        log.info(tr("⏳ Esperando confirmación...", "⏳ Waiting for confirmation..."))
        time.sleep(10)

        # ============================================================
        # OBTENER URL - VERSIÓN MEJORADA PARA HEADLESS
        # ============================================================
        youtube_url = None
        
        # Intentar obtener la URL de la página
        try:
            link = page.locator("a.ytcp-video-info, span.video-url-fadeable a").first
            if link.count() > 0:
                link.wait_for(state="visible", timeout=15_000)
                youtube_url = link.get_attribute("href")
                if youtube_url:
                    log.info(tr(f"✅ URL obtenida: {youtube_url}",
                                f"✅ URL obtained: {youtube_url}"))
        except:
            pass

        # Si no se obtuvo URL, usar el ID del video
        if not youtube_url:
            video_id = video.get('id', '')
            if video_id:
                youtube_url = f"https://www.youtube.com/watch?v={video_id}"
                log.info(tr(f"🔗 URL generada con ID: {youtube_url}",
                            f"🔗 URL generated from ID: {youtube_url}"))
            else:
                # Si no hay ID, intentar extraer del HTML
                try:
                    page_text = page.content()
                    url_match = re.search(r'https?://(?:www\.)?youtube\.com/watch\?v=[a-zA-Z0-9_-]+', page_text)
                    if url_match:
                        youtube_url = url_match.group(0)
                        log.info(tr(f"✅ URL obtenida por regex: {youtube_url}",
                                    f"✅ URL obtained by regex: {youtube_url}"))
                except:
                    pass

        # Último recurso
        if not youtube_url:
            youtube_url = f"https://www.youtube.com/watch?v=VIDEO_SUBIDO_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
            log.warning(tr(f"⚠️ Usando URL temporal: {youtube_url}",
                           f"⚠️ Using temporary URL: {youtube_url}"))

        try:
            _click_button(page, "Close", "Cerrar", timeout=10_000)
        except PWTimeout:
            pass

        return youtube_url

    except UploadError:
        raise
    except Exception as e:
        if debug:
            try:
                screenshot_path = LOGS_DIR / f"upload_error_{datetime.now().strftime('%H%M%S')}.png"
                page.screenshot(path=str(screenshot_path))
                log.info(tr(f"📸 Screenshot guardado: {screenshot_path}",
                            f"📸 Screenshot saved: {screenshot_path}"))
            except:
                pass
        raise UploadError(str(e)) from e


# ══════════════════════════════════════════════════════════════════════════
#  COLA DE SUBIDAS
# ══════════════════════════════════════════════════════════════════════════

def cargar_cola():
    return sorted(DATA_DIR.glob("*.json"))


def procesar_cola(headless: bool, debug: bool, max_intentos: int, max_uploads: Optional[int] = None,
                  horizonte_dias: Optional[int] = None, max_subidas_24h: Optional[int] = None,
                  max_subidas_semana: Optional[int] = None):
    """Procesa la cola de videos con programación automática."""
    
    # Limpiar errores previos
    limpiar_errores()
    
    scheduler = UploadScheduler(SCHEDULE_FILE)
    log.info(scheduler.get_schedule_summary())

    # Con horizonte y/o tope de 24 h la ejecución es idempotente: se puede
    # lanzar al arrancar el equipo, tras cada descarga o a mano, y solo sube
    # lo necesario para cubrir los huecos libres, sin pasarse del tope diario.
    if horizonte_dias is not None:
        hoy = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        limite = hoy + timedelta(days=horizonte_dias + 1) - timedelta(seconds=1)
        libres = scheduler.huecos_libres_hasta(limite)
        log.info(tr(f"🗓️ Huecos libres hasta {limite.strftime('%d/%m %H:%M')} UTC: {libres}",
                    f"🗓️ Free slots up to {limite.strftime('%d/%m %H:%M')} UTC: {libres}"))
        max_uploads = libres if max_uploads is None else min(max_uploads, libres)
    if max_subidas_24h is not None:
        hechas = scheduler.subidas_ultimas_24h()
        restantes = max(0, max_subidas_24h - hechas)
        log.info(tr(f"📈 Subidas en las últimas 24 h: {hechas}/{max_subidas_24h}",
                    f"📈 Uploads in the last 24 h: {hechas}/{max_subidas_24h}"))
        max_uploads = restantes if max_uploads is None else min(max_uploads, restantes)
    if max_subidas_semana is not None:
        hechas_semana = scheduler.subidas_ultimos_7_dias()
        restantes_semana = max(0, max_subidas_semana - hechas_semana)
        log.info(tr(f"📈 Subidas en los últimos 7 días: {hechas_semana}/{max_subidas_semana}",
                    f"📈 Uploads in the last 7 days: {hechas_semana}/{max_subidas_semana}"))
        max_uploads = restantes_semana if max_uploads is None else min(max_uploads, restantes_semana)
    if max_uploads is not None and max_uploads <= 0:
        log.info(tr("✅ Programación cubierta (o tope de subidas alcanzado): nada que subir ahora",
                    "✅ Schedule covered (or upload limit reached): nothing to upload now"))
        return 0, 0

    cola = cargar_cola()
    if not cola:
        log.info(tr("No hay archivos JSON para procesar.",
                    "No JSON files to process."))
        return 0, 0

    videos_candidatos = []
    json_procesados = []
    for json_path in cola:
        try:
            with open(json_path, 'r', encoding='utf-8') as f:
                data = json.load(f)
            
            json_procesados.append(json_path.name)
            
            # Detectar si es lista o diccionario
            if isinstance(data, list):
                videos_list = data
            else:
                videos_list = data.get("videos", [])
            
            for video in videos_list:
                videos_candidatos.append({
                    'json_path': json_path,
                    'data': data,
                    'video': video,
                    'video_id': video.get("id", json_path.stem)
                })
        except Exception as e:
            log.error(tr(f"Error cargando {json_path}: {e}",
                         f"Error loading {json_path}: {e}"))
            notificar_error_general(str(e), tr(f"Cargando JSON: {json_path.name}",
                                               f"Loading JSON: {json_path.name}"))
    
    if not videos_candidatos:
        log.info(tr("No se encontraron videos en los archivos JSON",
                    "No videos were found in the JSON files"))
        json_str = ", ".join(json_procesados[:3])
        if len(json_procesados) > 3:
            json_str += tr(f" y {len(json_procesados)-3} más",
                           f" and {len(json_procesados)-3} more")
        notificar_sin_videos(json_str)
        # Enviar errores acumulados y salir
        enviar_todos_los_errores()
        return 0, 0
    
    # Todo vídeo aprobado entra en la cola de subida.
    log.info(tr(f"📹 Videos encontrados: {len(videos_candidatos)}",
                f"📹 Videos found: {len(videos_candidatos)}"))
    
    videos_a_subir = []
    for item in videos_candidatos:
        video = item['video']
        video_id = video.get('id', tr('desconocido', 'unknown'))
        titulo = obtener_titulo_video(video)
        
        if not video_esta_aprobado(video):
            log.debug(tr(f"⏭️ '{titulo}' - status no es 'approved'",
                         f"⏭️ '{titulo}' - status is not 'approved'"))
            continue
        
        if not video_esta_descargado(video, item['json_path']):
            log.debug(tr(f"⏭️ '{titulo}' - no está descargado",
                         f"⏭️ '{titulo}' - not downloaded"))
            continue
        
        if video_ya_subido(video):
            log.debug(tr(f"⏭️ '{titulo}' - ya está subido",
                         f"⏭️ '{titulo}' - already uploaded"))
            continue
        
        if not scheduler.can_schedule(video_id):
            log.warning(tr(f"⏭️ '{titulo}' - no se puede programar (ventana llena)",
                           f"⏭️ '{titulo}' - cannot schedule (window full)"))
            notificar_no_hay_espacio()
            continue

        # Comprobar el MP4 aquí, antes del límite por ejecución: si no, unos
        # pocos vídeos sin archivo ocupan todos los huecos y bloquean la cola
        # noche tras noche.
        video_path = localizar_mp4(video, item['json_path'])
        if video_path is None:
            log.warning(tr(f"⏭️ '{titulo}' (ID: {video_id}) - marcado como descargado pero sin MP4; "
                           f"se marca para que Downloader.py lo vuelva a bajar",
                           f"⏭️ '{titulo}' (ID: {video_id}) - marked as downloaded but no MP4; "
                           f"marked so Downloader.py downloads it again"))
            video["downloaded"] = False
            try:
                guardar_video_actualizado(item['json_path'], item['data'], video)
            except Exception as e:
                log.error(tr(f"No se pudo guardar {item['json_path'].name}: {e}",
                             f"Could not save {item['json_path'].name}: {e}"))
            continue

        item['video_path'] = video_path
        videos_a_subir.append(item)

    if max_uploads is not None and len(videos_a_subir) > max_uploads:
        log.info(tr(f"✂️ Límite de subidas por ejecución: {max_uploads} (había {len(videos_a_subir)} disponibles)",
                    f"✂️ Upload limit per run: {max_uploads} ({len(videos_a_subir)} were available)"))
        videos_a_subir = videos_a_subir[:max_uploads]

    if not videos_a_subir:
        log.info(tr("No hay videos aprobados disponibles para subir",
                    "No approved videos available to upload"))
        # Enviar errores acumulados y salir
        enviar_todos_los_errores()
        return 0, 0
    
    log.info(tr(f"📤 Videos a subir: {len(videos_a_subir)}",
                f"📤 Videos to upload: {len(videos_a_subir)}"))
    
    subidos = fallidos = 0
    espacio_liberado = 0.0
    
    with sync_playwright() as p:
        browser, context = launch_context(p, headless=headless)

        if not check_session(context):
            log.error(tr("No hay sesión activa (o las cookies caducaron). Ejecuta: python subir_youtube.py --login",
                         "No active session (or cookies expired). Run: python subir_youtube.py --login"))
            notificar_error_critico(tr("Sesión caducada - Ejecuta python subir_youtube.py --login",
                                       "Session expired - Run python subir_youtube.py --login"))
            browser.close()
            # Enviar errores acumulados y salir
            enviar_todos_los_errores()
            return 0, len(videos_a_subir)

        page = context.new_page()

        for item in videos_a_subir:
            json_path = item['json_path']
            data = item['data']
            video = item['video']
            video_id = video.get('id', tr('desconocido', 'unknown'))
            video_title = obtener_titulo_video(video)
            
            video_path = item['video_path']
            carpeta_videos = video_path.parent
            if not video_path.exists():
                # p.ej. dos vídeos con el mismo título comparten nombre de
                # archivo y el otro ya se subió (y se borró) en esta ejecución
                log.warning(tr(f"No se encontró archivo MP4 para '{video_title}' (ID: {video_id})",
                               f"No MP4 file found for '{video_title}' (ID: {video_id})"))
                video["downloaded"] = False
                try:
                    guardar_video_actualizado(json_path, data, video)
                except Exception as e:
                    log.error(tr(f"No se pudo guardar {json_path.name}: {e}",
                                 f"Could not save {json_path.name}: {e}"))
                fallidos += 1
                notificar_error(video_title, tr("Archivo MP4 no encontrado",
                                                "MP4 file not found"))
                continue
            log.info(tr(f"✅ Archivo: {video_path.name}",
                        f"✅ File: {video_path.name}"))

            try:
                scheduled_time = scheduler.get_next_available_slot()
                
                log.info(tr(f"⬆️ Subiendo y programando: '{video_title}' → {scheduled_time.strftime('%Y-%m-%d %H:%M UTC')}",
                            f"⬆️ Uploading and scheduling: '{video_title}' → {scheduled_time.strftime('%Y-%m-%d %H:%M UTC')}"))
                
                youtube_url = upload_video_with_schedule(
                    page, video, video_path, scheduled_time, debug
                )
                
                video["uploaded"] = True
                video["youtube_url"] = youtube_url
                video["upload_date"] = datetime.now(timezone.utc).isoformat()
                video["scheduled_time"] = scheduled_time.isoformat()
                video["scheduled"] = True
                
                guardar_video_actualizado(json_path, data, video)
                
                scheduler.schedule_video(
                    video_id=video_id,
                    video_title=video_title,
                    scheduled_time=scheduled_time,
                    youtube_url=youtube_url
                )
                
                subidos += 1
                log.info(tr(f"✅ Subido y programado: '{video_title}' → {scheduled_time.strftime('%Y-%m-%d %H:%M UTC')}",
                            f"✅ Uploaded and scheduled: '{video_title}' → {scheduled_time.strftime('%Y-%m-%d %H:%M UTC')}"))
                
                # 🗑️ ELIMINAR EL ARCHIVO MP4
                try:
                    if video_path and video_path.exists():
                        tamanio_mb = video_path.stat().st_size / 1024 / 1024
                        espacio_liberado += tamanio_mb
                        video_path.unlink()
                        log.info(tr(f"🗑️ Archivo eliminado: {video_path.name} ({tamanio_mb:.2f} MB liberados)",
                                    f"🗑️ File deleted: {video_path.name} ({tamanio_mb:.2f} MB freed)"))
                    else:
                        log.warning(tr(f"⚠️ No se pudo eliminar - archivo no existe: {video_path}",
                                       f"⚠️ Could not delete - file does not exist: {video_path}"))
                except Exception as e:
                    log.warning(tr(f"⚠️ Error al eliminar archivo {video_path}: {e}",
                                   f"⚠️ Error deleting file {video_path}: {e}"))
                
                # Eliminar carpeta si está vacía
                try:
                    if carpeta_videos.exists() and not any(carpeta_videos.iterdir()):
                        carpeta_videos.rmdir()
                        log.info(tr(f"🗑️ Carpeta vacía eliminada: {carpeta_videos}",
                                    f"🗑️ Empty folder removed: {carpeta_videos}"))
                except Exception as e:
                    log.warning(tr(f"⚠️ No se pudo eliminar carpeta {carpeta_videos}: {e}",
                                   f"⚠️ Could not remove folder {carpeta_videos}: {e}"))
                
                log.info(scheduler.get_schedule_summary())
                time.sleep(5)

            except Exception as e:
                log.exception(tr(f"❌ Error subiendo '{video_title}': {e}",
                                 f"❌ Error uploading '{video_title}': {e}"))
                fallidos += 1
                
                notificar_error(video_title, str(e)[:100])
                
                if "intentos" not in video:
                    video["intentos"] = 0
                video["intentos"] += 1
                video["last_error"] = str(e)

                try:
                    guardar_video_actualizado(json_path, data, video)
                except Exception as e2:
                    log.error(tr(f"No se pudo guardar el estado de fallo de '{video_title}': {e2}",
                                 f"Could not save failure status for '{video_title}': {e2}"))
                    notificar_error_general(str(e2), tr(f"Guardando estado tras fallo: {video_title}",
                                                        f"Saving status after failure: {video_title}"))

        save_cookies(context)
        browser.close()

        # Limpiar carpetas vacías
        limpiar_carpetas_vacias()

        # Resumen final
        log.info("\n" + "=" * 50)
        log.info(tr("RESUMEN FINAL DE PROGRAMACIÓN", "FINAL SCHEDULING SUMMARY"))
        log.info("=" * 50)
        log.info(scheduler.get_schedule_summary())
        log.info(tr(f"✅ Subidos: {subidos}", f"✅ Uploaded: {subidos}"))
        log.info(tr(f"❌ Fallidos: {fallidos}", f"❌ Failed: {fallidos}"))
        log.info(tr(f"🗑️ Espacio liberado: {espacio_liberado:.2f} MB",
                    f"🗑️ Space freed: {espacio_liberado:.2f} MB"))
        
        scheduled = scheduler.get_scheduled_videos()
        if scheduled:
            log.info(tr("\n📅 PRÓXIMOS VIDEOS PROGRAMADOS:",
                        "\n📅 UPCOMING SCHEDULED VIDEOS:"))
            for i, entry in enumerate(scheduled[-10:], 1):
                time_str = datetime.fromisoformat(entry['scheduled_time']).strftime('%d/%m %H:%M')
                log.info(f"  {i}. {entry['video_title'][:40]} → {time_str}")
            if len(scheduled) > 10:
                log.info(tr(f"  ... y {len(scheduled) - 10} más",
                            f"  ... and {len(scheduled) - 10} more"))
        
        # Enviar todos los errores acumulados al final
        enviar_todos_los_errores()
        
        return subidos, fallidos


# ══════════════════════════════════════════════════════════════════════════
#  COMANDO PARA VER ESTADO
# ══════════════════════════════════════════════════════════════════════════

def show_schedule_status():
    scheduler = UploadScheduler(SCHEDULE_FILE)
    
    print("\n" + "═" * 70)
    print(tr("  📅 ESTADO DE PROGRAMACIÓN DE SUBIDAS",
             "  📅 UPLOAD SCHEDULE STATUS"))
    print("═" * 70)
    
    scheduled = scheduler.get_scheduled_videos()
    
    if scheduled:
        total = len(scheduled)
        first = datetime.fromisoformat(scheduled[0]['scheduled_time'])
        last = datetime.fromisoformat(scheduled[-1]['scheduled_time'])
        
        print(tr(f"\n  📊 Total programados: {total}",
                 f"\n  📊 Total scheduled: {total}"))
        print(tr(f"  📅 Primero: {first.strftime('%d/%m/%Y %H:%M')}",
                 f"  📅 First: {first.strftime('%d/%m/%Y %H:%M')}"))
        print(tr(f"  📅 Último: {last.strftime('%d/%m/%Y %H:%M')}",
                 f"  📅 Last: {last.strftime('%d/%m/%Y %H:%M')}"))
        
        print(tr("\n  📋 PRÓXIMOS 5 VIDEOS:", "\n  📋 NEXT 5 VIDEOS:"))
        print("  " + "-" * 66)
        print(tr(f"  {'#':<3} {'Título':<35} {'Fecha/Hora':<20}",
                 f"  {'#':<3} {'Title':<35} {'Date/Time':<20}"))
        print("  " + "-" * 66)
        
        for i, entry in enumerate(scheduled[:5], 1):
            title = entry['video_title'][:32] + "..." if len(entry['video_title']) > 35 else entry['video_title']
            time_str = datetime.fromisoformat(entry['scheduled_time']).strftime('%d/%m %H:%M')
            print(f"  {i:<3} {title:<35} {time_str:<20}")
        
        if len(scheduled) > 5:
            print(tr(f"\n  ... y {len(scheduled) - 5} más",
                     f"\n  ... and {len(scheduled) - 5} more"))
        
        next_slot = scheduler.get_next_available_slot()
        print(tr(f"\n  🎯 Próximo slot disponible: {next_slot.strftime('%d/%m/%Y %H:%M')}",
                 f"\n  🎯 Next available slot: {next_slot.strftime('%d/%m/%Y %H:%M')}"))
        
    else:
        print(tr("\n  No hay videos programados actualmente.",
                 "\n  No videos scheduled currently."))
        next_slot = scheduler.get_next_available_slot()
        print(tr(f"\n  🎯 Primer slot disponible: {next_slot.strftime('%d/%m/%Y %H:%M')}",
                 f"\n  🎯 First available slot: {next_slot.strftime('%d/%m/%Y %H:%M')}"))
    
    remaining = scheduler.get_window_remaining()
    days = remaining // 24
    hours = remaining % 24
    print(tr(f"\n  📊 Espacio disponible: {days} días y {hours} horas",
             f"\n  📊 Available space: {days} days and {hours} hours"))
    print("═" * 70 + "\n")


# ══════════════════════════════════════════════════════════════════════════
#  ENTRY POINT
# ══════════════════════════════════════════════════════════════════════════

def main():
    parser = argparse.ArgumentParser(
        description=tr("Sube a YouTube los vídeos encontrados en Videos/",
                      "Upload the videos found in Videos/ to YouTube"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=tr("""
Ejemplos:
  python subir_youtube.py --login             # login con Chrome real
  python subir_youtube.py --headed            # fase de pruebas, con ventana
  python subir_youtube.py                     # producción, headless
  python subir_youtube.py --status            # ver estado de programación
  python subir_youtube.py --debug --headed    # depurar paso a paso
        """, """
Examples:
  python subir_youtube.py --login             # log in with real Chrome
  python subir_youtube.py --headed            # testing phase, with a window
  python subir_youtube.py                     # production, headless
  python subir_youtube.py --status            # show scheduling status
  python subir_youtube.py --debug --headed    # debug step by step
        """),
    )
    parser.add_argument("--login", action="store_true",
                        help=tr("Iniciar sesión con Chrome real", "Log in with real Chrome"))
    parser.add_argument("--headed", action="store_true",
                        help=tr("Mostrar el navegador", "Show the browser"))
    parser.add_argument("--debug", action="store_true",
                        help=tr("Pausar el inspector si algo falla",
                                "Pause the inspector if something fails"))
    parser.add_argument("--status", action="store_true",
                        help=tr("Mostrar estado de la programación",
                                "Show scheduling status"))
    parser.add_argument("--max-intentos", type=int, default=_cfg_uploader_int("max_intentos", 3),
                        help=tr("Intentos por vídeo", "Retries per video"))
    parser.add_argument("--max-uploads", type=int, default=_cfg_uploader_int("max_uploads_por_ejecucion", 1),
                        help=tr("Máximo de vídeos a intentar subir en esta ejecución",
                                "Maximum videos to try uploading in this run"))
    parser.add_argument("--horizonte-dias", type=int, default=_cfg_uploader_int("horizonte_dias", 1),
                        help=tr("Solo rellenar huecos libres hasta el final del día de hoy + N (0 = solo hoy)",
                                "Only fill free slots until the end of today + N days (0 = today only)"))
    parser.add_argument("--max-subidas-24h", type=int, default=_cfg_uploader_int("max_subidas_24h", 1),
                        help=tr("Tope de vídeos subidos a YouTube en cualquier ventana de 24 horas",
                                "Cap on videos uploaded to YouTube in any 24-hour window"))
    parser.add_argument("--max-subidas-semana", type=int, default=_cfg_uploader_int("videos_por_semana", 7),
                        help=tr("Tope de vídeos subidos a YouTube en los últimos 7 días (ventana móvil)",
                                "Cap on videos uploaded to YouTube in the last 7 days (rolling window)"))
    args = parser.parse_args()

    if args.login:
        do_login()
        return
    
    if args.status:
        show_schedule_status()
        return

    log_file = LOGS_DIR / f"{datetime.now():%Y-%m-%d_%H-%M-%S}.log"
    logging.getLogger().addHandler(logging.FileHandler(log_file, encoding="utf-8"))

    subidos, fallidos = procesar_cola(
        headless=not args.headed, debug=args.debug, max_intentos=args.max_intentos,
        max_uploads=args.max_uploads, horizonte_dias=args.horizonte_dias,
        max_subidas_24h=args.max_subidas_24h, max_subidas_semana=args.max_subidas_semana,
    )

    print("\n" + "═" * 50)
    print(tr(f"  RESUMEN — Subidos: {subidos}   Fallidos: {fallidos}",
             f"  SUMMARY — Uploaded: {subidos}   Failed: {fallidos}"))
    print("═" * 50 + "\n")


if __name__ == "__main__":
    main()
