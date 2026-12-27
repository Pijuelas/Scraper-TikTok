"""Pruebas de las fuentes keyword/cuenta sin Playwright ni red.

Se ejecutan con la biblioteca estándar:
  python3 -m unittest discover -s tests -v
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
if str(BASE) not in sys.path:
    sys.path.insert(0, str(BASE))

# Stubs mínimos para importar Scraper.py en entornos sin Playwright instalado.
try:
    import playwright.sync_api  # noqa: F401
except Exception:
    _pw = types.ModuleType("playwright")
    _sync_api = types.ModuleType("playwright.sync_api")

    class _PWTimeout(Exception):
        pass

    _sync_api.sync_playwright = lambda: None
    _sync_api.TimeoutError = _PWTimeout
    _pw.sync_api = _sync_api
    sys.modules.setdefault("playwright", _pw)
    sys.modules.setdefault("playwright.sync_api", _sync_api)

import config_runtime
import Scraper


class FakePage:
    def __init__(self, evaluate_result=None):
        self.handlers = {}
        self._evaluate_result = evaluate_result

    def on(self, event, callback):
        self.handlers[event] = callback

    def evaluate(self, script):
        return self._evaluate_result


class FakeResponse:
    def __init__(self, url, payload, status=200):
        self.url = url
        self.status = status
        self._payload = payload

    def json(self):
        return self._payload


def _video(vid, uid=None):
    return {
        "id": vid,
        "desc": f"vídeo {vid}",
        "video": {"id": vid},
        "author": {"uniqueId": uid} if uid else {},
        "stats": {"playCount": 1, "diggCount": 2},
        "createTime": 1700000000,
    }


class ConfigRuntimeTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self._original = config_runtime.CONFIG_FILE
        config_runtime.CONFIG_FILE = Path(self._tmp.name) / "config.json"

    def tearDown(self):
        config_runtime.CONFIG_FILE = self._original

    def _escribir(self, data):
        config_runtime.CONFIG_FILE.write_text(json.dumps(data), encoding="utf-8")

    def test_defaults_sin_config(self):
        cfg = config_runtime.cargar_config()
        self.assertEqual(cfg["scraper"]["modo"], "keyword")
        self.assertEqual(cfg["scraper"]["keywords"], [])
        self.assertEqual(cfg["scraper"]["cuentas"], [])
        self.assertEqual(cfg["scraper"]["videos_por_busqueda"], 10)

    def test_normalizar_cuenta(self):
        casos = {
            "@Usuario": "@usuario",
            "usuario": "@usuario",
            "https://www.tiktok.com/@Usuario": "@usuario",
            "https://www.tiktok.com/@usuario/video/123456": "@usuario",
            "www.tiktok.com/@user.name_1?lang=es": "@user.name_1",
            "https://m.tiktok.com/@otra": "@otra",
        }
        for entrada, esperado in casos.items():
            with self.subTest(entrada=entrada):
                self.assertEqual(config_runtime.normalizar_cuenta(entrada), esperado)

        for invalido in (
            "", "   ", "dos palabras", "a/b", "../x", "@",
            "https://example.com/@usuario", "https://www.tiktok.com/@",
            "@..", "a" * 31, None,
        ):
            with self.subTest(invalido=invalido):
                self.assertIsNone(config_runtime.normalizar_cuenta(invalido))

    def test_normalizar_cuentas_sin_duplicados(self):
        self.assertEqual(
            config_runtime.normalizar_cuentas([
                "@Usuario", "https://www.tiktok.com/@usuario/", "otra",
                "mal usuario",
            ]),
            ["@usuario", "@otra"],
        )
        self.assertEqual(config_runtime.normalizar_cuentas("@Uno, @dos"), ["@uno", "@dos"])

    def test_normalizar_modo(self):
        for valor in ("cuenta", "CUENTA", "account", "perfil", " usuario "):
            self.assertEqual(config_runtime.normalizar_modo(valor), "cuenta")
        for valor in ("keyword", "keywords", "palabra clave", "tema", "", None):
            self.assertEqual(config_runtime.normalizar_modo(valor), "keyword")

    def test_config_legacy_y_normalizacion(self):
        self._escribir({"scraper": {"keywords": ["tema"], "videos_por_busqueda": 5}})
        cfg = config_runtime.cargar_config()
        self.assertEqual(cfg["scraper"]["modo"], "keyword")
        self.assertEqual(cfg["scraper"]["keywords"], ["tema"])
        self.assertEqual(cfg["scraper"]["cuentas"], [])
        self.assertEqual(cfg["scraper"]["videos_por_busqueda"], 5)

        self._escribir({"scraper": {
            "modo": "CUENTA",
            "cuentas": ["@Usuario", "https://www.tiktok.com/@usuario/", "@otra"],
        }})
        cfg = config_runtime.cargar_config()
        self.assertEqual(cfg["scraper"]["modo"], "cuenta")
        self.assertEqual(cfg["scraper"]["cuentas"], ["@usuario", "@otra"])
        self.assertEqual(cfg["scraper"]["keywords"], [])


class ScraperHelpersTests(unittest.TestCase):
    def test_urls(self):
        self.assertEqual(
            Scraper.url_busqueda("baile viral"),
            "https://www.tiktok.com/search?q=baile%20viral&type=video",
        )
        self.assertEqual(
            Scraper.url_busqueda("a&b"),
            "https://www.tiktok.com/search?q=a%26b&type=video",
        )
        self.assertEqual(
            Scraper.url_perfil("@Usuario"),
            "https://www.tiktok.com/@usuario",
        )
        with self.assertRaises(ValueError):
            Scraper.url_perfil("no valido")

    def test_interceptar_cuenta_item_list(self):
        page = FakePage()
        captured = Scraper.setup_network_intercept(page, modo="cuenta", cuenta="@usuario")
        cb = page.handlers["response"]

        cb(FakeResponse(
            "https://www.tiktok.com/api/post/item_list/?cursor=0",
            {"itemList": [_video("1", "usuario"), _video("2", "otro")], "hasMore": True},
        ))
        cb(FakeResponse(
            "https://www.tiktok.com/api/post/item_list/",
            {"itemList": []},
        ))
        cb(FakeResponse(
            "https://www.tiktok.com/api/search/general/full/?q=x",
            {"data": [_video("3", "usuario")]},
        ))
        self.assertEqual([item["id"] for item in captured], ["1"])

    def test_interceptar_keyword_search(self):
        page = FakePage()
        captured = Scraper.setup_network_intercept(page, modo="keyword")
        cb = page.handlers["response"]

        cb(FakeResponse(
            "https://www.tiktok.com/api/search/general/full/?q=x",
            {"data": [
                {"type": 1, "item": _video("9", "creador")},
                {"type": 4, "user": {}},
            ]},
        ))
        cb(FakeResponse(
            "https://www.tiktok.com/api/post/item_list/",
            {"itemList": [_video("8", "usuario")]},
        ))
        ids = [it.get("id") or it.get("item", {}).get("id") for it in captured]
        self.assertEqual(ids, ["9"])

    def test_ssr_perfil(self):
        payload = {
            "__DEFAULT_SCOPE__": {
                "webapp.user-detail": {
                    "itemList": [_video("123", "usuario")],
                },
            },
        }
        self.assertEqual(
            [item["id"] for item in Scraper.extract_profile_ssr(FakePage(json.dumps(payload)))],
            ["123"],
        )
        self.assertEqual(Scraper.extract_profile_ssr(FakePage(None)), [])
        self.assertEqual(Scraper.extract_profile_ssr(FakePage("{json roto")), [])

    def test_normalize_api_item_con_autor_por_defecto(self):
        norm = Scraper.normalize_api_item(
            _video("55"), default_creator="@Usuario",
        )
        self.assertEqual(norm["url"], "https://www.tiktok.com/@usuario/video/55")
        self.assertEqual(norm["creator_id"], "usuario")
        self.assertEqual(norm["id"], "55")

    def test_save_results_cuenta_deduplica(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "Data" / "@usuario.json"
            Scraper.save_results(
                [{"id": "1", "status": "pending"}], str(path), "@usuario", modo="cuenta",
            )
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual([v["id"] for v in data], ["1"])
            self.assertFalse(data[0]["seen"])

            data[0]["status"] = "approved"
            data[0]["seen"] = True
            path.write_text(json.dumps(data), encoding="utf-8")
            Scraper.save_results(
                [{"id": "1", "status": "pending"}, {"id": "2", "status": "pending"}],
                str(path), "@usuario", modo="cuenta",
            )
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual([v["id"] for v in data], ["1", "2"])
            self.assertEqual(data[0]["status"], "approved")
            self.assertTrue(data[0]["seen"])
            self.assertFalse(data[1]["seen"])


class RunScraperTests(unittest.TestCase):
    def _preparar(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        shutil.copy2(BASE / "run_scraper.sh", tmp / "run_scraper.sh")
        shutil.copy2(BASE / "config_runtime.py", tmp / "config_runtime.py")
        shutil.copy2(BASE / "i18n.py", tmp / "i18n.py")
        (tmp / "Data" / "Parametros").mkdir(parents=True)
        (tmp / "venv" / "bin").mkdir(parents=True)
        log = tmp / "calls.log"
        py = sys.executable
        fake = tmp / "venv" / "bin" / "python"
        fake.write_text(
            "#!/bin/sh\n"
            "case \"$1\" in\n"
            f"  *config_runtime.py) exec \"{py}\" \"$@\" ;;\n"
            "esac\n"
            f"printf '%s\\t' \"$@\" >> \"{log}\"\n"
            f"printf '\\n' >> \"{log}\"\n",
            encoding="utf-8",
        )
        fake.chmod(0o755)
        return tmp, log

    def _config(self, tmp, data):
        (tmp / "Data" / "Parametros" / "config.json").write_text(
            json.dumps(data), encoding="utf-8",
        )

    def _run(self, tmp, lang="es"):
        env = os.environ.copy()
        env["TIKTOK_LANG"] = lang
        return subprocess.run(
            ["bash", "run_scraper.sh"], cwd=str(tmp), env=env,
            text=True, capture_output=True,
        )

    def _llamadas(self, log):
        if not log.exists():
            return []
        lineas = []
        for linea in log.read_text(encoding="utf-8").splitlines():
            partes = [p for p in linea.split("\t") if p != ""]
            if partes:
                lineas.append(partes)
        return lineas

    def test_modo_cuenta_ejecuta_cada_cuenta(self):
        tmp, log = self._preparar()
        self._config(tmp, {"scraper": {
            "modo": "cuenta",
            "keywords": ["se-conserva"],
            "cuentas": ["@Usuario", "https://www.tiktok.com/@Otra/"],
            "videos_por_busqueda": 3,
        }})
        r = self._run(tmp)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("cuenta '@usuario'", r.stdout)
        self.assertEqual(self._llamadas(log), [
            ["Scraper.py", "--cuenta", "@usuario", "--limit", "3",
             "--output", "Data/@usuario.json"],
            ["Scraper.py", "--cuenta", "@otra", "--limit", "3",
             "--output", "Data/@otra.json"],
        ])

    def test_modo_keyword_legacy(self):
        tmp, log = self._preparar()
        self._config(tmp, {"scraper": {
            "keywords": ["tema uno"], "videos_por_busqueda": 5,
        }})
        r = self._run(tmp)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self._llamadas(log), [
            ["Scraper.py", "tema uno", "--limit", "5",
             "--output", "Data/tema uno.json"],
        ])

    def test_sin_cuentas_avisa_y_sale(self):
        tmp, log = self._preparar()
        self._config(tmp, {"scraper": {"modo": "cuenta", "cuentas": []}})
        r = self._run(tmp, lang="es")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("no hay cuentas configuradas", r.stdout)
        self.assertEqual(self._llamadas(log), [])

        r = self._run(tmp, lang="en")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("no accounts configured", r.stdout)

    def test_sin_keywords_avisa_y_sale(self):
        tmp, log = self._preparar()
        r = self._run(tmp, lang="es")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("no hay keywords configuradas", r.stdout)
        self.assertEqual(self._llamadas(log), [])


class SetupTests(unittest.TestCase):
    def _preparar(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        for nombre in ("setup", "config_runtime.py", "i18n.py"):
            shutil.copy2(BASE / nombre, tmp / nombre)
        (tmp / "Data" / "Parametros").mkdir(parents=True)
        (tmp / "Credenciales").mkdir(parents=True)
        (tmp / "Credenciales" / "youtube_cookies.json").write_text(
            json.dumps([{"domain": ".youtube.com", "name": "SID", "value": "x"}]),
            encoding="utf-8",
        )
        (tmp / "venv" / "bin").mkdir(parents=True)
        fake = tmp / "venv" / "bin" / "python"
        fake.write_text(
            "#!/bin/sh\n"
            "if [ \"$1\" = \"Scraper.py\" ] && [ \"$2\" = \"--check-login\" ]; then\n"
            "  echo \"  Sesión:    ✓ Activa\"\n"
            "fi\n"
            "exit 0\n",
            encoding="utf-8",
        )
        fake.chmod(0o755)
        return tmp

    def _run_setup(self, tmp, respuestas):
        env = os.environ.copy()
        env["TIKTOK_LANG"] = "es"
        return subprocess.run(
            [sys.executable, "setup"], cwd=str(tmp), env=env,
            input="\n".join(respuestas) + "\n",
            text=True, capture_output=True,
        )

    def _config(self, tmp):
        return json.loads(
            (tmp / "Data" / "Parametros" / "config.json").read_text(encoding="utf-8")
        )

    def test_configura_cuentas_y_conserva_al_cambiar_modo(self):
        tmp = self._preparar()
        respuestas_cuenta = [
            "cuenta",
            "@Usuario, https://www.tiktok.com/@otra/",
            "",  # vídeos por cuenta (10)
            "",  # vídeos/semana
            "",  # hora inicio
            "",  # subidas/día
            "",  # ventana
            "",  # ajustes avanzados (No)
            "",  # intentos
            "",  # descarga
            "",  # web
            "",  # telegram
            "",  # confirmar
        ]
        r = self._run_setup(tmp, respuestas_cuenta)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        cfg = self._config(tmp)
        self.assertEqual(cfg["scraper"]["modo"], "cuenta")
        self.assertEqual(cfg["scraper"]["cuentas"], ["@usuario", "@otra"])
        self.assertEqual(cfg["scraper"]["keywords"], [])
        self.assertEqual(cfg["scraper"]["videos_por_busqueda"], 10)

        respuestas_keyword = [
            "keyword",
            "tema uno, tema dos",
            "7",  # vídeos por búsqueda
            "",  # vídeos/semana
            "",  # hora inicio
            "",  # subidas/día
            "",  # ventana
            "",  # ajustes avanzados (No)
            "",  # intentos
            "",  # descarga
            "",  # web
            "",  # telegram
            "",  # confirmar
        ]
        r = self._run_setup(tmp, respuestas_keyword)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        cfg = self._config(tmp)
        self.assertEqual(cfg["scraper"]["modo"], "keyword")
        self.assertEqual(cfg["scraper"]["keywords"], ["tema uno", "tema dos"])
        self.assertEqual(cfg["scraper"]["cuentas"], ["@usuario", "@otra"])
        self.assertEqual(cfg["scraper"]["videos_por_busqueda"], 7)

    def test_cuenta_invalida_reintenta(self):
        tmp = self._preparar()
        respuestas = [
            "cuenta",
            "mal usuario",
            "@Bien",
            "",
            "",
            "",
            "",
            "",
            "",
            "",
            "",
            "",
            "",
            "",
        ]
        r = self._run_setup(tmp, respuestas)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("Cuentas no válidas", r.stdout)
        cfg = self._config(tmp)
        self.assertEqual(cfg["scraper"]["cuentas"], ["@bien"])


if __name__ == "__main__":
    unittest.main()
