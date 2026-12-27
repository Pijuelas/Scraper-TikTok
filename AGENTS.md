# AGENTS.md — Directrices para agentes de IA en Scraper-TikTok

Este archivo resume las reglas permanentes del repositorio. Si eres un agente
de IA y el usuario te pide **instalar o configurar** el proyecto, sigue además
`SKILL.md` (guía paso a paso, incluido el login en servidores sin pantalla).

## 1. Qué es este proyecto

Pipeline en Python para Linux:

```
Scraper.py (TikTok: keyword o cuenta) → server.py + tiktok-curator.html (curación web)
→ Downloader.py (yt-dlp) → subir_youtube.py (Playwright → YouTube Studio)
```

El scraper puede buscar vídeos por palabra clave (`scraper.modo="keyword"`,
lista `scraper.keywords`) o por cuenta de TikTok (`scraper.modo="cuenta"`,
lista `scraper.cuentas` normalizada como `@usuario`). Cada fuente guarda su
propio JSON en `Data/` (`Data/<Keyword>.json` o `Data/@usuario.json`) y el
resto del pipeline los trata igual.

Los scripts de arranque (`run_scraper.sh`, `run_downloader.sh`,
`run_uploader.sh`) leen los límites y opciones de
`Data/Parametros/config.json`. El asistente canónico de configuración es
`./setup`.

- **Clasificación simple:** todo vídeo con `status: "approved"` entra en la
  cola de descarga y subida. La web no tiene sistema de etiquetas. Los JSON
  nuevos no guardan etiquetas (`tags` por vídeo ni `_tags` raíz) ni los campos
  `creator_name`, `thumbnail`, `review_date`, `scraped_at` ni `notes`; las webs
  los eliminan de archivos antiguos al cargar y guardar/exportar.

## 2. Reglas de configuración y seguridad

1. **Configuración central:** `Data/Parametros/config.json` es la fuente de
   verdad en tiempo de ejecución. Sus valores por defecto viven en
   `config_runtime.py` (`DEFAULTS`) y deben mantenerse sincronizados con
   `setup`, `run_scraper.sh`, `run_uploader.sh`, `README.md` y `SKILL.md`.
2. **Nunca versionar secretos ni datos locales:** `Credenciales/`, cookies
   (`*_cookies.json`), `Data/*.json` de usuario, `config.json`,
   `upload_schedule.json`, `venv/`, `Videos/`, logs, perfiles de navegador y
   backups están ignorados por Git. No usar `git add -f` con ellos ni mostrar
   su contenido en respuestas o logs.
3. **Cookies:** se guardan con permisos `0600`, filtradas al dominio del
   servicio y ordenadas. Cualquier cambio en `save_cookies` debe conservar
   filtrado, orden y permisos. El login automático se lanza con
   `Scraper.py --login` y `subir_youtube.py --login`.
4. **Sin credenciales en el chat:** no pidas contraseñas, códigos 2FA ni
   cookies al usuario. Él inicia sesión en el navegador o en la web local.
5. **Cambios destructivos:** no borrar archivos de usuario ni datos de
   `Data/*.json` sin copia previa y confirmación. Antes de tocar algo sensible,
   comprobar dependencias y hacer copia de seguridad.

## 3. Límites de subida a YouTube (canal nuevo)

- Los valores por defecto deben ser conservadores para un canal recién creado:
  **1 subida/día** (`videos_por_semana=7`, `max_subidas_24h=1`,
  `slots_por_dia=1`, `max_uploads_por_ejecucion=1`, `intervalo_horas=2`,
  `hora_inicio_utc=12`, `ventana_dias=14`, `horizonte_dias=1`,
  `max_intentos=3`).
- YouTube no publica un cupo diario fijo y depende de la antigüedad/confianza
  del canal. No afirmes cifras oficiales exactas ni prometas que no habrá
  baneos; explica que es una configuración conservadora para reducir riesgos.
- Si se cambian defaults o validaciones, mantener el aviso de `./setup` cuando
  el usuario supere los límites recomendados para canales nuevos. No subir los
  defaults sin petición explícita del usuario.
- No debe haber keywords, cuentas ni nombres de creadores de ejemplo en
  defaults, scripts, documentación ni UI. `run_scraper.sh` no debe caer a una
  lista fija si la lista activa (`keywords` o `cuentas`) está vacía: debe
  avisar y salir. Al cambiar de modo en `./setup`, conservar ambas listas.
  Aceptar `@usuario`, `usuario` o URL de perfil de TikTok y guardar las cuentas
  normalizadas como `@usuario` en minúsculas, sin duplicados.
- En `./setup`, el bloque de subidas debe ser comprensible para un novato:
  - Preguntar «Subidas por día» y solo pedir «Horas entre subidas» si hay más
    de una subida diaria; con 1 subida/día no se pregunta ni se valida hueco
    posterior. La última subida del día debe cumplir
    `inicio + horas entre subidas × (subidas por día − 1) < 24`.
  - «Días a cubrir por ejecución (además de hoy)», «Máximo de subidas por
    ejecución» y «Máximo de subidas en 24 h» van en un bloque opcional de
    ajustes avanzados (por defecto responder No). En modo normal derivar
    `max_uploads_por_ejecucion = max_subidas_24h = slots_por_dia` y
    `horizonte_dias = 1`.
  - Aclarar que «Máximo de subidas por ejecución» no son reintentos (esos son
    «Intentos por vídeo») y que «Máximo de subidas en 24 h» es un freno extra
    distinto de las subidas por día y del cupo semanal.
  - El aviso de canal nuevo debe usar etiquetas legibles, no claves técnicas
    crudas como `max_uploads_por_ejecucion`.

