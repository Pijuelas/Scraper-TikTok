---
name: instalar-scraper-tiktok
description: Instala, configura y explica el proyecto Scraper-TikTok (búsqueda en TikTok por palabra clave o por cuenta, curación web, descarga y subida programada a YouTube). Úsala cuando el usuario pida instalar, configurar, actualizar o resolver problemas de este repositorio, especialmente si usa un servidor Linux sin pantalla o si es nuevo en YouTube.
---

# Skill: instalar y configurar Scraper-TikTok

## Para qué sirve esta skill

Guía a un agente de IA para dejar funcionando **Scraper-TikTok** en el equipo
del usuario y explicárselo con palabras sencillas. El proyecto:

1. Busca vídeos en TikTok por temas (keywords) o por cuenta de TikTok y los
   guarda en `Data/`.
2. Ofrece una web local de curación para aprobar o rechazar vídeos.
3. Descarga los aprobados con `yt-dlp`.
4. Los sube o programa en YouTube Studio con Playwright.
5. Programa las subidas con límites conservadores para evitar problemas en
   canales nuevos.

No inventes funciones que el proyecto no tenga ni prometas resultados que no
se puedan comprobar. Si algo no se puede validar en el entorno del usuario
(por ejemplo, un login real con su cuenta), dilo claramente.

## Reglas importantes antes de empezar

- **No pidas ni manejes contraseñas.** El usuario inicia sesión él mismo en el
  navegador o en la página web de login remoto. Nunca pidas que pegue
  contraseñas, códigos 2FA ni cookies en el chat.
- **Nunca subas a Git** `Credenciales/`, cookies, `config.json`, `venv/`,
  vídeos ni logs. Están en `.gitignore`; no los fuerces con `git add -f`.
- **No cambies los límites seguros por tu cuenta.** El valor por defecto es
  **1 subida al día** para un canal nuevo. Si el usuario quiere más, explícale
  el riesgo y que lo haga poco a poco con `./setup`.
- **No hay keywords, cuentas ni nombres de creadores de ejemplo.** Pregunta al
  usuario si quiere buscar por palabra clave o por cuenta de TikTok, y qué
  temas o cuentas quiere usar; no impongas nombres de creadores ni temas
  locales.
- **Aprobar es suficiente para subir.** En la web de curación, cualquier vídeo
  aprobado entra en la cola de descarga y subida. La web no tiene etiquetas ni
  gestor de tags: no indiques al usuario que cree etiquetas ni menciones
  `Upload Automatico`.
- **Funciona en cualquier país.** No asumas España, Madrid, `es-ES` ni una
  zona horaria concreta. La hora se configura en UTC y el asistente muestra la
  equivalencia local del equipo.
- **Login en servidor sin pantalla:** debe funcionar automáticamente con la
  página web local del puerto `8765` o con Chromium headless. No le digas al
  usuario que necesita un escritorio gráfico.
- **Instalación nativa, sin Docker:** no necesitas Docker ni contenedores.
  El flujo canónico es clonar o copiar el proyecto, crear el `venv` y ejecutar
  `./setup`. No pidas Docker ni des por hecho que existe un sandbox.
- **Idioma:** responde y documenta en el idioma del usuario (en español si
  habla español), con explicaciones claras y sin jerga innecesaria. La consola,
  `./setup`, los errores y la web detectan español/inglés automáticamente; en
  scripts se puede forzar con `TIKTOK_LANG=es` o `TIKTOK_LANG=en`, y en la web
  hay un botón `EN` / `ES`. La documentación está en `README.md` (español) y
  `README.en.md` (inglés).

## Flujo de instalación paso a paso

### 1. Revisar el entorno

Comprueba:

```bash
python3 --version
ffmpeg -version
ffprobe -version
google-chrome --version || chromium --version || chromium-browser --version
```

- Se recomienda Linux con Python 3.10 o superior (probado con Debian 13 y
  Raspberry Pi OS).
- Si falta `ffmpeg`/`ffprobe`: instálalo con el gestor de paquetes del sistema
  (por ejemplo `sudo apt install ffmpeg`). Pide autorización antes de instalar
  paquetes del sistema.
- No hace falta Chrome del sistema: Playwright puede instalar su Chromium.

### 2. Preparar el proyecto

Si el repositorio ya está copiado o clonado, sitúate en su carpeta. Si el
usuario te dio una carpeta, respeta su ubicación. No hace falta Docker ni
ningún contenedor; se usa un entorno virtual de Python:

```bash
python3 -m venv venv
venv/bin/pip install -r requirements.txt
venv/bin/python -m playwright install chromium
```

Si faltan librerías del sistema para Chromium:

```bash
venv/bin/python -m playwright install-deps chromium
```

