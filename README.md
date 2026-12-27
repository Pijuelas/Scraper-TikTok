# Scraper-TikTok → YouTube

[![Comprobaciones](https://github.com/Pijuelas/Scraper-TikTok/actions/workflows/ci.yml/badge.svg)](https://github.com/Pijuelas/Scraper-TikTok/actions/workflows/ci.yml)

**Idioma / Language:** Español · [English](README.en.md)

Pipeline que busca vídeos de TikTok por palabra clave o por cuenta de TikTok,
los deja disponibles para curarlos a mano en una web sencilla, descarga los
aprobados y los sube (con programación automática) a YouTube. Pensado para
ejecutarse de forma desatendida en una Raspberry Pi o en cualquier Linux
mediante timers de systemd.

La instalación es **nativa** con Python y `venv`: **no necesitas Docker ni
contenedores**. Si alguien prefiere usar Docker, puede montarlo como extra por
su cuenta; no forma parte de los requisitos ni del flujo de instalación.

Aprobar un vídeo es suficiente para que entre en la cola de descarga y subida:
no hay sistema de etiquetas; la web solo sirve para aprobar, rechazar o dejar
pendientes.

```
Scraper.py  →  Curación web (server.py)  →  Downloader.py  →  subir_youtube.py
(keyword/cuenta) (tú apruebas/rechazas)       (yt-dlp)        (Playwright → YouTube Studio)
```

> **Estado del repositorio.** Incluye el código, la estructura de carpetas y
> las plantillas de parámetros, **pero nunca** cookies, tokens, perfiles de
> navegador, vídeos MP4 ni datos personales. Los archivos `Data/<Keyword>.json`,
> `Data/@<cuenta>.json`, `Data/Parametros/config.json` y
> `Data/Parametros/upload_schedule.json` se generan al usar la aplicación y
> están ignorados por Git. Para instalar:
> clona el repositorio, crea el `venv`, instala `requirements.txt` y ejecuta
> `./setup` para configurar el sistema e iniciar sesión en TikTok y YouTube.

> **Instalación asistida por IA.** Si quien instala usa un agente de IA
> (Claude, ChatGPT, Codex, Cursor, OpenCode…), puede darle acceso a este
> repositorio y pedirle que lea `SKILL.md`: contiene la guía paso a paso para
> instalar, configurar con valores seguros, resolver el login en servidores sin
> pantalla y explicárselo al usuario en lenguaje sencillo. Las reglas para
> agentes que contribuyan al código están en `AGENTS.md`.

---

## 1. Requisitos previos

- Linux con Python 3.10 o superior (probado con Debian 13 «trixie», aarch64).
  Funciona en cualquier país y zona horaria: el idioma y la zona horaria se
  detectan del sistema.
- Google Chrome / Chromium instalado (o deja que Playwright instale el suyo).
- `ffmpeg` y `ffprobe` en el PATH del sistema:
  ```bash
  sudo apt install ffmpeg
  ```
- Una cuenta de TikTok y una de YouTube.
- (Opcional pero recomendado) Un bot de Telegram para recibir avisos de error.

## 2. Instalación

No hace falta Docker: todo se ejecuta en un entorno virtual de Python.

```bash
# 1. Clona el repositorio (o descomprime el ZIP y entra en la carpeta)
git clone https://github.com/Pijuelas/Scraper-TikTok.git
cd Scraper-TikTok

# 2. Crea el entorno virtual e instala dependencias
python3 -m venv venv
venv/bin/pip install -r requirements.txt

# 3. Instala el navegador que usa Playwright (scraper y uploader)
venv/bin/python -m playwright install chromium
# Si faltan librerías del sistema para Chromium, además:
venv/bin/python -m playwright install-deps chromium   # pide sudo

# 4. Configura el sistema y las sesiones
./setup
```

### Estructura del proyecto

```
Scraper-TikTok/
├── setup                    # Asistente de configuración inicial y login automático
├── SKILL.md                 # Guía/skill para que un agente de IA instale el proyecto
├── AGENTS.md                # Reglas del proyecto para agentes de IA
├── CONTRIBUTING.md          # Guía breve para contribuir y ejecutar comprobaciones
├── SECURITY.md              # Política de seguridad y manejo de credenciales
├── README.md                # Esta documentación (español)
├── README.en.md             # Documentación en inglés
├── LICENSE                  # Licencia MIT
├── .github/workflows/ci.yml # Comprobaciones automáticas en GitHub Actions
├── config_runtime.py        # Carga Data/Parametros/config.json con valores por defecto
├── i18n.py                  # Detección de idioma y traducción ES/EN (consola, setup y errores)
├── login_helper.py          # Login con pantalla y login remoto web/headless
├── Scraper.py               # Busca vídeos en TikTok por keyword o por cuenta
├── Downloader.py            # Descarga con yt-dlp los aprobados en la web
├── subir_youtube.py         # Sube/programa en YouTube los descargados
├── Podador.py               # Poda los JSON de vídeos ya terminados
├── server.py                + tiktok-curator.html + Selector.html   (web de curación)
├── ui_i18n.js               # Traducción ES/EN compartida por las páginas web
├── sw.js / manifest.json / icons/                                    (PWA instalable)
├── error_translator.py      + telegram_notifier.py                 (notificaciones de error)
├── run_scraper.sh / run_downloader.sh / run_uploader.sh             (wrappers para systemd)
├── requirements.txt
├── systemd/                 # Unidades para programar las 3 etapas + la web
├── Credenciales/            # Cookies y config de Telegram (no se versionan)
├── Data/
│   ├── Parametros/
│   │   ├── errores.json            # Plantillas de mensajes de error
│   │   ├── config.json             # Configuración central (generada por ./setup; ignorada)
│   │   └── upload_schedule.json    # Cola de subidas (generada por el uploader; ignorada)
│   ├── <Keyword>.json              # Estado de curación por keyword (ignorado)
│   ├── @<cuenta>.json              # Estado de curación por cuenta (ignorado)
│   └── backups/                    # Backups automáticos (ignorados)
├── Videos/                  # MP4 por keyword (ignorados)
└── logs/subidas/            # Logs del uploader (ignorados)
```

## 3. Configuración inicial: `./setup`

```bash
./setup            # asistente interactivo, sección por sección y en orden
./setup --show     # muestra la configuración vigente en JSON
./setup --relogin  # repite el asistente y fuerza el login de TikTok y YouTube
./setup --help     # ayuda
```

El asistente muestra cada opción con una explicación sencilla y el valor actual
entre corchetes: pulsa **Enter** para mantenerlo o escribe otro valor. Recorre
las secciones en este orden:

1. Búsqueda en TikTok.
2. Subidas a YouTube.
3. Descarga de vídeos.
4. Web de curación.
5. Notificaciones de Telegram (opcional).

Al terminar guarda la configuración en `Data/Parametros/config.json` y ejecuta
automáticamente el login de TikTok y YouTube si sus sesiones no están activas
(ver [sección 4](#4-credenciales)). No hace falta exportar cookies a mano.

### 3.1 Búsqueda en TikTok

| Opción | Qué significa | Por defecto |
|---|---|---|
| **Modo** | `keyword` (buscar por temas) o `cuenta` (vídeos publicados por un perfil de TikTok). El asistente pregunta primero qué modo usar. | `keyword` |
| **Keywords** | Temas o palabras clave a buscar en TikTok, separados por comas. Cada keyword genera/actualiza su propio `Data/<Keyword>.json`. Solo se piden en modo `keyword`; al cambiar a modo `cuenta` se conservan. No hay ejemplos predefinidos: el asistente pide los temas que te interesen. | sin valor (obligatorio en modo `keyword`) |
| **Cuentas** | Perfiles de TikTok (`@usuario`, `usuario` o URL `https://www.tiktok.com/@usuario`), separados por comas. Cada cuenta genera/actualiza su propio `Data/@usuario.json`. Solo se piden en modo `cuenta`; al cambiar a modo `keyword` se conservan. | sin valor (obligatorio en modo `cuenta`) |
| **Vídeos por búsqueda / cuenta** | Cuántos vídeos se guardan de cada keyword o cuenta (1–500). | `10` |

Los JSON de cuenta (`Data/@usuario.json`) se tratan igual que los de keyword en
la web de curación, `Downloader.py`, `subir_youtube.py` y `Podador.py`: no hay
que configurar nada adicional.

### 3.2 Subidas a YouTube

| Opción | Qué significa | Por defecto |
|---|---|---|
| **Vídeos a subir por semana** | Máximo de vídeos subidos a YouTube en los últimos 7 días (ventana móvil). `0` pausa las subidas. | `7` |
| **Hora de inicio (UTC)** | Primera subida del día, en UTC (0–23). El asistente muestra a qué hora local equivale en tu equipo. | `12` |
| **Subidas por día** | Cuántas subidas se permiten cada día (1–12). | `1` |
| **Horas entre subidas** | Cada cuántas horas se publica una subida dentro del día (1–12). **Solo se pregunta si hay más de una subida al día**; con 1 subida diaria no aplica. La última subida debe quedar antes de medianoche UTC: `inicio + horas entre subidas × (subidas por día − 1) < 24`. | `2` |
| **Ventana de planificación (días)** | Hasta cuántos días vista se pueden programar subidas (1–60). | `14` |
| **Intentos por vídeo** | Cuántas veces se reintenta un vídeo que falla al subir (1–10). | `3` |

**Ajustes avanzados de subidas (opcionales).** Al terminar el bloque de
horarios, el asistente pregunta «¿Cambiar los ajustes avanzados de subidas?».
Lo normal es responder **No**: entonces calcula automáticamente
`Máximo de subidas por ejecución` y `Máximo de subidas en 24 h` igual a
`Subidas por día`, y deja `Días a cubrir por ejecución` en `1`. Si respondes
**Sí**, puedes ajustar estos valores:

| Opción | Qué significa | Por defecto |
|---|---|---|
| **Días a cubrir por ejecución (además de hoy)** | Cuántos días más allá de hoy intenta llenar cada ejecución (0 = solo lo que queda de hoy; 1 = hoy y mañana; máximo = ventana de planificación). Con `0` puede no haber hueco si las subidas de hoy ya pasaron. | `1` |
| **Máximo de subidas por ejecución** | Cuántos vídeos sube como máximo cada vez que se ejecuta el uploader (0 = pausar). **No son reintentos:** los reintentos de un vídeo que falla se ajustan en «Intentos por vídeo». | `1` (o `Subidas por día` en modo automático) |
| **Máximo de subidas en 24 h** | Cuántos vídeos puede haber subidos como máximo en las últimas 24 horas (0 = pausar). Es un freno extra distinto de «Subidas por día» (horario fijo) y de «Vídeos a subir por semana» (ventana de 7 días). | `1` (o `Subidas por día` en modo automático) |

El bloque avanzado se pregunta justo antes de **Intentos por vídeo**, que son
los reintentos de un vídeo que falla al subir, no el máximo de subidas por
ejecución.

**Valores seguros para un canal de YouTube nuevo:** YouTube no publica un
número fijo de subidas diarias; el margen real depende de la antigüedad y
confianza del canal y puede cambiar. Para un canal recién creado la
configuración por defecto es deliberadamente conservadora: **1 subida al día
(7/semana), 1 por ejecución y 1 en cualquier ventana de 24 h**, con la primera
subida a las 12:00 UTC. Así se reduce el riesgo de límites diarios, revisiones
o sanciones. Si el canal ya tiene historial y quieres subir más adelante,
hazlo poco a poco con `./setup`; el asistente avisa si superas los límites
recomendados para canales nuevos.

**Relación entre el cupo semanal y la rejilla de horarios:**

- El **cupo semanal** limita las subidas reales a YouTube en una ventana móvil
  de 7 días (`videos_por_semana`).
- La **rejilla** (`hora_inicio_utc`, `slots_por_dia`, `intervalo_horas`) decide
  en qué momentos se puede publicar. Su capacidad máxima es
  `subidas por día × 7` subidas por semana.
- Si el cupo semanal es mayor que la capacidad de la rejilla, manda la rejilla.
- Ejemplo: `7/semana` con `1` subida/día a las `12:00 UTC` = 1 subida al día.
  Para más adelante, `35/semana` con `5` subidas/día cada `2 h` desde `12 UTC`
  = 5 subidas/día.
- Un `0` en el cupo semanal, en el máximo por ejecución o en el máximo en 24 h
  pausa las subidas.

### 3.3 Descarga de vídeos

| Opción | Qué significa | Por defecto |
|---|---|---|
| **Intentos de descarga** | Cuántas veces se reintenta un vídeo que falla al descargar (1–20). | `5` |

### 3.4 Web de curación

| Opción | Qué significa | Por defecto |
|---|---|---|
| **Puerto de la web** | Puerto para abrir la web de curación en el navegador (1–65535). `server.py` lo usa por defecto si no se pasa `--port`. | `8080` |

### 3.5 Notificaciones de Telegram (opcional)

El asistente pregunta si quieres configurar o cambiar Telegram. Si no lo
configuras, todo funciona igual salvo que no se envían avisos de error. Los
datos (`bot_token` y `chat_id`) se guardan en
`Credenciales/telegram_config.json` con permisos restringidos.

### 3.6 Dónde se aplica la configuración

`Data/Parametros/config.json` es la configuración central y la leen los propios
scripts del proyecto:

- `run_scraper.sh` toma el modo, la lista activa (keywords o cuentas) y los
  vídeos por búsqueda o cuenta.
- `run_uploader.sh` y `subir_youtube.py` toman el cupo semanal, la rejilla y
  todos los límites.
- `Downloader.py` toma los intentos de descarga.
- `server.py` toma el puerto de la web por defecto.

Los cambios en la configuración no requieren editar el código. El archivo está
ignorado por git para que cada instalación tenga el suyo.

## 4. Credenciales

El repositorio **no incluye cookies ni tokens**. Todo lo sensible vive en
`Credenciales/`, que está ignorada por git.

### 4.1 Cookies de TikTok y YouTube (automático)

Al guardar la configuración, `./setup` inicia sesión automáticamente:

- Ejecuta `Scraper.py --login` si TikTok no tiene una sesión activa.
- Ejecuta `subir_youtube.py --login` si no existen cookies válidas de YouTube.
- Con `./setup --relogin` se fuerzan ambos logins aunque ya haya sesión.

Para cada servicio se abre el navegador (Chrome/Chromium del sistema o el de
Playwright). El comportamiento se adapta solo al equipo:

- **Escritorio con pantalla visible:** se abre una ventana de Chrome/Chromium.
  Inicia sesión con tu cuenta y pulsa Enter en la terminal.
- **Servidor Linux sin pantalla o por SSH:** no hace falta configurar nada
  gráfico. El script arranca Xvfb automáticamente si está instalado (o usa
  Chromium en modo headless si no) y levanta una pequeña **página web de
  control remoto** en el puerto `8765`. En la terminal se imprime una
  dirección con un token secreto, por ejemplo:
  `http://<IP-del-equipo>:8765/?token=...`.
  Ábrela desde el móvil u otro ordenador de la misma red Wi-Fi/LAN, toca la
  imagen para hacer clic, escribe el texto en la caja inferior y pulsa
  **«✓ He terminado»**. Si el servidor no es accesible desde la red (firewall,
  nube…), crea un túnel SSH desde tu ordenador:
  ```bash
  ssh -L 8765:127.0.0.1:8765 usuario@servidor
  ```
  y abre `http://127.0.0.1:8765/?token=...` con el token que muestre la
  terminal. El login remoto caduca a los 30 minutos.

El script extrae las cookies del navegador, las filtra al dominio
correspondiente, las ordena y las guarda automáticamente en:

- `Credenciales/tiktok_cookies.json`
- `Credenciales/youtube_cookies.json`

Después muestra el estado con `Scraper.py --check-login` y
`subir_youtube.py --status`. Si cambias de cuenta o caducan las sesiones, repite
`./setup --relogin`.

También se puede lanzar el login por separado, sin pasar por el asistente:

```bash
venv/bin/python Scraper.py --login
venv/bin/python subir_youtube.py --login
venv/bin/python Scraper.py --check-login
```

Variables opcionales para el login remoto:
`LOGIN_WEB_PORT` (puerto interno, por defecto `8765`), `LOGIN_PUBLIC_HOST`
(host o IP que se imprime en la URL), `LOGIN_PUBLIC_PORT` (puerto que se
muestra si hay un proxy/mapeo distinto) y `LOGIN_FORCE_WEB=1` (usar siempre la
página web aunque haya pantalla, útil con Xvfb).

### 4.2 Notificaciones de Telegram (opcional)

1. Habla con [@BotFather](https://t.me/BotFather) en Telegram → `/newbot` →
   copia el `bot_token`.
2. Envía cualquier mensaje a tu bot nuevo y visita en el navegador:
   `https://api.telegram.org/bot<TU_TOKEN>/getUpdates` → busca
   `"chat":{"id": ...}`; ese número es tu `chat_id`.
3. Configúralo con `./setup` o copiando la plantilla:
   ```bash
   cp Credenciales/telegram_config.example.json Credenciales/telegram_config.json
   # edita bot_token y chat_id dentro de ese archivo
   ```

Si no configuras Telegram, los scripts siguen funcionando igual: simplemente no
se envía ningún aviso y queda un warning en el log.

## 5. Probar cada etapa a mano

```bash
# Ver la configuración vigente
./setup --show

# Scraper: busca "gaming" (o la keyword que quieras) y guarda en Data/gaming.json
venv/bin/python Scraper.py "gaming" --limit 10 --output Data/gaming.json

# Scraper por cuenta: guarda en Data/@usuario.json (mismo formato que los demás)
venv/bin/python Scraper.py --cuenta @usuario --limit 10

# Web de curación: usa el puerto configurado (8080 por defecto)
venv/bin/python server.py
# abre http://<ip-del-servidor>:8080 y aprueba/rechaza vídeos

# Downloader: descarga todo lo aprobado y pendiente de todos los Data/*.json
venv/bin/python Downloader.py

# Uploader: sube/programa los aprobados que ya están descargados
venv/bin/python subir_youtube.py --headed          # primera vez, para ver que todo va bien
venv/bin/python subir_youtube.py --status          # ver qué hay programado
```

> **Aprobación y JSON limpio.** Todo vídeo con `status: "approved"` que esté
> descargado entra en la cola de subida; no hay que marcar ninguna etiqueta.
> Los JSON nuevos no guardan etiquetas (`tags` por vídeo ni `_tags` raíz) ni
> los campos por vídeo `creator_name`, `thumbnail`, `review_date`, `scraped_at`
> y `notes`. Si abres un archivo antiguo en la web, esos campos se retiran al
> cargarlo y al guardarlo o exportarlo.

> **Importante — límite de subidas de YouTube:** YouTube no publica un cupo
> diario fijo y los canales nuevos tienen menos margen. La configuración por
> defecto está pensada para un canal recién creado: **1 subida al día**
> (`videos_por_semana=7`, `max_subidas_24h=1`, `slots_por_dia=1`). Si el canal
> es nuevo, no subas el ritmo de golpe; si YouTube rechaza o limita subidas,
> baja los límites o pausa unos días con `./setup`.

## 6. Programar con systemd (recomendado para producción)

```bash
# 1. Sustituye TU_USUARIO por tu usuario real en las plantillas
sed -i "s/TU_USUARIO/$USER/g" systemd/*.service

#    Si instalaste el proyecto fuera de /home/$USER/Scraper-TikTok,
#    edita WorkingDirectory y ExecStart en systemd/*.service.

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

Cadencia por defecto (los `.timer` se pueden editar):

| Etapa | Cuándo | Unidad |
|---|---|---|
| Scraper | cada hora | `tiktok-scraper.timer` |
| Downloader | cada 3 h (0,3,6,9,12,15,18,21) | `tiktok-downloader.timer` |
| Uploader | 22:00 + 10 min tras arrancar + tras cada descarga; según `config.json` | `tiktok-uploader.timer` |
| Web de curación | siempre activa, puerto configurado (8080 por defecto) | `tiktok_curator.service` |

`tiktok-downloader.service` tiene `OnSuccess=tiktok-uploader.service`, así que
cada descarga lanza automáticamente el uploader. El uploader es idempotente:
solo rellena huecos libres del calendario de la rejilla configurada y respeta
el cupo semanal, el máximo en 24 h y los días a cubrir por ejecución.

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

`error_translator.py` traduce cualquier error técnico a un mensaje claro usando
las plantillas de `Data/Parametros/errores.json` (patrón de texto → mensaje +
solución). `telegram_notifier.py` acumula los errores de una ejecución y los
manda como un único mensaje de Telegram al final. Para añadir un patrón nuevo,
añade una entrada al JSON:

```json
{
  "patron": "texto a buscar dentro del error (sin distinguir mayúsculas)",
  "mensaje": "Explicación clara, puede usar {error} como placeholder",
  "solucion": "Qué hacer al respecto",
  "patron_en": "text to match in the error (case-insensitive)",
  "mensaje_en": "Clear explanation, may use {error} as placeholder",
  "solucion_en": "What to do about it"
}
```

Los campos `patron_en`, `mensaje_en` y `solucion_en` son opcionales pero
recomendados: permiten que los avisos de Telegram salgan en inglés cuando el
sistema está configurado en inglés. Si faltan, se usa la plantilla en español.

Los patrones más específicos deben ir **antes** que los genéricos en la lista
(el primero que encaje gana); la entrada `"defecto"` es el mensaje de último
recurso y no se busca como subcadena.

## 9. Problemas típicos

- **`yt-dlp: No such file or directory`** → falta instalar yt-dlp en el venv
  (`venv/bin/pip install -U "yt-dlp[default]"`), o el `PATH` del proceso no
  incluye `venv/bin` (por eso `Downloader.py` ya resuelve el binario junto al
  intérprete en uso; no hace falta activar el venv).
- **`Sesión caducada` / `Sin cookies`** → repite `./setup --relogin` o el login
  manual de la sección 4.1.
- **Sin resultados al scrapear una cuenta** → comprueba que la cuenta existe,
  es pública y tiene vídeos, y que `@usuario` está bien escrito. Prueba con
  `--headed` para ver el navegador o revisa los logs; TikTok puede cambiar su
  HTML o mostrar un muro de login.
- **El login remoto no carga en el móvil** → comprueba que el móvil está en la
  misma red Wi-Fi/LAN, que el puerto `8765` no está bloqueado por el firewall
  del servidor y usa la URL completa con `?token=...`. Si no hay acceso directo,
  abre un túnel SSH como se explica en la sección 4.1.
- **`Calendario de subidas completo` / «ventana llena»** → el uploader planifica
  como máximo la `Ventana de planificación` configurada (14 días por defecto).
  Espera a que se libere hueco o amplíala con `./setup`.
- **La web de curación no carga** → comprueba que `tiktok_curator.service` está
  activo y que el puerto configurado no está bloqueado por el firewall.

## 10. Seguridad

- Las cookies, tokens y la configuración local viven en `Credenciales/` y
  `Data/Parametros/`, fuera de Git. No los compartas en capturas, logs ni
  incidencias.
- El login remoto usa un token temporal por URL; no lo publiques fuera de tu
  red o túnel SSH y caduca a los 30 minutos.
- Si detectas una vulnerabilidad, sigue `SECURITY.md` en lugar de abrir una
  incidencia pública con datos sensibles.

## 11. Contribuir

Lee `CONTRIBUTING.md` y `AGENTS.md` antes de enviar cambios. Las
comprobaciones mínimas se ejecutan también en GitHub Actions y se pueden
reproducir en local con:

```bash
python3 -m py_compile config_runtime.py i18n.py error_translator.py telegram_notifier.py login_helper.py Scraper.py Downloader.py subir_youtube.py Podador.py server.py setup
bash -n run_scraper.sh run_downloader.sh run_uploader.sh
node --check ui_i18n.js
python3 -m json.tool Data/Parametros/errores.json > /dev/null
python3 setup --show
python3 -m unittest discover -s tests -v
```

## 12. Idioma (ES/EN)

La aplicación detecta el idioma del sistema y del navegador, y permite cambiarlo
en la interfaz web cuando se quiera:

- **Consola, `./setup`, errores y avisos de Telegram:** se usa español si el
  locale del sistema empieza por `es`; en cualquier otro caso se usa inglés. Para
  forzar un idioma concreto en scripts y en el asistente:
  ```bash
  TIKTOK_LANG=es ./setup --show
  TIKTOK_LANG=en python3 Scraper.py --help
  TIKTOK_LANG=es python3 subir_youtube.py --status
  ```
  El archivo `i18n.py` centraliza la detección (`idioma_actual()`) y la
  traducción (`tr(es, en)`). Las plantillas de error de
  `Data/Parametros/errores.json` admiten los campos ingleses opcionales
  `patron_en`, `mensaje_en` y `solucion_en`.
- **Interfaz web (`tiktok-curator.html` y `Selector.html`):** usa el idioma
  guardado en el navegador (`localStorage`, clave `tikcurator_lang`) o, si no
  hay preferencia guardada, el idioma del navegador. El botón `EN` / `ES` de la
  cabecera cambia el idioma al momento y recuerda la elección. `ui_i18n.js`
  contiene los textos estáticos compartidos y expone `T(es, en)` para los
  textos dinámicos.
- **Documentación:** este archivo está en español y `README.en.md` es su versión
  en inglés. Los mensajes de la web y de consola no dependen del idioma de la
  documentación.

## 13. Licencia

Distribuido bajo licencia MIT. Consulta `LICENSE`.