## 4. Interfaz global (sin supuestos locales)

- No hardcodear países, ciudades, husos horarios ni locales (`es-ES`,
  `Europe/Madrid`, ejemplos «en Madrid», etc.).
- Usar `locale_sistema()` y `zona_horaria_sistema()` de `config_runtime.py`
  para el navegador (scraper y uploader) con fallback `en-US`/`UTC`.
- Las horas de programación se guardan en UTC. `setup` debe mostrar la
  equivalencia local dinámica según el equipo del usuario, sin asumir país.
- Los mensajes y la documentación pueden estar en español (idioma del
  proyecto), pero deben ser comprensibles para cualquier país y usuario.

## 5. Login con y sin interfaz gráfica

- Módulo compartido: `login_helper.py`. Mantener compatibilidad con ambos
  escenarios:
  - **Escritorio con pantalla:** Chrome/Chromium visible vía CDP y `Enter` en
    terminal.
  - **Servidor sin pantalla / SSH:** `preparar_entorno_login()` arranca Xvfb si
    existe o marca `headless` (Chromium `--headless=new`); `ejecutar_login_web()`
    sirve una página local en el puerto `8765` (o `LOGIN_WEB_PORT`) con token
    aleatorio, capturas JPEG, clic, texto, teclas, scroll, atrás, recargar y
    botón «✓ He terminado». Al terminar extrae las cookies por CDP.
- Respetar `LOGIN_FORCE_WEB`, `LOGIN_PUBLIC_HOST`, `LOGIN_PUBLIC_PORT` y
  `LOGIN_WEB_TIMEOUT`. El token no debe registrarse en logs innecesarios ni
  quedar accesible sin él. Mantener el bind por defecto `0.0.0.0` para permitir
  acceso desde la LAN y documentar el túnel SSH como alternativa.
- No bloquear la configuración porque no haya `DISPLAY`: el login debe
  gestionarse automáticamente.
- En `do_login`, si falla el puerto CDP o la extracción de cookies, cerrar
  siempre el proceso del navegador y Xvfb (context managers / `finally`).

## 6. Convenciones de código

- **Instalación nativa:** el proyecto se instala con Python, `venv` y
  `systemd`. Docker y los contenedores no son requisitos; no convertir extras
  de contenedores en dependencias obligatorias ni asumir rutas de desarrollo.
- Las plantillas `systemd/` usan `TU_USUARIO` y `/home/TU_USUARIO/...`; no
  incluir usuarios, rutas personales, IPs privadas concretas ni datos del
  mantenedor en el repositorio.
- Python 3.10+, biblioteca estándar + dependencias de `requirements.txt`.
- Nombres de archivos y variables del proyecto siguen el estilo existente
  (`config_runtime.py`, `subir_youtube.py`, etc.); los mensajes de usuario y
  comentarios están en español.
- Preferir cambios pequeños, claros y comprobables. Evitar rebustez innecesaria
  o dependencias nuevas sin justificación.
- Mantener ejecutables `setup` y los `run_*.sh`. En `setup`, preservar el orden
  de secciones, la confirmación antes de guardar, la escritura atómica de
  `config.json` y los permisos `0600` de Telegram.
- Actualizar la documentación (`README.md`, `SKILL.md`, este archivo y los
  comentarios de ayuda) cuando cambie el comportamiento visible o los valores
  por defecto.

## 7. Validación mínima antes de dar por terminado un cambio

1. `python3 -m py_compile config_runtime.py login_helper.py Scraper.py subir_youtube.py setup`
2. `bash -n run_scraper.sh run_downloader.sh run_uploader.sh`
3. `./setup --show` devuelve JSON válido con los defaults esperados.
4. `./setup` acepta valores por defecto y guarda `config.json`; probar también
   un valor no por defecto y avisar de límites altos.
5. Comprobar `run_scraper.sh` con `keywords=[]` y en modo `cuenta` con
   `cuentas=[]` (avisa y no usa nombres fijos), y ejecutar
   `python3 -m unittest discover -s tests -v`.
6. Probar el login remoto al menos a nivel de servidor web local: la URL con
   token responde 200, el frame JPEG se genera y el botón «done» guarda
   cookies; con `LOGIN_WEB_PORT` alternativo si el puerto está ocupado.
7. No probar logins reales con cuentas del usuario sin su permiso. Si no se
   puede validar una cuenta real, indicarlo.
8. Revisar `git status` y el diff; no hacer commit ni push sin autorización.

## 8. Comunicación con el usuario

- Explicar qué se ha hecho, qué se ha probado y qué queda pendiente o sin
  validar.
- No presentar propuestas o ejemplos como reglas permanentes.
- Pedir confirmación antes de instalar paquetes del sistema, configurar
  `systemd`, cambiar límites por encima de los recomendados o publicar el
  repositorio.
