# Scraper-TikTok → YouTube

Pipeline que busca vídeos de TikTok por palabra clave, deja que los cures
a mano en una web sencilla, descarga los que apruebes y los sube (con
programación automática) a YouTube. Pensado para correr desatendido en
una Raspberry Pi (o cualquier Linux) mediante timers de systemd.

```
Scraper.py  →  Curación web (server.py, :8080)  →  Downloader.py  →  subir_youtube.py
 (busca)         (tú apruebas/rechazas)              (yt-dlp)         (Playwright → YouTube Studio)
```

> **Estado de esta copia (snapshot de producción, 2026-11-07).**
> Este repositorio se usa como copia de seguridad y control de versiones del
> estado real que corre en la Raspberry Pi 4 (`/home/piju/Scraper-TikTok`).
> Incluye el código actual y los `Data/*.json` con el estado de curación
> (vídeos pendientes/aprobados/rechazados/subidos), **pero nunca** cookies,
> tokens, perfiles de navegador ni vídeos MP4. Para restaurar: clona el repo,
> crea el `venv`, instala `requirements.txt` y vuelve a hacer `--login` en
> TikTok y YouTube (las sesiones no se versionan a propósito).

Este paquete es una instalación limpia: **no** incluye cookies, tokens ni
vídeos MP4 — solo el código, la estructura de carpetas y el estado de los
JSON de curación.

---

## 1. Requisitos previos

- Linux (probado en Debian 13 "trixie", aarch64) con Python 3.13.
- Google Chrome / Chromium instalado (o deja que Playwright instale el suyo, ver más abajo).
- `ffmpeg` y `ffprobe` en el PATH del sistema:
  ```bash
  sudo apt install ffmpeg
  ```
- Una cuenta de TikTok y una de YouTube ya logueadas en un navegador normal (para exportar sesión).
- (Opcional pero recomendado) Un bot de Telegram para recibir notificaciones de error.

## 2. Instalación

```bash
# 1. Copia esta carpeta a su destino final, p.ej.:
cp -r Scraper-TikTok /home/TU_USUARIO/Scraper-TikTok
cd /home/TU_USUARIO/Scraper-TikTok

# 2. Crea el entorno virtual e instala dependencias
python3 -m venv venv
venv/bin/pip install -r requirements.txt

# 3. Instala el navegador que usa Playwright (scraper y uploader)
venv/bin/python -m playwright install chromium
# Si faltan librerías del sistema para Chromium, además:
venv/bin/python -m playwright install-deps chromium   # pide sudo
```

### Estructura de carpetas ya incluida

```
Scraper-TikTok/
├── Scraper.py              # Busca vídeos en TikTok por keyword
├── Downloader.py           # Descarga con yt-dlp los aprobados en la web
├── subir_youtube.py        # Sube/programa en YouTube los descargados
├── Podador.py              # Poda los JSON de vídeos ya terminados
├── server.py                + tiktok-curator.html + Selector.html   (web de curación)
├── sw.js / manifest.json / icons/                                    (PWA instalable)
├── error_translator.py      + telegram_notifier.py                 (notificaciones de error)
├── run_scraper.sh / run_downloader.sh / run_uploader.sh             (wrappers para systemd)
├── requirements.txt
├── systemd/                # Unidades para programar las 3 etapas + la web
├── Credenciales/           # Cookies y config (vacío salvo el .example)
├── Data/
│   ├── Parametros/
│   │   ├── errores.json           # Plantillas de mensajes de error (ya incluidas)
│   │   └── upload_schedule.json   # Cola de subidas de subir_youtube.py
│   ├── <Keyword>.json             # Uno por keyword (estado de curación)
│   └── backups/                   # Backups automáticos (ignorados por git)
├── Videos/                 # MP4 por keyword (ignorados por git)
└── logs/subidas/           # Logs del uploader (ignorados por git)
```

## 3. Configurar credenciales

### 3.1 Sesión de TikTok (para el Scraper)

```bash
venv/bin/python Scraper.py --login
```
Abre tu Chrome real, inicia sesión en TikTok con normalidad y pulsa ENTER
en la terminal cuando termines. Guarda las cookies en
`Credenciales/tiktok_cookies.json`. Comprueba el estado con:
```bash
venv/bin/python Scraper.py --check-login
```

### 3.2 Sesión de YouTube (para el Uploader)

```bash
venv/bin/python subir_youtube.py --login
```
Mismo mecanismo, guarda `Credenciales/youtube_cookies.json`.

### 3.3 Notificaciones de Telegram (opcional pero recomendado)

