"""
Traductor de errores técnicos a mensajes claros en español, listos para
Telegram (HTML). Usa las plantillas de Data/Parametros/errores.json.

Compartido por Scraper.py, Downloader.py y subir_youtube.py — los tres
scripts del pipeline de TikTok → YouTube.

Cómo funciona:
  - Cada entrada de errores.json tiene "patron" (subcadena a buscar,
    sin distinguir mayúsculas/minúsculas), "mensaje" y "solucion".
  - Se usa la primera entrada cuyo "patron" aparezca dentro del texto
    de error recibido.
  - La entrada con patron == "defecto" no se busca como subcadena: es
    el mensaje de último recurso cuando ninguna otra plantilla encaja.
  - "mensaje" puede incluir el placeholder {error}, que se sustituye
    por el texto de error original (recortado).
"""

import json
from pathlib import Path
from typing import Any, Dict, List

BASE_DIR = Path(__file__).resolve().parent
ERRORES_FILE = BASE_DIR / "Data" / "Parametros" / "errores.json"

_DEFECTO = {
    "mensaje": "⚠️ Error desconocido: {error}",
    "solucion": "Revisa los logs para más detalles.",
}


class ErrorTranslator:
    def __init__(self, errores_file: Path = ERRORES_FILE):
        self.errores_file = errores_file
        self._patrones: List[Dict[str, Any]] = []
        self._defecto: Dict[str, Any] = _DEFECTO
        self._cargar()

    def _cargar(self) -> None:
        if not self.errores_file.exists():
            return
        try:
            with open(self.errores_file, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            return
        for entrada in data.get("errores", []):
            patron = entrada.get("patron", "")
            if patron.lower() == "defecto":
                self._defecto = entrada
            elif patron:
                self._patrones.append(entrada)

    def _buscar(self, error: str) -> Dict[str, Any]:
        error_lower = error.lower()
        for entrada in self._patrones:
            if entrada["patron"].lower() in error_lower:
                return entrada
        return self._defecto

    def traducir_para_telegram(self, error: str, video_title: str = "", fuente: str = "") -> str:
        """
        Construye un mensaje HTML listo para enviar a Telegram.

        - error: texto crudo del error (excepción, stderr de yt-dlp, log...).
        - video_title: título del vídeo afectado, si el error es sobre uno concreto.
        - fuente: qué script/etapa lo generó (p.ej. "Scraper", "Downloader",
          "Uploader"), para saber de un vistazo qué falló en el pipeline.
        """
        entrada = self._buscar(error)
        try:
            mensaje = entrada.get("mensaje", _DEFECTO["mensaje"]).format(error=error[:200])
        except (KeyError, IndexError):
            mensaje = entrada.get("mensaje", _DEFECTO["mensaje"])
        solucion = entrada.get("solucion", _DEFECTO["solucion"])

        partes = []
        if fuente:
            partes.append(f"🏷️ <b>{fuente}</b>")
        if video_title:
            partes.append(f"📹 <b>{video_title[:80]}</b>")
        partes.append(mensaje)
        partes.append(f"<b>Solución:</b> {solucion}")
        return "\n".join(partes)


# Instancia compartida — recarga errores.json una sola vez al importar el módulo.
translator = ErrorTranslator()