(esto usa `sudo`; explica antes que puede pedir contraseña).

Verifica que existe `setup` y que es ejecutable; si no:

```bash
chmod +x setup run_scraper.sh run_downloader.sh run_uploader.sh
```

### 3. Ejecutar el asistente `./setup`

Ejecuta:

```bash
./setup
```

El asistente pide los datos en el idioma del sistema (español o inglés) y trae
valores por defecto seguros. Si el usuario te pidió instalar con los valores
recomendados, indícale que pulse **Enter** en todo salvo en el modo y la lista
de temas o cuentas que elija, donde debe escribir los suyos.

Guía al usuario sobre cada bloque:

1. **Búsqueda en TikTok**
   - *Modo*: el asistente pregunta primero si quiere scrapear por palabra
     clave (`keyword`) o por cuenta de TikTok (`cuenta`). Pregunta al usuario
     cuál prefiere; puede cambiarlo cuando quiera con `./setup`.
   - Si elige *keyword*: pide *Keywords*, temas o palabras clave separados por
     comas; cada keyword guarda su propio `Data/<Keyword>.json`. Ejemplo
     genérico para explicar el formato: `recetas veganas, manualidades` (son
     ejemplos solo para explicar, no valores impuestos; pide al usuario los
     suyos). *Vídeos por búsqueda*: `10` por defecto.
   - Si elige *cuenta*: pide *Cuentas* (`@usuario`, `usuario` o la URL del
     perfil `https://www.tiktok.com/@usuario`), separadas por comas; cada una
     guarda su propio `Data/@usuario.json`. *Vídeos por cuenta*: `10` por
     defecto.
   - Al cambiar de modo, el asistente conserva la lista del otro modo; no se
     pierden las keywords ni las cuentas ya configuradas.
   - Con `./run_scraper.sh` se scrapea la lista del modo activo. `Downloader.py`,
     la web y el uploader tratan igual `Data/<Keyword>.json` y
     `Data/@usuario.json`.
2. **Subidas a YouTube**
   - Valores seguros para canal nuevo: `7` vídeos/semana, `1` subida/día a
     las `12:00 UTC`, ventana `14` días y `3` intentos. Con 1 subida al día
     **no se pregunta** «Horas entre subidas».
   - Al llegar a «¿Cambiar los ajustes avanzados de subidas?», lo normal es
     responder **No** (pulsa Enter): el asistente calcula topes de `1` por
     ejecución y `1` en 24 h, y cubre `1` día además de hoy. Solo responde
     **Sí** si el usuario quiere afinar esos límites; explícale que «Máximo de
     subidas por ejecución» no son reintentos (los reintentos están en
     «Intentos por vídeo») y que «Máximo de subidas en 24 h» es un freno extra
     distinto del cupo semanal y de las subidas por día.
   - Explica que **YouTube no publica un número fijo de subidas diarias** y que
     un canal recién creado tiene menos margen; por eso el proyecto empieza con
     **1 subida al día**. Si el usuario intenta poner más, el asistente avisará.
   - La hora de inicio está en **UTC**. El asistente muestra a qué hora local
     equivale según la zona horaria del equipo; si el público está en otro país,
     el usuario puede ajustarla.
3. **Descarga de vídeos**: `5` intentos por defecto.
4. **Web de curación**: puerto `8080` por defecto. Si está ocupado, el usuario
   puede cambiarlo.
5. **Telegram (opcional)**: si no tiene `bot_token` y `chat_id`, pulsa Enter
   para omitir. Puede configurarlo después.

Al guardar, `./setup` intenta iniciar sesión en TikTok y YouTube
automáticamente.

### 4. Login de TikTok y YouTube (escritorio o servidor sin pantalla)

El login lo hace el propio proyecto: no pidas cookies a mano.

- **Si el equipo tiene pantalla** (escritorio o sesión remota con navegador):
  se abre Chrome/Chromium. El usuario inicia sesión con normalidad y pulsa
  **Enter** en la terminal cuando termine.
- **Si es un servidor Linux sin pantalla (SSH, Raspberry Pi, VPS):**
  el script arranca solo Xvfb si existe o Chromium en modo headless, y muestra
  en la terminal una dirección similar a:
  `http://<IP-del-equipo>:8765/?token=...`
  El usuario debe abrir esa dirección en el móvil u ordenador conectado a la
  misma red Wi-Fi/LAN. En la página verá la pantalla del navegador del servidor:
  - toca la imagen para hacer clic;
  - escribe en la caja de texto y pulsa «Escribir»;
  - usa los botones Enter, Tab, Borrar, Esc, Recargar, Atrás y scroll;
  - al terminar el login pulsa **«✓ He terminado / Done»**.

