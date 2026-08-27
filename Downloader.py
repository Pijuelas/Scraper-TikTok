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
    print("⚠️ telegram_notifier.py no encontrado. No se enviarán notificaciones de error.")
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
        log(f"✗ Error al leer {archivo}: {e}")
        notificar_error_general(str(e), f"Downloader: leyendo {os.path.basename(archivo)}", fuente=FUENTE)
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
    ]

    if not pendientes:
        return 0, 0

    log(f"── {os.path.basename(archivo)}: {len(pendientes)} vídeo(s) pendiente(s) de descargar")

    correctos = 0

    for indice, video in enumerate(pendientes, start=1):
        titulo = limpiar_nombre(video.get("title", video.get("id", "sin_titulo")))

        tags = video.get("tags", [])
        if tags:
            prefijo = " ".join(f"*{limpiar_nombre(tag)}*" for tag in tags)
            nombre = f"{prefijo} - {titulo}.%(ext)s"
        else:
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
            log(f"  ✗ Error al ejecutar yt-dlp: {e}")
            notificar_error(titulo, f"yt-dlp: {e}", fuente=FUENTE)
            continue

        if resultado.returncode == 0:
            video["downloaded"] = True
            guardar_json(archivo, datos)
            correctos += 1
            log("  ✓ Descargado correctamente")
        else:
            error_texto = resultado.stderr.strip() or resultado.stdout.strip() or "yt-dlp: fallo desconocido"
            error_tail = "\n".join(error_texto.splitlines()[-5:])
            log(f"  ✗ Error al descargar: {error_tail}")
            notificar_error(titulo, error_tail, fuente=FUENTE)

    restantes = len(pendientes) - correctos
    return correctos, restantes


# ==================================================
# EJECUCIÓN PRINCIPAL (modo desatendido, sin prompts)
# ==================================================

def main():
    limpiar_errores()

    json_files = sorted(glob.glob(os.path.join(DATA_FOLDER, "*.json")))

    if not json_files:
        log("No se encontró ningún archivo JSON en Data/. Nada que descargar.")
        notificar_error_general("No se encontró ningún archivo JSON en Data/. Nada que descargar.", fuente=FUENTE)
        enviar_todos_los_errores()
        return

    log(f"{len(json_files)} archivo(s) JSON encontrados en {DATA_FOLDER}/")

    total_correctos = 0
    total_restantes = 0

    for archivo in json_files:
        correctos, restantes = procesar_archivo(archivo)
        total_correctos += correctos
        total_restantes += restantes

    log("=" * 55)
    log("DESCARGA FINALIZADA")
    log(f"Vídeos descargados : {total_correctos}")
    log(f"Vídeos pendientes  : {total_restantes}")
    log("=" * 55)

    enviar_todos_los_errores()


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        log(f"✗ Error inesperado: {e}")
        notificar_error_critico(str(e), fuente=FUENTE)
        enviar_todos_los_errores()
        sys.exit(1)
