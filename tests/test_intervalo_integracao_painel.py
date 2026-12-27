"""Integração painel × session-api (intervalo aleatório e diagnóstico), sem rede.

O blueprint real do painel (`mfpi1209/dcz-crm-sync`, `routes/conexao_siaa.py`) chama as rotas reais da
session-api por um transporte em memória. Pulado se o checkout do painel não estiver ao lado (PAINEL_DIR).
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from src import conexao, diagnostico, renovacao, session_store
from src.session_service import app

_PAINEL = Path(os.environ.get("PAINEL_DIR", Path(__file__).resolve().parents[2] / "dcz-crm-sync-intervalo"))
_TOKEN = "segredo-teste-intervalo"
_COOKIE = "JSESSIONID=jsid-ficticio-intervalo; TS01abcd=ts-ficticio"


@unittest.skipUnless((_PAINEL / "routes" / "conexao_siaa.py").is_file(), "checkout do painel ausente")
class PainelIntervaloComApiRealTest(unittest.TestCase):
    def setUp(self) -> None:
        import flask

        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        self._old = (session_store.COOKIES_DIR, dict(session_store.COOKIE_FILES))
        session_store.COOKIES_DIR = root
        session_store.COOKIE_FILES = {"academico": root / "academico.txt", "financeiro": root / "financeiro.txt"}
        for f in session_store.COOKIE_FILES.values():
            f.write_text(_COOKIE, encoding="utf-8")
        self._env = patch.dict(os.environ, {"SIAA_SESSION_TOKEN": _TOKEN, "SIAA_SESSION_URL": "https://api.teste"})
        self._env.start()
        os.environ.pop("SIAA_SESSION_ALLOW_UNAUTHENTICATED", None)
        api = app.test_client()
        if str(_PAINEL) not in sys.path:
            sys.path.insert(0, str(_PAINEL))
        from routes import conexao_siaa as painel

        web = flask.Flask("painel-teste")
        web.secret_key = "teste"
        web.register_blueprint(painel.conexao_siaa_bp)
        self.web = web.test_client()
        with self.web.session_transaction() as s:
            s["role"] = "admin"
        self.chamadas: list[str] = []

        class _R:
            def __init__(self, r):
                self.status_code = r.status_code
                self._r = r

            def json(self):
                return self._r.get_json()

        def transporte(method, url, params=None, json=None, headers=None, timeout=None, **_kw):
            caminho = url.replace("https://api.teste", "")
            self.chamadas.append(f"{method} {caminho}")
            return _R(api.open(caminho, method=method, query_string=params, json=json, headers=headers))

        self._t = patch.object(painel.requests, "request", transporte)
        self._t.start()

    def tearDown(self) -> None:
        self._t.stop()
        self._env.stop()
        session_store.COOKIES_DIR, session_store.COOKIE_FILES = self._old
        self._tmp.cleanup()

    def test_agenda_aleatoria_status_e_exportacao_pelo_painel(self) -> None:
        r = self.web.get("/api/conexao-siaa/agenda")
        self.assertEqual(r.status_code, 200)
        versao = r.get_json()["agenda"]["versao"]
        corpo = {"ativa": True, "dias": [0, 1, 2, 3, 4, 5], "inicio": "07:30", "fim": "23:51", "intervalo_s": 180,
                 "intervalo_modo": "aleatorio", "intervalo_min_min": 5, "intervalo_max_min": 8, "versao": versao}
        r = self.web.put("/api/conexao-siaa/agenda", json=corpo)
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        ag = r.get_json()["agenda"]
        self.assertEqual((ag["intervalo_modo"], ag["intervalo_min_min"], ag["intervalo_max_min"]), ("aleatorio", 5, 8))
        salvo = json.loads(conexao.agenda_path().read_text(encoding="utf-8")) if hasattr(conexao, "agenda_path") else \
            json.loads((session_store.COOKIES_DIR / "conexao_agenda.json").read_text(encoding="utf-8"))
        self.assertEqual((salvo["intervalo_modo"], salvo["inicio"], salvo["fim"]), ("aleatorio", "07:30", "23:51"))

        # inválido não chega à API
        n = len(self.chamadas)
        r = self.web.put("/api/conexao-siaa/agenda", json=dict(corpo, intervalo_min_min=9, versao=versao + 1))
        self.assertEqual(r.status_code, 400)
        self.assertEqual(len(self.chamadas), n)

        st = self.web.get("/api/conexao-siaa/status").get_json()
        self.assertEqual(st["agenda"]["intervalo_modo"], "aleatorio")
        self.assertIn("intervalo_min_s", st["worker"])

        # exportação pelo painel, com a API real
        r = self.web.get("/api/conexao-siaa/diagnostico?periodo=24h")
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        self.assertIn("attachment", r.headers.get("Content-Disposition", ""))
        self.assertEqual(r.headers.get("Cache-Control"), "no-store")
        d = json.loads(r.get_data(as_text=True))
        self.assertEqual((d["formato"], d["versao_formato"]), ("conexao-siaa-diagnostico", diagnostico.VERSAO_FORMATO))
        self.assertEqual(d["intervalos"]["modo"], "aleatorio")
        self.assertEqual((d["intervalos"]["min_s"], d["intervalos"]["max_s"]), (300, 480))
        if "_D_DIAG" in (_PAINEL / "routes" / "conexao_siaa.py").read_text(encoding="utf-8"):
            # Painel com a lista branca do formato 2: as seções novas atravessam com a forma da API.
            self.assertEqual(set(d["renovacao"]["orcamento"]), {"episodio_aberto", "limite", "execucoes", "saldo",
                                                                "coleta_302", "totp", "proxima_em", "ultima_falha",
                                                                "liberacoes"})
            self.assertEqual(set(d["renovacao"]["elegibilidade"]), set(renovacao.MODULOS))
            self.assertRegex(d["versoes"]["api"]["impressao_codigo"], r"^[0-9a-f]{16}$")
            self.assertEqual(set(d["quedas"]), set(renovacao.MODULOS))
        texto = r.get_data(as_text=True) + json.dumps(self.chamadas)
        for segredo in (_TOKEN, _COOKIE, "jsid-ficticio-intervalo"):
            self.assertNotIn(segredo, texto)
        self.assertTrue(all(c.startswith(("GET /conexao/", "PUT /conexao/")) for c in self.chamadas))


if __name__ == "__main__":
    unittest.main()
