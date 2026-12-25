"""
Notificaciones de error por Telegram, compartidas por Scraper.py,
Downloader.py y subir_youtube.py.

Los errores se acumulan durante la ejecución de un script y se envían
todos juntos en un único mensaje al final (para no floodear el chat).
Usa las credenciales de Credenciales/telegram_config.json
({"bot_token": "...", "chat_id": "..."}).
"""

import json
import logging
from pathlib import Path
from typing import List

try:
    import requests
except ImportError:
    requests = None

from error_translator import translator
from i18n import tr

log = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent
TELEGRAM_CONFIG = BASE_DIR / "Credenciales" / "telegram_config.json"

_errores_acumulados: List[str] = []


def limpiar_errores() -> None:
    """Vacía la lista de errores acumulados. Llamar al empezar cada ejecución."""
    global _errores_acumulados
    _errores_acumulados = []


def agregar_error(mensaje: str) -> None:
    """Acumula un mensaje (ya formateado en HTML) para enviarlo al final."""
    _errores_acumulados.append(mensaje)


def cargar_config_telegram() -> dict:
    """Carga bot_token/chat_id desde Credenciales/telegram_config.json."""
    if TELEGRAM_CONFIG.exists():
        try:
            with open(TELEGRAM_CONFIG, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            log.warning(tr(f"No se pudo leer {TELEGRAM_CONFIG.name}: {e}",
                           f"Could not read {TELEGRAM_CONFIG.name}: {e}"))
            return {}
    return {}


def enviar_todos_los_errores() -> bool:
    """
    Envía todos los errores acumulados en un único mensaje de Telegram y
    limpia el acumulador. Devuelve True si se envió (o si no había nada
    que enviar), False si falló el envío.
    """
    global _errores_acumulados

    if not _errores_acumulados:
        return True

    # Telegram rechaza mensajes de más de 4096 caracteres (400 "message is
    # too long"), así que se incluyen errores completos (sin partir el HTML)
    # hasta el límite y el resto se resume en una línea final.
    LIMITE = 3800
    partes: List[str] = []
    longitud = 0
    for msg in _errores_acumulados:
        if partes and longitud + len(msg) + 3 > LIMITE:
            break
        partes.append(msg[:LIMITE])
        longitud += len(msg) + 3
    omitidos = len(_errores_acumulados) - len(partes)
    if omitidos:
        partes.append(tr(f"<i>… y {omitidos} error(es) más (ver journalctl)</i>",
                         f"<i>… and {omitidos} more error(s) (see journalctl)</i>"))
    mensaje_completo = "\n\n\n".join(partes)

    config = cargar_config_telegram()
    if not config.get("bot_token") or not config.get("chat_id"):
        log.warning(tr("⚠️ Telegram no configurado (falta bot_token/chat_id en telegram_config.json)",
                       "⚠️ Telegram not configured (missing bot_token/chat_id in telegram_config.json)"))
        return False

    if requests is None:
        log.warning(tr("⚠️ Módulo requests no instalado, no se puede notificar por Telegram",
                       "⚠️ requests module not installed; cannot send Telegram notifications"))
        return False

    try:
        url = f"https://api.telegram.org/bot{config['bot_token']}/sendMessage"
        data = {
            "chat_id": config["chat_id"],
            "text": mensaje_completo,
            "parse_mode": "HTML",
        }
        response = requests.post(url, data=data, timeout=10)
        if response.status_code != 200:
            log.warning(tr(f"Telegram respondió {response.status_code}: {response.text[:200]}",
                           f"Telegram responded {response.status_code}: {response.text[:200]}"))
        return response.status_code == 200
    except Exception as e:
        log.warning(tr(f"Error enviando mensaje a Telegram: {e}",
                       f"Error sending Telegram message: {e}"))
        return False
    finally:
        limpiar_errores()


def notificar_error(video_title: str, error: str, fuente: str = "") -> None:
    """Acumula un error asociado a un vídeo concreto (traducido con error_translator)."""
    agregar_error(translator.traducir_para_telegram(error, video_title, fuente))


def notificar_error_general(error: str, contexto: str = "", fuente: str = "") -> None:
    """Acumula un error general/inesperado, no ligado a un vídeo concreto."""
    mensaje = translator.traducir_para_telegram(error, "", fuente)
    if contexto:
        mensaje = f"{mensaje}\n<i>{contexto}</i>"
    agregar_error(mensaje)


def notificar_error_critico(error: str, fuente: str = "") -> None:
    """Acumula un error crítico que detiene la ejecución del script."""
    mensaje = translator.traducir_para_telegram(error, "", fuente)
    agregar_error(f"🚨 <b>{tr('ERROR CRÍTICO', 'CRITICAL ERROR')}</b>\n{mensaje}")
