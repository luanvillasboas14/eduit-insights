"""A sonda do laboratório não usa o endereço do SIAA."""

from __future__ import annotations

import os
import tempfile
import threading
import unittest
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit

from src import session_store
from src.session_keepalive import _HOST_SIAA, keepalive_once, probe_cookie, probe_url

import importlib.util

_MOCK = Path(__file__).resolve().parents[1] / "lab" / "session" / "mock_siaa.py"
_spec = importlib.util.spec_from_file_location("mock_siaa_lab", _MOCK)
_mock = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mock)


class ProbeOriginTest(unittest.TestCase):
    def setUp(self) -> None:
        self._anterior = os.environ.get("SIAA_PROBE_ORIGIN")
        os.environ.pop("SIAA_PROBE_ORIGIN", None)

    def tearDown(self) -> None:
        if self._anterior is None:
            os.environ.pop("SIAA_PROBE_ORIGIN", None)
        else:
            os.environ["SIAA_PROBE_ORIGIN"] = self._anterior

    def test_sem_origem_permanece_no_destino_atual(self) -> None:
        for modulo in ("academico", "financeiro"):
            self.assertEqual(urlsplit(probe_url(modulo)).hostname, _HOST_SIAA)

    def test_laboratorio_troca_o_destino_e_preserva_o_caminho(self) -> None:
        os.environ["SIAA_PROBE_ORIGIN"] = "http://mock-siaa:8080"
        academico = urlsplit(probe_url("academico"))
        financeiro = urlsplit(probe_url("financeiro"))
        self.assertEqual(academico.scheme, "http")
        self.assertEqual(academico.netloc, "mock-siaa:8080")
        self.assertIn("consultaAcademico.jsf", academico.path)
        self.assertIn("consultaTesouraria.jsf", financeiro.path)
        self.assertNotEqual(academico.hostname, _HOST_SIAA)

    def test_origem_no_siaa_e_recusada(self) -> None:
        os.environ["SIAA_PROBE_ORIGIN"] = "https://siaa.cruzeirodosul.edu.br"
        with self.assertRaises(RuntimeError):
            probe_url("academico")

    def test_sonda_dos_dois_modulos_fica_no_servidor_local(self) -> None:
        servidor = _mock.ThreadingHTTPServer(("127.0.0.1", 0), _mock._Handler)
        thread = threading.Thread(target=servidor.serve_forever, daemon=True)
        thread.start()
        porta = servidor.server_address[1]
        os.environ["SIAA_PROBE_ORIGIN"] = f"http://127.0.0.1:{porta}"
        try:
            for modulo in ("academico", "financeiro"):
                resultado = probe_cookie(modulo, "JSESSIONID=ficticio")
                self.assertEqual(resultado["status"], 200)
                self.assertEqual(resultado["classe"], "disponivel")
                self.assertNotEqual(urlsplit(probe_url(modulo)).hostname, _HOST_SIAA)
        finally:
            servidor.shutdown()

    def test_rotacao_repetida_nao_duplica_ts01(self) -> None:
        servidor = _mock.ThreadingHTTPServer(("127.0.0.1", 0), _mock._Handler)
        thread = threading.Thread(target=servidor.serve_forever, daemon=True)
        thread.start()
        porta = servidor.server_address[1]
        os.environ["SIAA_PROBE_ORIGIN"] = f"http://127.0.0.1:{porta}"
        original = "JSESSIONID=abc; TS01=laboratorio; OUTRO=um"
        tmp = tempfile.TemporaryDirectory()
        root = Path(tmp.name)
        antigo_dir = session_store.COOKIES_DIR
        antigos = dict(session_store.COOKIE_FILES)
        session_store.COOKIES_DIR = root
        session_store.COOKIE_FILES = {
            "academico": root / "academico.txt",
            "financeiro": root / "financeiro.txt",
        }
        session_store.COOKIE_FILES["academico"].write_text(original, encoding="utf-8")
        try:
            for _ in range(2):
                keepalive_once("academico")
            header = session_store.read_module_cookies("academico")
            nomes = [
                parte.split("=", 1)[0].strip()
                for parte in header.split(";")
                if "=" in parte
            ]
            self.assertEqual(Counter(nomes)["TS01"], 1)
            self.assertEqual(Counter(nomes)["JSESSIONID"], 1)
            self.assertEqual(Counter(nomes)["OUTRO"], 1)
            self.assertIn("JSESSIONID=abc", header)
            self.assertIn("OUTRO=um", header)
        finally:
            servidor.shutdown()
            session_store.COOKIES_DIR = antigo_dir
            session_store.COOKIE_FILES = antigos
            tmp.cleanup()


if __name__ == "__main__":
    unittest.main()