1. Habla con [@BotFather](https://t.me/BotFather) en Telegram → `/newbot` → copia el `bot_token`.
2. Envía cualquier mensaje a tu bot nuevo, luego visita en el navegador:
   `https://api.telegram.org/bot<TU_TOKEN>/getUpdates` y busca `"chat":{"id": ...}` → ese número es tu `chat_id`.
3. Copia la plantilla y rellénala:
   ```bash
   cp Credenciales/telegram_config.example.json Credenciales/telegram_config.json
   # edita bot_token y chat_id dentro de ese archivo
   ```

Si no configuras esto, los scripts siguen funcionando igual — simplemente
no se enviará ningún aviso y quedará un warning en el log.

## 4. Probar cada etapa a mano

```bash
# Scraper: busca "gaming" (o la keyword que quieras) y guarda en Data/gaming.json
venv/bin/python Scraper.py "gaming" --limit 10 --output Data/gaming.json

# Web de curación: abre http://<ip-del-servidor>:8080 y aprueba/rechaza vídeos
venv/bin/python server.py --port 8080

# Downloader: descarga todo lo aprobado y pendiente de todos los Data/*.json
venv/bin/python Downloader.py

# Uploader: sube/programa lo descargado que tenga la etiqueta "Upload Automatico"
venv/bin/python subir_youtube.py --headed          # primera vez, para ver que todo va bien
venv/bin/python subir_youtube.py --status          # ver qué hay programado
venv/bin/python subir_youtube.py --max-uploads 5   # producción: tope de vídeos por ejecución
```

> **Importante — límite de subidas de YouTube:** los canales nuevos
> suelen estar limitados a ~4 subidas/día. La configuración actual de
> `run_uploader.sh` usa 5/24 h; si YouTube empieza a rechazar subidas,
> bájalo a 3–4 con `--max-subidas-24h`.

## 5. Configurar las keywords del Scraper

Edita el array al principio de `run_scraper.sh`:
```bash
KEYWORDS=(KaiCenat IshowSpeed Auronplay Agustin51 Pereira JoseNogales)
LIMIT=10
```
Cada keyword genera/actualiza su propio `Data/<Keyword>.json` (el nombre
del archivo es literalmente la keyword). El bucle es **secuencial**
(una keyword detrás de otra, nunca en paralelo) — con `--limit 10` las
6 tardan unos pocos minutos en total, de sobra para un ciclo de 1 hora.

## 6. Programar con systemd (recomendado para producción)

```bash
# 1. Ajusta rutas y usuario si no coinciden con tu instalación
#    (por defecto asumen usuario "piju" e instalación en /home/piju/Scraper-TikTok)
grep -rl "/home/piju/Scraper-TikTok\|User=piju" systemd/ | xargs sed -i \
  's#/home/piju/Scraper-TikTok#/home/TU_USUARIO/Scraper-TikTok#g; s/User=piju/User=TU_USUARIO/'

chmod +x run_scraper.sh run_downloader.sh run_uploader.sh

# 2. Instala las unidades
sudo cp systemd/*.service systemd/*.timer /etc/systemd/system/
sudo systemctl daemon-reload

# 3. Activa los 3 timers + la web de curación (siempre activa)
sudo systemctl enable --now tiktok-scraper.timer
sudo systemctl enable --now tiktok-downloader.timer
sudo systemctl enable --now tiktok-uploader.timer
sudo systemctl enable --now tiktok_curator.service
```

Cadencia por defecto (configurable editando los `.timer`):

| Etapa | Cuándo | Unidad |
|---|---|---|
| Scraper | cada hora | `tiktok-scraper.timer` |
| Downloader | cada 3h (0,3,6,9,12,15,18,21) | `tiktok-downloader.timer` |
| Uploader | 22:00 + 10 min tras arrancar + tras cada descarga; máx. 5 vídeos/24 h | `tiktok-uploader.timer` |
| Web de curación | siempre activa, puerto 8080 | `tiktok_curator.service` |

`tiktok-downloader.service` tiene `OnSuccess=tiktok-uploader.service`, así que
cada descarga lanza automáticamente el uploader. El uploader es idempotente:
solo rellena huecos libres del calendario (franjas 14/16/18/20/22 h de Madrid)
y respeta `--max-subidas-24h` y `--horizonte-dias`.

### Poda de JSON

`run_uploader.sh` ejecuta `Podador.py --apply` al terminar. Reduce los vídeos
ya terminados a su mínima expresión (`rejected` → `{id,status}`;
`approved`+subido → `{id,status,uploaded,youtube_url}`) para que los JSON no
crezcan sin límite. Antes de escribir hace copia en `Data/backups/`.

### Web instalable (PWA)

`sw.js`, `manifest.json` e `icons/` permiten añadir la web de curación a la
pantalla de inicio del móvil. Los endpoints `/api/*` siempre van a red (nunca
se cachean); solo se cachea el shell de la aplicación.

## 7. Alias de terminal (opcional)

```bash
cat bash_aliases.example >> ~/.bash_aliases   # o pégalo en ~/.bashrc
```
Da acceso a:
- `tiktok-scraper-log` / `tiktok-downloader-log` / `tiktok-uploader-log` → log en vivo de cada etapa.
- `tiktok-timers` → cuándo se ejecuta cada timer a continuación.

## 8. Notificaciones de error

`error_translator.py` traduce cualquier error técnico a un mensaje claro
usando las plantillas de `Data/Parametros/errores.json` (patrón de texto
→ mensaje + solución). `telegram_notifier.py` acumula los errores de una
ejecución y los manda como un único mensaje de Telegram al final. Para
añadir un patrón nuevo, añade una entrada al JSON:
```json
{
  "patron": "texto a buscar dentro del error (sin distinguir mayúsculas)",
  "mensaje": "Explicación clara, puede usar {error} como placeholder",
  "solucion": "Qué hacer al respecto"
}
```
Los patrones más específicos deben ir **antes** que los genéricos en la
lista (el primero que encaje gana); la entrada `"defecto"` es el mensaje
de último recurso y no se busca como subcadena.

## 9. Problemas típicos

- **`yt-dlp: No such file or directory`** → falta instalar yt-dlp en el
  venv (`venv/bin/pip install -U "yt-dlp[default]"`), o el `PATH` del
  proceso no incluye `venv/bin` (por eso `Downloader.py` ya resuelve el
  binario junto al intérprete en uso, no hace falta activar el venv).
- **`Sesión caducada` / `Sin cookies`** → repite el paso 3.1/3.2 (`--login`).
- **`Calendario de subidas completo` / "ventana llena"** → el uploader
  planifica como máximo `SCHEDULE_WINDOW_DAYS` (14 por defecto, en
  `subir_youtube.py`) días vista; espera a que se libere hueco o amplía
  esa constante.
- **La web de curación no carga** → comprueba que `tiktok_curator.service`
  está activo y que el puerto 8080 no esté bloqueado por el firewall.
