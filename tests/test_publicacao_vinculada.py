"""Recibo e vínculo da publicação com a sonda síncrona do POST.

Rotas reais, `keepalive_once` real e trava real; só o GET ao SIAA é simulado.
Cookies, token e ids são fictícios. Sem rede.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

import requests

from src import session_store
from src.session_service import app


_TOKEN = "token-ficticio"
_ID = "a" * 32
_ENVIADO = "JSESSIONID=jsid-ficticio; TS01aaaa=ts-antigo; f5_cspm=cspm-antigo"
_CORPO_JSF = '<html><form id="f"><input name="javax.faces.ViewState" value="v"/></form></html>'
_VALORES = ("jsid-ficticio", "ts-antigo", "cspm-antigo", "ts-novo", "ts-extra", "outro-jsid", _TOKEN)


def _h(texto: str) -> str:
    return hashlib.sha256(texto.strip().encode("utf-8")).hexdigest()


class _Resp:
    def __init__(self, status: int = 200, text: str = _CORPO_JSF, headers: dict | None = None) -> None:
        self.status_code = status
        self.text = text
        self.headers = headers or {"Content-Type": "text/html;charset=UTF-8"}


class PublicacaoVinculadaTest(unittest.TestCase):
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
        self._env = {k: os.environ.get(k) for k in ("SIAA_SESSION_TOKEN", "SIAA_SESSION_ALLOW_UNAUTHENTICATED")}
        os.environ["SIAA_SESSION_TOKEN"] = _TOKEN
        os.environ.pop("SIAA_SESSION_ALLOW_UNAUTHENTICATED", None)
        self.client = app.test_client()
        self.set_cookie: list[tuple[str, str]] = []
        self.durante_sonda = None
        self.resposta = _Resp()
        self.falha = None

    def tearDown(self) -> None:
        session_store.COOKIE_FILES = self._old_files
        session_store.COOKIES_DIR = self._old_dir
        for chave, valor in self._env.items():
            if valor is None:
                os.environ.pop(chave, None)
            else:
                os.environ[chave] = valor
        self._tmp.cleanup()

    def _get_siaa(self, sessao, url, **_kw):
        if self.falha is not None:
            raise self.falha
        if self.durante_sonda is not None:
            self.durante_sonda()
        host = urlsplit(url).hostname
        for nome, valor in self.set_cookie:
            sessao.cookies.set(nome, valor, domain=host, path="/")
        return self.resposta

    def _publicar(self, cookie: str = _ENVIADO, publicacao_id: str | None = _ID):
        corpo = {"cookie": cookie}
        if publicacao_id is not None:
            corpo["publicacao_id"] = publicacao_id
        teste = self

        def get(sessao, url, **kw):
            return teste._get_siaa(sessao, url, **kw)

        with patch.object(requests.Session, "get", get):
            resp = self.client.post(
                "/session/financeiro", json=corpo, headers={"Authorization": f"Bearer {_TOKEN}"}
            )
        self.assertEqual(resp.status_code, 200)
        return resp.get_json()

    def _ler(self) -> dict:
        resp = self.client.get("/session/financeiro", headers={"Authorization": f"Bearer {_TOKEN}"})
        self.assertEqual(resp.status_code, 200)
        return resp.get_json()

    def _sem_valores(self, *blocos) -> None:
        texto = json.dumps(blocos)
        for valor in _VALORES:
            self.assertNotIn(valor, texto)

    # --- a sonda regrava a partir da publicação: vínculo preservado ---

    def test_rotacao_pela_sonda_mantem_o_vinculo(self) -> None:
        self.set_cookie = [("TS01aaaa", "ts-novo")]
        corpo = self._publicar()
        recibo = corpo["publicacao"]
        self.assertEqual(
            (recibo["id"], recibo["gravada"], recibo["hash_recebido"], recibo["sonda_validou"], recibo["vinculo"]),
            (_ID, True, _h(_ENVIADO), True, "sonda_da_publicacao"),
        )
        lido = self._ler()
        self.assertNotEqual(lido["cookie"], _ENVIADO)
        self.assertEqual(lido["publicacao"]["publicacao_id"], _ID)
        self.assertEqual(lido["publicacao"]["origem"], "sonda")
        self.assertTrue(lido["publicacao"]["consistente"])
        self.assertEqual(lido["publicacao"]["hash"], _h(lido["cookie"]))
        self.assertEqual(recibo["versao_atual"]["hash"], _h(lido["cookie"]))
        self._sem_valores(recibo, lido["publicacao"], corpo["sonda"])

    def test_cookie_novo_e_duplicado_mantem_o_vinculo(self) -> None:
        for cookie, set_cookie in (
            (_ENVIADO, [("TS01bbbb", "ts-extra")]),
            ("JSESSIONID=jsid-ficticio; TS01aaaa=ts-antigo; TS01aaaa=ts-antigo", []),
        ):
            with self.subTest(cookie=cookie[-20:]):
                self.set_cookie = set_cookie
                recibo = self._publicar(cookie)["publicacao"]
                lido = self._ler()
                self.assertNotEqual(lido["cookie"], cookie)
                self.assertEqual(recibo["hash_recebido"], _h(cookie))
                self.assertEqual(recibo["vinculo"], "sonda_da_publicacao")
                self.assertEqual(lido["publicacao"]["publicacao_id"], _ID)

    def test_sonda_sem_mudanca_continua_vinculada(self) -> None:
        recibo = self._publicar()["publicacao"]
        lido = self._ler()
        self.assertEqual(lido["cookie"], _ENVIADO)
        self.assertEqual(recibo["vinculo"], "sonda_da_publicacao")
        self.assertEqual(lido["publicacao"]["publicacao_id"], _ID)

    # --- sonda que não valida: a gravação da publicação permanece ---

    def test_falha_da_sonda_preserva_a_gravacao_da_publicacao(self) -> None:
        for falha, resposta in (
            (requests.ConnectionError("rede ficticia"), _Resp()),
            (None, _Resp(302, "", {"Location": "https://login.microsoftonline.com/x"})),
        ):
            with self.subTest(falha=type(falha).__name__, status=resposta.status_code):
                self.falha, self.resposta = falha, resposta
                corpo = self._publicar()
                recibo = corpo["publicacao"]
                self.assertFalse(recibo["sonda_validou"])
                self.assertEqual(recibo["vinculo"], "publicacao")
                lido = self._ler()
                self.assertEqual(lido["cookie"], _ENVIADO)
                self.assertEqual(lido["publicacao"]["origem"], "publicacao")
                self.assertEqual(lido["publicacao"]["publicacao_id"], _ID)

    # --- concorrência: outra escrita rompe o vínculo ---

    def test_escrita_durante_a_sonda_rompe_o_vinculo(self) -> None:
        self.set_cookie = [("TS01aaaa", "ts-novo")]
        self.durante_sonda = lambda: session_store.save_module_cookies(
            "financeiro", "JSESSIONID=outro-jsid; TS01aaaa=ts-extra"
        )
        recibo = self._publicar()["publicacao"]
        self.assertEqual(recibo["vinculo"], "substituida")
        lido = self._ler()
        self.assertEqual(lido["cookie"], "JSESSIONID=outro-jsid; TS01aaaa=ts-extra")
        self.assertIsNone(lido["publicacao"]["publicacao_id"])
        self.assertEqual(lido["publicacao"]["origem"], "manual")

    def test_outra_publicacao_depois_da_nossa_aparece_na_leitura(self) -> None:
        self._publicar()
        self._publicar("JSESSIONID=jsid-ficticio; TS01aaaa=ts-extra", publicacao_id="b" * 32)
        lido = self._ler()
        self.assertEqual(lido["publicacao"]["publicacao_id"], "b" * 32)

    def test_sonda_sobre_versao_de_outra_escrita_nao_herda_vinculo(self) -> None:
        self._publicar()
        session_store.save_module_cookies("financeiro", "JSESSIONID=jsid-ficticio; TS01aaaa=ts-extra")
        base = session_store.read_module_cookies("financeiro")
        self.assertTrue(session_store.commit_probe_result("financeiro", base + "; f5_cspm=cspm-antigo", base))
        _conteudo, vinculo = session_store.read_module_state("financeiro")
        self.assertEqual((vinculo["publicacao_id"], vinculo["origem"]), (None, "sonda"))

    def test_sonda_com_base_antiga_continua_recusada(self) -> None:
        self._publicar()
        self.assertFalse(session_store.commit_probe_result("financeiro", "JSESSIONID=x; a=1", "JSESSIONID=x"))
        self.assertEqual(self._ler()["publicacao"]["publicacao_id"], _ID)

    def test_arquivo_trocado_fora_da_trava_fica_inconsistente(self) -> None:
        self._publicar()
        session_store.COOKIE_FILES["financeiro"].write_text("JSESSIONID=jsid-ficticio; TS01aaaa=ts-extra", encoding="utf-8")
        lido = self._ler()["publicacao"]
        self.assertFalse(lido["consistente"])
        self.assertIsNone(lido["publicacao_id"])

    # --- retrocompatibilidade ---

    def test_cliente_antigo_recebe_os_campos_de_antes_e_um_id_gerado(self) -> None:
        corpo = self._publicar(publicacao_id=None)
        self.assertEqual((corpo["ok"], corpo["module"], corpo["length"]), (True, "financeiro", len(_ENVIADO)))
        self.assertIn("sonda", corpo)
        self.assertTrue(session_store.publicacao_id_valido(corpo["publicacao"]["id"]))
        lido = self._ler()
        self.assertEqual((lido["module"], lido["length"]), ("financeiro", len(lido["cookie"])))

    def test_id_invalido_e_recusado_sem_gravar(self) -> None:
        for ruim in ("../x", "JSESSIONID=jsid-ficticio", "A" * 32, 123, ""):
            with self.subTest(ruim=str(ruim)[:8]):
                resp = self.client.post(
                    "/session/financeiro",
                    json={"cookie": _ENVIADO, "publicacao_id": ruim},
                    headers={"Authorization": f"Bearer {_TOKEN}"},
                )
                self.assertEqual(resp.status_code, 400)
                self.assertNotIn("jsid-ficticio", resp.get_data(as_text=True))
                self.assertFalse(session_store.COOKIE_FILES["financeiro"].exists())

    def test_falha_ao_gravar_o_registro_deixa_vinculo_indeterminado(self) -> None:
        original = session_store._replace_unlocked

        def falhar_no_registro(target, conteudo):
            if target.name.endswith(".publicacao.json"):
                raise OSError("disco ficticio")
            return original(target, conteudo)

        self._publicar()
        with patch.object(session_store, "_replace_unlocked", falhar_no_registro):
            corpo = self._publicar("JSESSIONID=jsid-ficticio; TS01aaaa=ts-extra", publicacao_id="b" * 32)
        self.assertEqual(corpo["publicacao"]["vinculo"], "indeterminado")
        lido = self._ler()["publicacao"]
        self.assertFalse(lido["consistente"])
        self.assertIsNone(lido["publicacao_id"])

    def test_gravacao_sem_publicacao_nao_tem_vinculo(self) -> None:
        session_store.save_module_cookies("financeiro", _ENVIADO)
        _conteudo, vinculo = session_store.read_module_state("financeiro")
        self.assertEqual((vinculo["publicacao_id"], vinculo["origem"], vinculo["consistente"]), (None, "manual", True))


if __name__ == "__main__":
    unittest.main()
