import glob
import json
import os
import re
import subprocess
import sys
from datetime import datetime

DATA_FOLDER = "Data"
VIDEOS_FOLDER = "Videos"
FUENTE = "Downloader"

# Resolver yt-dlp junto al intérprete en uso (venv/bin/yt-dlp) para que
# funcione también cuando se invoca sin activar el venv (systemd, cron...),
# donde venv/bin no está en el PATH. Si no está ahí, cae al PATH del sistema.
_YTDLP_EN_VENV = os.path.join(os.path.dirname(sys.executable), "yt-dlp")
YTDLP_BIN = _YTDLP_EN_VENV if os.path.isfile(_YTDLP_EN_VENV) else "yt-dlp"

# Errores de yt-dlp que no se arreglan reintentando: el vídeo se desactiva
# (download_skipped) a la primera para que no se reintente cada 3 horas.
ERRORES_PERMANENTES = [
    "IP address is blocked from accessing this post",
    "Video not available",
    "Video unavailable",
    "This video is private",
    "This post is private",
    "has been removed",
    "has been deleted",
    "Unsupported URL",
]
# Cualquier otro error: se desactiva tras este número de fallos seguidos
# (con el timer cada 3 h, ~15 h reintentando). Configurable en
# Data/Parametros/config.json (downloader.max_intentos_descarga).
from i18n import tr

try:
    from config_runtime import cargar_config
    MAX_INTENTOS_DESCARGA = int(cargar_config().get("downloader", {}).get("max_intentos_descarga", 5))
except Exception:
    MAX_INTENTOS_DESCARGA = 5

# Notificaciones de error por Telegram — compartido con Scraper.py y
# subir_youtube.py (mismas plantillas en Data/Parametros/errores.json).
try:
    from telegram_notifier import (
        limpiar_errores,
        notificar_error,
        notificar_error_general,
        notificar_error_critico,
        enviar_todos_los_errores,
    )
except ImportError:
    print(tr("⚠️ telegram_notifier.py no encontrado. No se enviarán notificaciones de error.",
             "⚠️ telegram_notifier.py not found. Error notifications will not be sent."))
    def limpiar_errores(): pass
    def notificar_error(*a, **k): pass
    def notificar_error_general(*a, **k): pass
    def notificar_error_critico(*a, **k): pass
    def enviar_todos_los_errores(): return True

# ==================================================
# FUNCIONES
# ==================================================

