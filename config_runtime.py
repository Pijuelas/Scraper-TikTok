#!/usr/bin/env python3
"""Configuración central de Scraper-TikTok.

Lee Data/Parametros/config.json y aplica valores por defecto equivalentes al
comportamiento original del repositorio si el archivo no existe o le faltan
claves. Lo usan tanto los scripts del pipeline como el asistente 'setup'.

Uso desde línea de comandos:
  python config_runtime.py                     # JSON completo
  python config_runtime.py --get seccion.clave # un valor (p. ej. uploader.horizonte_dias)
  python config_runtime.py --modo              # keyword o cuenta
  python config_runtime.py --keywords          # una keyword por línea
  python config_runtime.py --cuentas           # una cuenta (@usuario) por línea
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from urllib.parse import unquote, urlparse

from i18n import tr

BASE_DIR = Path(__file__).resolve().parent
CONFIG_FILE = BASE_DIR / "Data" / "Parametros" / "config.json"

# Valores por defecto conservadores pensados para un canal de YouTube recién
# creado: como máximo 1 subida al día (7/semana). YouTube no publica un límite
# fijo y el margen depende de la antigüedad y confianza del canal, así que es
# preferible empezar despacio y subir el ritmo más adelante si todo va bien.
DEFAULTS = {
    "scraper": {
        # Origen del scraping: "keyword" (búsqueda por tema) o "cuenta" (perfil).
        # Sin valores de ejemplo: el asistente ./setup pide al usuario sus temas
        # o cuentas.
        "modo": "keyword",
        "keywords": [],
        "cuentas": [],
        "videos_por_busqueda": 10,
    },
    "uploader": {
        "videos_por_semana": 7,
        "max_uploads_por_ejecucion": 1,
        "max_subidas_24h": 1,
        "horizonte_dias": 1,
        "slots_por_dia": 1,
        "intervalo_horas": 2,
        "hora_inicio_utc": 12,
        "ventana_dias": 14,
        "max_intentos": 3,
    },
    "downloader": {
        "max_intentos_descarga": 5,
    },
    "web": {
        "puerto": 8080,
    },
}


def locale_sistema() -> str:
    """Devuelve un locale válido (p. ej. es-ES, en-US) según el sistema.

    Se usa para que navegador y scraper se comporten de forma coherente con el
    equipo donde se ejecutan, sin asumir un país concreto. Si no se puede
    detectar, devuelve en-US.
    """
    candidatos = []
    for var in ("LC_ALL", "LC_MESSAGES", "LANG"):
        valor = (os.environ.get(var) or "").strip()
        if valor:
            candidatos.append(valor)
    try:
        import locale as _locale
        loc = _locale.getlocale()[0]
        if loc:
            candidatos.append(loc)
    except Exception:
        pass
    for bruto in candidatos:
        limpio = bruto.split(".")[0].split("@")[0].replace("_", "-")
        if limpio in ("C", "POSIX", ""):
            continue
        if re.fullmatch(r"[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})*", limpio):
            return limpio
    return "en-US"


def zona_horaria_sistema() -> str:
    """Devuelve una zona horaria IANA válida según el sistema (o UTC)."""
    try:
        from zoneinfo import ZoneInfo
    except Exception:
        ZoneInfo = None

    def valida(nombre: str) -> bool:
        if not nombre:
            return False
        if ZoneInfo is None:
            return "/" in nombre or nombre in ("UTC", "GMT")
        try:
            ZoneInfo(nombre)
            return True
        except Exception:
            return False

    tz_env = (os.environ.get("TZ") or "").strip().lstrip(":")
    if valida(tz_env):
        return tz_env
    try:
        ruta = Path("/etc/timezone")
        if ruta.is_file():
            nombre = ruta.read_text(encoding="utf-8", errors="ignore").strip().splitlines()[0]
            if valida(nombre):
                return nombre
    except Exception:
        pass
    try:
        real = Path("/etc/localtime").resolve()
        partes = real.parts
        if "zoneinfo" in partes:
            idx = partes.index("zoneinfo")
            nombre = "/".join(partes[idx + 1:])
            if valida(nombre):
                return nombre
    except Exception:
        pass
    return "UTC"


def normalizar_modo(modo) -> str:
    """Devuelve 'keyword' o 'cuenta' a partir de un valor de configuración."""
    if isinstance(modo, str):
        valor = modo.strip().lower().replace("-", "_")
        if valor in ("cuenta", "cuentas", "account", "accounts", "perfil",
                     "profile", "usuario", "usuarios", "user", "users"):
            return "cuenta"
        if valor in ("keyword", "keywords", "palabra", "palabras",
                     "palabra_clave", "palabras_clave", "tema", "temas",
                     "search", "busqueda", "búsqueda"):
            return "keyword"
    return "keyword"


def normalizar_cuenta(valor) -> str | None:
    """Convierte un usuario, @usuario o URL de perfil en '@usuario' minúscula.

    Devuelve None si el valor no parece una cuenta de TikTok válida.
    """
    if not isinstance(valor, str):
        return None
    texto = valor.strip().strip("\"'").strip()
    if not texto:
        return None

    es_url = "://" in texto or texto.lower().startswith(
        ("tiktok.com", "www.tiktok.com", "m.tiktok.com")
    )
    if es_url:
        try:
            parsed = urlparse(texto if "://" in texto else f"https://{texto}")
            host = (parsed.hostname or "").lower()
        except ValueError:
            return None
        if host != "tiktok.com" and not host.endswith(".tiktok.com"):
            return None
        ruta = unquote(parsed.path or "")
        m = re.search(r"/@([^/?#]+)", ruta)
        if not m:
            return None
        handle = m.group(1)
    else:
        handle = unquote(texto)
        if handle.startswith("@"):
            handle = handle[1:]

    if not re.fullmatch(r"[A-Za-z0-9._]{1,30}", handle):
        return None
    if handle.startswith(".") or handle.endswith(".") or ".." in handle:
        return None
    return "@" + handle.lower()


def normalizar_cuentas(valores) -> list[str]:
    """Normaliza una lista de cuentas, elimina duplicados y valores inválidos."""
    if isinstance(valores, str):
        valores = re.split(r"[,;\n]", valores)
    if not isinstance(valores, (list, tuple, set)):
        return []
    salida: list[str] = []
    vistas: set[str] = set()
    for valor in valores:
        cuenta = normalizar_cuenta(valor)
        if cuenta and cuenta not in vistas:
            vistas.add(cuenta)
            salida.append(cuenta)
    return salida


def _merge(base: dict, override: dict) -> dict:
    result = dict(base)
    if isinstance(override, dict):
        for k, v in override.items():
            if isinstance(v, dict) and isinstance(result.get(k), dict):
                result[k] = _merge(result[k], v)
            else:
                result[k] = v
    return result


def cargar_config() -> dict:
    datos = {}
    if CONFIG_FILE.exists():
        try:
            with open(CONFIG_FILE, encoding="utf-8") as f:
                datos = json.load(f)
        except Exception as e:
            print(tr(
                f"[config_runtime] Aviso: no se pudo leer {CONFIG_FILE}: {e}",
                f"[config_runtime] Warning: could not read {CONFIG_FILE}: {e}",
            ), file=sys.stderr)
            datos = {}
    if not isinstance(datos, dict):
        datos = {}
    cfg = _merge(DEFAULTS, datos)
    scraper = cfg.get("scraper")
    scraper = dict(scraper) if isinstance(scraper, dict) else dict(DEFAULTS["scraper"])
    cfg["scraper"] = scraper
    scraper["modo"] = normalizar_modo(scraper.get("modo"))
    if not isinstance(scraper.get("keywords"), list):
        scraper["keywords"] = []
    scraper["cuentas"] = normalizar_cuentas(scraper.get("cuentas"))
    return cfg


def _get(data: dict, ruta: str):
    actual = data
    for parte in ruta.split("."):
        if isinstance(actual, dict) and parte in actual:
            actual = actual[parte]
        else:
            return None
    return actual


if __name__ == "__main__":
    cfg = cargar_config()
    args = sys.argv[1:]
    if not args:
        print(json.dumps(cfg, ensure_ascii=False, indent=2))
    elif args[0] == "--get" and len(args) == 2:
        val = _get(cfg, args[1])
        if isinstance(val, list):
            print("\n".join(str(x) for x in val))
        elif val is None:
            sys.exit(1)
        else:
            print(val)
    elif args[0] == "--modo":
        print(normalizar_modo(_get(cfg, "scraper.modo")))
    elif args[0] == "--keywords":
        for kw in _get(cfg, "scraper.keywords") or []:
            print(kw)
    elif args[0] == "--cuentas":
        for cuenta in normalizar_cuentas(_get(cfg, "scraper.cuentas") or []):
            print(cuenta)
    else:
        print(tr(
            "Uso: config_runtime.py [--get seccion.clave | --modo | --keywords | --cuentas]",
            "Usage: config_runtime.py [--get section.key | --modo | --keywords | --cuentas]",
        ), file=sys.stderr)
        sys.exit(2)
