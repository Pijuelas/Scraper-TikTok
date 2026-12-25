"""Soporte de idioma (español / inglés) para mensajes de consola y web.

El idioma se detecta del locale del sistema mediante ``locale_sistema()``:
español si empieza por ``es``; inglés en cualquier otro caso. Se puede forzar
con la variable de entorno ``TIKTOK_LANG=es`` o ``TIKTOK_LANG=en``.
"""
from __future__ import annotations

import os

_idioma_cache: str | None = None


def _detectar_idioma() -> str:
    for var in ("TIKTOK_LANG",):
        valor = (os.environ.get(var) or "").strip().lower()
        if valor.startswith("es"):
            return "es"
        if valor.startswith("en"):
            return "en"
    try:
        from config_runtime import locale_sistema
        loc = locale_sistema().lower()
    except Exception:
        loc = "en-us"
    return "es" if loc.startswith("es") else "en"


def idioma_actual() -> str:
    """Devuelve 'es' o 'en' según TIKTOK_LANG o el locale del sistema."""
    global _idioma_cache
    if _idioma_cache is None:
        _idioma_cache = _detectar_idioma()
    return _idioma_cache


def reiniciar_idioma() -> None:
    """Olvida el idioma detectado (útil en pruebas o tras cambiar el entorno)."""
    global _idioma_cache
    _idioma_cache = None


def tr(es: str, en: str) -> str:
    """Devuelve el texto en español o inglés según el idioma actual."""
    return en if idioma_actual() == "en" else es


def idioma_desde_accept_language(cabecera: str | None) -> str:
    """Elige 'es' o 'en' a partir de una cabecera Accept-Language."""
    if not cabecera:
        return "en"
    for parte in cabecera.split(","):
        codigo = parte.split(";")[0].strip().lower()
        if codigo.startswith("es"):
            return "es"
        if codigo.startswith("en"):
            return "en"
    return "en"