def log(msg):
    print(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {msg}", flush=True)


def limpiar_nombre(texto):
    """Limpia caracteres inválidos para nombres de archivo."""
    texto = re.sub(r'[\\/*?:"<>|]', "", texto)
    texto = re.sub(r"\s+", " ", texto).strip()
    return texto[:150]


def guardar_json(path, datos):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(datos, f, ensure_ascii=False, indent=4)


def procesar_archivo(archivo):
    """Descarga los vídeos aprobados y pendientes de un único JSON. Devuelve (correctos, pendientes_restantes)."""
    try:
        with open(archivo, "r", encoding="utf-8") as f:
            contenido = json.load(f)
    except Exception as e:
        log(tr(f"✗ Error al leer {archivo}: {e}", f"✗ Error reading {archivo}: {e}"))
        notificar_error_general(str(e), tr(f"Downloader: leyendo {os.path.basename(archivo)}",
                                          f"Downloader: reading {os.path.basename(archivo)}"), fuente=FUENTE)
        return 0, 0

    # Adaptación: detectar si es lista o diccionario con "videos"
    if isinstance(contenido, list):
        datos = {"videos": contenido}
    else:
        datos = contenido

    videos = datos.get("videos", [])

    nombre_json = os.path.splitext(os.path.basename(archivo))[0]
    output_folder = os.path.join(VIDEOS_FOLDER, nombre_json)
    os.makedirs(output_folder, exist_ok=True)

    pendientes = [
        v for v in videos
        if v.get("status", "").lower() == "approved"
        and not v.get("downloaded", False)
        # Los ya subidos los poda Podador.py a {id, status, uploaded,
        # youtube_url} (sin "url" ni "downloaded"): no hay nada que bajar.
        and not v.get("uploaded", False)
        and not v.get("download_skipped", False)
        and v.get("url")
    ]

    if not pendientes:
        return 0, 0

    log(tr(f"── {os.path.basename(archivo)}: {len(pendientes)} vídeo(s) pendiente(s) de descargar",
           f"── {os.path.basename(archivo)}: {len(pendientes)} video(s) pending download"))

    correctos = 0

    for indice, video in enumerate(pendientes, start=1):
        # Título vacío → usar el ID; si no, todos los vídeos sin título
        # chocan en el mismo ".mp4" y --no-overwrites los da por bajados.
        titulo = limpiar_nombre(video.get("title") or "") or str(video.get("id", tr("sin_titulo", "untitled")))
        nombre = f"{titulo}.%(ext)s"

        salida = os.path.join(output_folder, nombre)

        log(f"[{indice}/{len(pendientes)}] {titulo}")

        try:
            resultado = subprocess.run([
                YTDLP_BIN,
                "--continue",
                "--no-overwrites",
                "-o",
                salida,
                video["url"]
            ], capture_output=True, text=True)
        except Exception as e:
            log(tr(f"  ✗ Error al ejecutar yt-dlp: {e}", f"  ✗ Error running yt-dlp: {e}"))
            notificar_error(titulo, f"yt-dlp: {e}", fuente=FUENTE)
            continue

        if resultado.returncode == 0:
            video["downloaded"] = True
            video.pop("download_attempts", None)
            video.pop("download_error", None)
            guardar_json(archivo, datos)
            correctos += 1
            log(tr("  ✓ Descargado correctamente", "  ✓ Downloaded successfully"))
        else:
            error_texto = resultado.stderr.strip() or resultado.stdout.strip() or tr("yt-dlp: fallo desconocido", "yt-dlp: unknown failure")
            lineas_error = [l for l in error_texto.splitlines() if l.startswith("ERROR")]
            error_tail = "\n".join(lineas_error[-2:] or error_texto.splitlines()[-5:])
            intentos = video.get("download_attempts", 0) + 1
            video["download_attempts"] = intentos
            video["download_error"] = error_tail[:300]
            permanente = any(p.lower() in error_texto.lower() for p in ERRORES_PERMANENTES)

            if permanente or intentos >= MAX_INTENTOS_DESCARGA:
                # Desactivar el vídeo para que no atasque las siguientes
                # ejecuciones. Para reactivarlo: borrar "download_skipped".
                motivo = tr("error permanente", "permanent error") if permanente else tr(
                    f"{intentos} intentos fallidos", f"{intentos} failed attempts")
                video["download_skipped"] = True
                video["download_skipped_at"] = datetime.now().isoformat(timespec="seconds")
                log(tr(f"  ⊘ Desactivado ({motivo}): {error_tail}",
                       f"  ⊘ Disabled ({motivo}): {error_tail}"))
                notificar_error(titulo, tr(
                    f"Vídeo desactivado ({motivo}), no se volverá a intentar:\n{error_tail}",
                    f"Video disabled ({motivo}), it will not be retried:\n{error_tail}"), fuente=FUENTE)
            else:
                log(tr(f"  ✗ Error al descargar (intento {intentos}/{MAX_INTENTOS_DESCARGA}): {error_tail}",
                       f"  ✗ Download error (attempt {intentos}/{MAX_INTENTOS_DESCARGA}): {error_tail}"))
                notificar_error(titulo, error_tail, fuente=FUENTE)
            guardar_json(archivo, datos)

    restantes = len(pendientes) - correctos
    return correctos, restantes


# ==================================================
# EJECUCIÓN PRINCIPAL (modo desatendido, sin prompts)
# ==================================================

def main():
    limpiar_errores()

    json_files = sorted(glob.glob(os.path.join(DATA_FOLDER, "*.json")))

    if not json_files:
        msg = tr("No se encontró ningún archivo JSON en Data/. Nada que descargar.",
                 "No JSON files found in Data/. Nothing to download.")
        log(msg)
        notificar_error_general(msg, fuente=FUENTE)
        enviar_todos_los_errores()
        return

    log(tr(f"{len(json_files)} archivo(s) JSON encontrados en {DATA_FOLDER}/",
           f"{len(json_files)} JSON file(s) found in {DATA_FOLDER}/"))

    total_correctos = 0
    total_restantes = 0

    for archivo in json_files:
        correctos, restantes = procesar_archivo(archivo)
        total_correctos += correctos
        total_restantes += restantes

    log("=" * 55)
    log(tr("DESCARGA FINALIZADA", "DOWNLOAD FINISHED"))
    log(tr(f"Vídeos descargados : {total_correctos}", f"Videos downloaded  : {total_correctos}"))
    log(tr(f"Vídeos pendientes  : {total_restantes}", f"Videos pending     : {total_restantes}"))
    log("=" * 55)

    enviar_todos_los_errores()


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        log(tr(f"✗ Error inesperado: {e}", f"✗ Unexpected error: {e}"))
        notificar_error_critico(str(e), fuente=FUENTE)
        enviar_todos_los_errores()
        sys.exit(1)
