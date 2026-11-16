"""Testes adversos do vínculo de publicação (registro `.<mod>.publicacao.json`).

Independentes de test_publicacao_vinculada. O GET ao SIAA é simulado; cookies,
token e ids são fictícios. Sem rede.
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import requests

from src import session_store
from src.session_service import app

_TOKEN = "token-ficticio-adv"
_ID1 = "1" * 32
_ID2 = "2" * 32
_ID3 = "3" * 32
_C1 = "JSESSIONID=jsid-adv-um; TS01cccc=ts-adv-um"
_C2 = "JSESSIONID=jsid-adv-dois; TS01cccc=ts-adv-dois"
_CORPO = '<html><form id="f"><input name="javax.faces.ViewState" value="v"/></form></html>'
_VALORES = ("jsid-adv-um", "ts-adv-um", "jsid-adv-dois", "ts-adv-dois", _TOKEN)


class _Resp:
    status_code = 200
    text = _CORPO
    headers = {"Content-Type": "text/html;charset=UTF-8"}


def _get_ok(sessao, url, **_kw):
    return _Resp()


class PublicacaoAdversaTest(unittest.TestCase):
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
        self.root = root
        self._env = {k: os.environ.get(k) for k in ("SIAA_SESSION_TOKEN", "SIAA_SESSION_ALLOW_UNAUTHENTICATED")}
        os.environ["SIAA_SESSION_TOKEN"] = _TOKEN
        os.environ.pop("SIAA_SESSION_ALLOW_UNAUTHENTICATED", None)
        self.client = app.test_client()
        self.auth = {"Authorization": f"Bearer {_TOKEN}"}

    def tearDown(self) -> None:
        session_store.COOKIE_FILES = self._old_files
        session_store.COOKIES_DIR = self._old_dir
        for chave, valor in self._env.items():
            if valor is None:
                os.environ.pop(chave, None)
            else:
                os.environ[chave] = valor
        self._tmp.cleanup()

    # --- auxiliares ---
    def _post(self, cookie=_C1, pid=_ID1, client=None, raw=False):
        corpo = {"cookie": cookie}
        if pid is not None:
            corpo["publicacao_id"] = pid
        with patch.object(requests.Session, "get", _get_ok):
            resp = (client or self.client).post("/session/financeiro", json=corpo, headers=self.auth)
        return resp if raw else (self.assertEqual(resp.status_code, 200), resp.get_json())[1]

    def _get(self, client=None):
        return (client or self.client).get("/session/financeiro", headers=self.auth)

    def _meta(self) -> Path:
        return self.root / ".financeiro.publicacao.json"

    def _cookie_file(self) -> Path:
        return self.root / "financeiro.txt"

    # --- registro corrompido ---
    def test_registro_corrompido_fica_inconsistente(self) -> None:
        self._post()
        lido_ok = self._get().get_json()
        self.assertTrue(lido_ok["publicacao"]["consistente"])
        casos = {
            "json_invalido": "{nao e json",
            "lista": "[1, 2, 3]",
            "vazio": "",
            "objeto_vazio": "{}",
            "sem_hash": json.dumps({"publicacao_id": _ID1, "origem": "publicacao"}),
            "hash_nulo": json.dumps({"publicacao_id": _ID1, "origem": "publicacao", "hash": None}),
            "hash_de_outro": json.dumps(
                {"publicacao_id": _ID1, "origem": "publicacao", "hash": session_store.hash_cookie(_C2)}
            ),
            "string_json": json.dumps("texto"),
        }
        for nome, conteudo in casos.items():
            with self.subTest(nome):
                self._meta().write_text(conteudo, encoding="utf-8")
                resp = self._get()
                self.assertEqual(resp.status_code, 200)
                corpo = resp.get_json()
                self.assertEqual(corpo["cookie"], _C1)
                pub = corpo["publicacao"]
                self.assertFalse(pub["consistente"])
                self.assertIsNone(pub["publicacao_id"])
                self.assertIsNone(pub["origem"])

    def test_registro_binario_nao_utf8_nao_quebra(self) -> None:
        self._post()
        self._meta().write_bytes(b"\xff\xfe\x00garbage")
        resp = self._get()
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(resp.get_json()["publicacao"]["consistente"])

    # --- cookie ausente / vazio ---
    def test_registro_sem_cookie_responde_404(self) -> None:
        self._post()
        self._cookie_file().unlink()
        self.assertTrue(self._meta().exists())
        self.assertEqual(self._get().status_code, 404)
        for vazio in ("", "   \n\t "):
            with self.subTest(repr(vazio)):
                self._cookie_file().write_text(vazio, encoding="utf-8")
                self.assertEqual(self._get().status_code, 404)

    def test_read_module_state_sem_cookie_nunca_e_consistente(self) -> None:
        conteudo, vinculo = session_store.read_module_state("financeiro")
        self.assertEqual(conteudo, "")
        self.assertFalse(vinculo["consistente"])
        self.assertIsNone(vinculo["hash"])
        # registro com hash do vazio não pode "validar" conteúdo vazio
        self._meta().write_text(json.dumps({"publicacao_id": _ID1, "origem": "publicacao", "hash": session_store.hash_cookie("")}))
        self._cookie_file().write_text("", encoding="utf-8")
        _c, vinculo = session_store.read_module_state("financeiro")
        self.assertFalse(vinculo["consistente"])

    # --- keepalive antigo grava só o cookie ---
    def test_gravacao_so_do_cookie_deixa_inconsistente(self) -> None:
        self._post()
        session_store._replace_unlocked(self._cookie_file(), _C2)
        pub = self._get().get_json()["publicacao"]
        self.assertFalse(pub["consistente"])
        self.assertIsNone(pub["publicacao_id"])
        self.assertEqual(pub["hash"], session_store.hash_cookie(_C2))

    def test_gravacao_manual_sem_id_rompe_vinculo(self) -> None:
        self._post()
        session_store.save_module_cookies("financeiro", _C2)
        pub = self._get().get_json()["publicacao"]
        self.assertTrue(pub["consistente"])
        self.assertIsNone(pub["publicacao_id"])
        self.assertEqual(pub["origem"], "manual")

    # --- republicação ---
    def test_mesmo_conteudo_id_novo_mostra_id_novo(self) -> None:
        self._post(_C1, _ID1)
        rec = self._post(_C1, _ID2)["publicacao"]
        self.assertEqual(rec["id"], _ID2)
        self.assertEqual(rec["vinculo"], "sonda_da_publicacao" if rec["versao_atual"]["origem"] == "sonda" else "publicacao")
        pub = self._get().get_json()["publicacao"]
        self.assertEqual(pub["publicacao_id"], _ID2)
        self.assertTrue(pub["consistente"])

    def test_id_reutilizado_por_outra_publicacao_vale_o_mais_recente(self) -> None:
        self._post(_C1, _ID1)
        self._post(_C2, _ID1)
        lido = self._get().get_json()
        self.assertEqual(lido["cookie"], _C2)
        self.assertEqual(lido["publicacao"]["publicacao_id"], _ID1)
        self.assertEqual(lido["publicacao"]["hash"], session_store.hash_cookie(_C2))
        self.assertTrue(lido["publicacao"]["consistente"])

    def test_sem_publicacao_id_gera_id_valido_e_distinto(self) -> None:
        r1 = self._post(_C1, None)["publicacao"]["id"]
        r2 = self._post(_C1, None)["publicacao"]["id"]
        self.assertTrue(session_store.publicacao_id_valido(r1))
        self.assertTrue(session_store.publicacao_id_valido(r2))
        self.assertNotEqual(r1, r2)
        self.assertEqual(self._get().get_json()["publicacao"]["publicacao_id"], r2)

    def test_publicacao_id_invalido_e_recusado_sem_gravar(self) -> None:
        for ruim in ("A" * 32, "a" * 31, "a" * 33, "g" * 32, "", 12345, ["a" * 32], "a" * 32 + "\n"):
            with self.subTest(repr(ruim)):
                resp = self._post(_C1, ruim, raw=True)
                self.assertEqual(resp.status_code, 400)
                self.assertFalse(self._cookie_file().exists())
                self.assertFalse(self._meta().exists())

    # --- sonda com falha inesperada ---
    def test_excecao_inesperada_da_sonda_ainda_responde_200(self) -> None:
        with patch("src.session_keepalive.keepalive_once", side_effect=RuntimeError("falha-adv")):
            resp = self.client.post(
                "/session/financeiro", json={"cookie": _C1, "publicacao_id": _ID1}, headers=self.auth
            )
        self.assertEqual(resp.status_code, 200)
        corpo = resp.get_json()
        rec = corpo["publicacao"]
        self.assertTrue(rec["gravada"])
        self.assertFalse(rec["sonda_validou"])
        self.assertEqual(rec["vinculo"], "publicacao")
        self.assertEqual(rec["versao_atual"]["origem"], "publicacao")
        lido = self._get().get_json()
        self.assertEqual(lido["cookie"], _C1)
        self.assertEqual(lido["publicacao"]["publicacao_id"], _ID1)
        self.assertTrue(lido["publicacao"]["consistente"])

    def test_excecao_no_get_do_siaa_nao_derruba_nem_rompe_vinculo(self) -> None:
        def get(sessao, url, **kw):
            raise ValueError("estranho-adv")

        with patch.object(requests.Session, "get", get):
            resp = self.client.post(
                "/session/financeiro", json={"cookie": _C1, "publicacao_id": _ID1}, headers=self.auth
            )
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(resp.get_json()["publicacao"]["sonda_validou"])
        lido = self._get().get_json()
        self.assertEqual(lido["publicacao"]["publicacao_id"], _ID1)
        self.assertTrue(lido["publicacao"]["consistente"])

    # --- commit_probe_result direto ---
    def test_sondas_encadeadas_mantem_o_id(self) -> None:
        session_store.save_module_cookies("financeiro", _C1, publicacao_id=_ID1)
        self.assertTrue(session_store.commit_probe_result("financeiro", _C1 + "; a=1", _C1))
        self.assertTrue(session_store.commit_probe_result("financeiro", _C1 + "; a=2", _C1 + "; a=1"))
        _c, v = session_store.read_module_state("financeiro")
        self.assertEqual((v["publicacao_id"], v["origem"], v["consistente"]), (_ID1, "sonda", True))

    def test_sonda_com_base_velha_nao_grava_nem_altera_registro(self) -> None:
        session_store.save_module_cookies("financeiro", _C1, publicacao_id=_ID1)
        antes = self._meta().read_text(encoding="utf-8")
        self.assertFalse(session_store.commit_probe_result("financeiro", "JSESSIONID=x", _C2))
        self.assertEqual(self._meta().read_text(encoding="utf-8"), antes)
        self.assertEqual(self._cookie_file().read_text(encoding="utf-8"), _C1)

    def test_sonda_com_base_vazia_nao_herda_id(self) -> None:
        self.assertTrue(session_store.commit_probe_result("financeiro", _C1, ""))
        _c, v = session_store.read_module_state("financeiro")
        self.assertTrue(v["consistente"])
        self.assertIsNone(v["publicacao_id"])
        self.assertEqual(v["origem"], "sonda")

    def test_sonda_sobre_gravacao_sem_registro_nao_inventa_id(self) -> None:
        session_store._replace_unlocked(self._cookie_file(), _C1)
        self.assertTrue(session_store.commit_probe_result("financeiro", _C2, _C1))
        _c, v = session_store.read_module_state("financeiro")
        self.assertIsNone(v["publicacao_id"])

    def test_sonda_sobre_registro_de_outro_conteudo_nao_herda(self) -> None:
        session_store.save_module_cookies("financeiro", _C1, publicacao_id=_ID1)
        # keepalive antigo troca só o cookie; a sonda nova parte dessa base
        session_store._replace_unlocked(self._cookie_file(), _C2)
        self.assertTrue(session_store.commit_probe_result("financeiro", _C2 + "; b=1", _C2))
        _c, v = session_store.read_module_state("financeiro")
        self.assertIsNone(v["publicacao_id"])

    def test_id_invalido_direto_no_store_vira_manual(self) -> None:
        session_store.save_module_cookies("financeiro", _C1, publicacao_id="NAO-VALIDO")
        _c, v = session_store.read_module_state("financeiro")
        self.assertIsNone(v["publicacao_id"])
        self.assertEqual(v["origem"], "manual")

    # --- sonda adiada ---
    def test_sonda_adiada_por_pausa_nao_valida_e_mantem_vinculo(self) -> None:
        session_store.iniciar_pausa(10**13)  # pausa indisponivel_siaa no futuro distante
        self.assertTrue(session_store.bloqueia_acao_automatica())
        corpo = self._post()
        rec = corpo["publicacao"]
        self.assertTrue(rec["gravada"])
        self.assertFalse(rec["sonda_validou"])
        self.assertEqual(rec["vinculo"], "publicacao")
        lido = self._get().get_json()
        self.assertEqual(lido["publicacao"]["publicacao_id"], _ID1)
        self.assertEqual(lido["cookie"], _C1)

    def test_estado_de_disponibilidade_ilegivel_nao_quebra_publicacao(self) -> None:
        (self.root / "disponibilidade.json").write_text("{lixo", encoding="utf-8")
        rec = self._post()["publicacao"]
        self.assertTrue(rec["gravada"])
        self.assertFalse(rec["sonda_validou"])
        self.assertEqual(self._get().get_json()["publicacao"]["publicacao_id"], _ID1)

    # --- concorrência ---
    def test_publicacoes_concorrentes_deixam_estado_coerente(self) -> None:
        ids = [format(i + 1, "x") * 32 for i in range(6)]
        cookies = {pid: f"JSESSIONID=jsid-adv-t{i}; TS01cccc=ts-adv-t{i}" for i, pid in enumerate(ids)}
        erros: list = []
        barreira = threading.Barrier(len(ids))

        def trabalhar(pid: str) -> None:
            try:
                cli = app.test_client()
                barreira.wait(timeout=10)
                resp = self._post(cookies[pid], pid, client=cli, raw=True)
                if resp.status_code != 200:
                    erros.append((pid, resp.status_code))
            except Exception as exc:  # noqa: BLE001
                erros.append((pid, repr(exc)))

        with patch.object(requests.Session, "get", _get_ok):
            ts = [threading.Thread(target=trabalhar, args=(p,)) for p in ids]
            for t in ts:
                t.start()
            for t in ts:
                t.join(timeout=60)
        self.assertEqual(erros, [])
        lido = self._get().get_json()
        pub = lido["publicacao"]
        self.assertTrue(pub["consistente"])
        self.assertIn(pub["publicacao_id"], ids)
        self.assertEqual(lido["cookie"], cookies[pub["publicacao_id"]])
        self.assertEqual(pub["hash"], session_store.hash_cookie(lido["cookie"]))

    # --- vazamento ---
    def test_nenhum_valor_aparece_no_recibo_nem_no_vinculo(self) -> None:
        corpo = self._post()
        lido = self._get().get_json()
        texto = json.dumps([corpo["publicacao"], corpo["sonda"], lido["publicacao"]])
        meta = self._meta().read_text(encoding="utf-8")
        for valor in _VALORES:
            self.assertNotIn(valor, texto)
            self.assertNotIn(valor, meta)

    def test_sem_token_nao_expoe_publicacao(self) -> None:
        self._post()
        resp = self.client.get("/session/financeiro")
        self.assertIn(resp.status_code, (401, 403))
        self.assertNotIn("publicacao", resp.get_json() or {})


if __name__ == "__main__":
    unittest.main()
