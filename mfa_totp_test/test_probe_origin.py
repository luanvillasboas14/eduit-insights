"""A sonda do laboratório não usa o endereço do SIAA."""

from __future__ import annotations

import os
import threading
import unittest
from pathlib import Path
from urllib.parse import urlsplit

from src.session_keepalive import _HOST_SIAA, probe_cookie, probe_url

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


if __name__ == "__main__":
    unittest.main()
