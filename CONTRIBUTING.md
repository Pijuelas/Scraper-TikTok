# Contribuir

Gracias por querer mejorar Scraper-TikTok. Antes de enviar un cambio, lee
`README.md` y las reglas para agentes y personas colaboradoras de `AGENTS.md`.

## Entorno de desarrollo

```bash
python3 -m venv venv
venv/bin/pip install -r requirements.txt
venv/bin/python -m playwright install chromium
```

La instalación es nativa con Python y `venv`; Docker no es un requisito del
proyecto. Si añades algún extra opcional de contenedores, mantenlo separado y
sin convertirlo en dependencia obligatoria.

## Comprobaciones antes de enviar un cambio

```bash
python3 -m py_compile config_runtime.py i18n.py error_translator.py telegram_notifier.py login_helper.py Scraper.py Downloader.py subir_youtube.py Podador.py server.py setup
bash -n run_scraper.sh run_downloader.sh run_uploader.sh
node --check ui_i18n.js
python3 -m json.tool Data/Parametros/errores.json > /dev/null
python3 setup --show
./run_scraper.sh   # sin keywords configuradas debe avisar y salir sin error
python3 -m unittest discover -s tests -v
```

Las mismas comprobaciones se ejecutan en GitHub Actions.

## Reglas básicas

- No incluyas en Git cookies, tokens, `Credenciales/`, `Data/Parametros/config.json`,
  `Data/Parametros/upload_schedule.json`, `Data/*.json` de usuario, `Videos/`,
  logs ni perfiles de navegador.
- No pidas ni muestres contraseñas, códigos 2FA ni cookies reales en pruebas,
  incidencias o conversaciones.
- Mantén los límites conservadores para canales de YouTube nuevos salvo
  petición explícita y documentada.
- No añadas nombres de creadores, temas o cuentas de ejemplo ni supuestos de
  país, idioma o zona horaria en la interfaz, los valores por defecto ni la
  documentación. Prueba tanto el modo `keyword` como el modo `cuenta`.
- Actualiza `README.md`, `README.en.md` y `SKILL.md` cuando cambie el
  comportamiento visible o el flujo de instalación.
- Todo texto visible para el usuario (consola, web, setup y errores) debe
  mantener las versiones en español e inglés; usa `i18n.py` (`tr(es, en)`) en
  Python y `ui_i18n.js` (`T(es, en)`) en la web.
- No hagas commit ni push de cambios ajenos sin autorización.