Si la dirección no carga desde el móvil:
- verifica que ambos equipos están en la misma red;
- comprueba el firewall del servidor (puerto `8765`);
- alternativa: túnel SSH desde el ordenador del usuario:
  ```bash
  ssh -L 8765:127.0.0.1:8765 usuario@servidor
  ```
  y abrir `http://127.0.0.1:8765/?token=...` con el token que muestra la
  terminal.

No compartas el token en capturas públicas ni en chats ajenos; es temporal y
solo vive mientras dura el login (caduca a los 30 minutos).

Al acabar, verifica sin mostrar cookies ni tokens:

```bash
venv/bin/python Scraper.py --check-login
venv/bin/python subir_youtube.py --status
```

Deben existir `Credenciales/tiktok_cookies.json` y
`Credenciales/youtube_cookies.json` con permisos restringidos. No muestres su
contenido. Si falla o caduca, el usuario puede repetir el login con:

```bash
./setup --relogin
```

(nota: `--relogin` vuelve a pasar por el asistente y después fuerza ambos
logins).

### 5. Explicar cómo se usa

Resume al usuario, en lenguaje sencillo:

1. **Configurar**: `./setup` (cambiar modo, keywords o cuentas, límites,
   puerto, Telegram…).
2. **Buscar vídeos**: `./run_scraper.sh` (usa el modo y la lista configurados),
   `venv/bin/python Scraper.py "tema"` o
   `venv/bin/python Scraper.py --cuenta @usuario`.
3. **Aprobar vídeos**: abrir `http://<ip-del-equipo>:8080` en el navegador o
   móvil y aprobar/rechazar.
4. **Descargar aprobados**: `./run_downloader.sh` o `venv/bin/python Downloader.py`.
5. **Subir a YouTube**: `./run_uploader.sh` o `venv/bin/python subir_youtube.py`.
6. **Automatizar**: instalar los timers de `systemd/` (sección 6 del README)
   ajustando usuario y ruta. Pregunta antes de tocar servicios del sistema.

Recuérdale los límites seguros: al principio **1 subida al día**; si el canal
es nuevo, no subir el ritmo de golpe; si YouTube limita o rechaza subidas,
bajar límites o pausar unos días.

### 6. Comprobaciones finales

- `./setup --show` muestra un JSON válido con los valores esperados.
- `Host:port` de la web responde: si el servidor está levantado,
  `curl -I http://127.0.0.1:8080/` debe devolver `200`.
- Las cookies existen y son válidas (sin enseñar su contenido).
- No hay cambios accidentales en Git que incluyan secretos:
  `git status --short`.
- Si pruebas subidas reales, avisa de que consumen cupo del canal.

## Problemas frecuentes y cómo resolverlos

- **No encuentra Chrome/Chromium:** ejecuta
  `venv/bin/python -m playwright install chromium` (el código usa como último
  recurso el Chromium de Playwright).
- **No hay pantalla / error de DISPLAY:** no instales un escritorio; vuelve a
  lanzar el login y usa la página web del puerto `8765` o el túnel SSH.
- **El asistente no acepta la lista activa vacía:** es intencional; en modo
  `keyword` pide al usuario que escriba al menos un tema y en modo `cuenta` al
  menos una cuenta válida. La lista del otro modo se conserva.
- **Una cuenta no devuelve vídeos:** comprueba que existe, es pública, tiene
  publicaciones y que `@usuario` está bien escrito; revisa los logs o prueba
  `venv/bin/python Scraper.py --cuenta @usuario --headed`.
- **Puerto 8080 u 8765 ocupado:** cambia el puerto de la web en `./setup`; para
  el login remoto usa `LOGIN_WEB_PORT=8766` antes de ejecutar el comando.
- **Sesión caducada o sin cookies:** `./setup --relogin`.
- **Error de `yt-dlp`:** instala/actualiza con
  `venv/bin/pip install -U "yt-dlp[default]"`.
- **La web de curación no carga:** confirma que el proceso `server.py` está
  activo y que el puerto configurado no está bloqueado por el firewall.

## Cómo explicárselo al usuario

- Habla claro y ve por pasos; no sueltes todos los comandos de golpe sin
  explicar para qué sirve cada uno.
- Distingue entre lo que has comprobado y lo que no. Si no has podido probar
  un login real con su cuenta, dilo y pide que lo complete él.
- Pide confirmación antes de instalar paquetes del sistema, tocar `systemd`,
  cambiar límites por encima de los seguros o hacer operaciones con `sudo`.
- Al terminar, entrega un resumen corto: qué se instaló, qué valores quedaron,
  cómo iniciar sesión de nuevo y cómo abrir la web de curación.
