"""Rotas reais da session-api e a versão compartilhada com o keepalive."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from src import session_store
from src.session_service import app


_TOKEN = "segredo-teste"
_NOVO = "JSESSIONID=novo-modulo"
_ANTIGO = "JSESSIONID=sessao-anterior"


class SessionApiTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        self._old_files = dict(session_store.COOKIE_FILES)
        self._old_dir = session_store.COOKIES_DIR
        session_store.COOKIES_DIR = root
        session_store.COOKIE_FILES = {
            "academico": root / "academico.txt",
            "financeiro": root / "financeiro.txt",
        }
        session_store.COOKIE_FILES["academico"].write_text(_ANTIGO, encoding="utf-8")
        self._token = os.environ.get("SIAA_SESSION_TOKEN")
        self._aberto = os.environ.get("SIAA_SESSION_ALLOW_UNAUTHENTICATED")
        os.environ["SIAA_SESSION_TOKEN"] = _TOKEN
        os.environ.pop("SIAA_SESSION_ALLOW_UNAUTHENTICATED", None)
        self.client = app.test_client()

    def tearDown(self) -> None:
        session_store.COOKIE_FILES = self._old_files
        session_store.COOKIES_DIR = self._old_dir
        if self._token is None:
            os.environ.pop("SIAA_SESSION_TOKEN", None)
        else:
            os.environ["SIAA_SESSION_TOKEN"] = self._token
        if self._aberto is None:
            os.environ.pop("SIAA_SESSION_ALLOW_UNAUTHENTICATED", None)
        else:
            os.environ["SIAA_SESSION_ALLOW_UNAUTHENTICATED"] = self._aberto
        self._tmp.cleanup()

    def _auth(self, token: str = _TOKEN) -> dict[str, str]:
        return {"Authorization": f"Bearer {token}"}

    def test_post_e_get_reais(self) -> None:
        recusado = self.client.post(
            "/session/academico",
            json={"cookie": "NOTJSESSIONID=abc"},
            headers=self._auth(),
        )
        self.assertEqual(recusado.status_code, 400)
        self.assertEqual(
            session_store.COOKIE_FILES["academico"].read_text(encoding="utf-8"),
            _ANTIGO,
        )
        gravado = self.client.post(
            "/session/academico",
            json={"cookie": _NOVO},
            headers=self._auth(),
        )
        self.assertEqual(gravado.status_code, 200)
        corpo = gravado.get_json()
        self.assertIs(corpo["ok"], True)
        self.assertEqual(corpo["module"], "academico")
        self.assertEqual(corpo["length"], len(_NOVO))
        lido = self.client.get("/session/academico", headers=self._auth())
        self.assertEqual(lido.status_code, 200)
        self.assertEqual(lido.get_json()["cookie"], _NOVO)
        financeiro = self.client.post(
            "/session/financeiro",
            json={"cookie": "JSESSIONID=financeiro-ficticio"},
            headers=self._auth(),
        )
        self.assertEqual(financeiro.status_code, 200)
        lido_financeiro = self.client.get("/session/financeiro", headers=self._auth())
        self.assertEqual(
            lido_financeiro.get_json()["cookie"],
            "JSESSIONID=financeiro-ficticio",
        )
        sem_token = self.client.post("/session/academico", json={"cookie": _NOVO})
        self.assertEqual(sem_token.status_code, 401)
        self.assertEqual(
            session_store.COOKIE_FILES["academico"].read_text(encoding="utf-8"),
            _NOVO,
        )

    def test_sonda_antiga_nao_substitui_a_publicacao(self) -> None:
        session_store.save_module_cookies("academico", _ANTIGO)
        lida = session_store.read_module_cookies("academico")
        self.client.post(
            "/session/academico",
            json={"cookie": _NOVO},
            headers=self._auth(),
        )
        self.assertFalse(
            session_store.commit_probe_result("academico", "JSESSIONID=antiga-rotacionada", lida)
        )
        self.assertEqual(session_store.read_module_cookies("academico"), _NOVO)

    def test_token_ausente_impede_inicio_e_o_modo_local_e_explicito(self) -> None:
        os.environ.pop("SIAA_SESSION_TOKEN", None)
        os.environ.pop("SIAA_SESSION_ALLOW_UNAUTHENTICATED", None)
        with self.assertRaises(SystemExit):
            session_store.require_session_auth()
        self.assertFalse(session_store.check_token(None))
        os.environ["SIAA_SESSION_ALLOW_UNAUTHENTICATED"] = "1"
        session_store.require_session_auth()
        self.assertTrue(session_store.check_token(None))
        self.assertEqual(session_store.jsessionid_value("NOTJSESSIONID=abc"), "")
        self.assertEqual(session_store.jsessionid_value("JSESSIONID="), "")
        self.assertEqual(session_store.jsessionid_value("foo=1; JSESSIONID=abc"), "abc")


if __name__ == "__main__":
    unittest.main()
