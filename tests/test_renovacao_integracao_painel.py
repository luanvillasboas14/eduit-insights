"""Integração painel × session-api (renovação), sem rede.

O blueprint real do painel (`mfpi1209/dcz-crm-sync`, `routes/conexao_siaa.py`) chama as rotas reais da
session-api por um transporte em memória (Flask test client). O executor é simulado pelas próprias rotas
`/renovacao/executor/*`. Pulado se o checkout do painel não estiver ao lado (variável PAINEL_DIR).
"""

from __future__ import annotations

import json
import os
import sys
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from tests.test_renovacao import EXECUTOR, T0, _Base, _COOKIE, _TOKEN

_PAINEL = Path(os.environ.get("PAINEL_DIR", Path(__file__).resolve().parents[2] / "dcz-crm-sync-renovacao"))


@unittest.skipUnless((_PAINEL / "routes" / "conexao_siaa.py").is_file(), "checkout do painel ausente")
class PainelComApiRealTest(_Base):
    def setUp(self) -> None:
        super().setUp()
        import flask

        if str(_PAINEL) not in sys.path:
            sys.path.insert(0, str(_PAINEL))
        from routes import conexao_siaa as painel

        self.painel = painel
        app = flask.Flask("painel-teste")
        app.secret_key = "teste"
        app.register_blueprint(painel.conexao_siaa_bp)
        self.web = app.test_client()
        with self.web.session_transaction() as s:
            s["role"] = "admin"
        self._env2 = patch.dict(os.environ, {"SIAA_SESSION_URL": "https://api.teste", "SIAA_SESSION_TOKEN": _TOKEN})
        self._env2.start()
        api = self.client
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
            assert headers and headers.get("Authorization") == f"Bearer {_TOKEN}"
            assert caminho.startswith(("/renovacao/", "/conexao/")) and "/executor/" not in caminho
            r = api.open(caminho, method=method, query_string=params, json=json, headers=headers)
            return _R(r)

        self._t = patch.object(painel.requests, "request", transporte)
        self._t.start()
        self.respostas: list[str] = []

    def tearDown(self) -> None:
        self._t.stop()
        self._env2.stop()
        super().tearDown()

    def p(self, method: str, rota: str, corpo=None):
        r = self.web.open(f"/api/conexao-siaa/renovacao/{rota}", method=method, json=corpo)
        self.respostas.append(r.get_data(as_text=True))
        return r.status_code, r.get_json()

    def test_ciclo_completo_pelo_painel(self) -> None:
        st, d = self.p("GET", "status")
        self.assertEqual((st, d["estado"]), (200, "desativada"))
        st, d = self.p("PUT", "config", {"ativa": True, "versao": d["config"]["versao"]})
        self.assertEqual(st, 200)

        # sessões válidas: monitora e não atribui
        self.ka({}, T0)
        self.assertEqual(self.p("GET", "status")[1]["estado"], "monitorando")
        self.assertEqual(self.sondar(T0)["acao"], "nenhuma")

        # os dois módulos expiram: um episódio, uma execução
        self.relogio.t = T0 + timedelta(minutes=3)
        self.expira("academico", "financeiro", em=self.relogio.t)
        at = self.sondar(self.relogio.t)
        self.assertEqual(at["acao"], "renovar")
        self.assertEqual(self.sondar(self.relogio.t, executor="ff" * 6)["acao"], "nenhuma")
        ex_id = at["execucao_id"]
        from src import renovacao
        renovacao.progresso(ex_id, {"etapa": "credenciais_enviadas"}, self.relogio.t)
        st, d = self.p("GET", "status")
        self.assertEqual(d["estado"], "em_execucao")
        self.assertEqual(sorted(d["execucao_atual"]["gatilho"]["modulos"]), ["academico", "financeiro"])
        self.assertEqual(d["execucao_atual"]["ultimo_progresso"]["etapa"], "credenciais_enviadas")

        # publicação do financeiro incerta: incerta + bloqueio; colunas distintas
        mods = {"academico": {"coleta": "ok", "http": 200, "publicacao": "ok", "vinculo": "sonda_da_publicacao",
                              "sessao_validada": True},
                "financeiro": {"coleta": "ok", "http": 200, "publicacao": "incerto", "vinculo": None,
                               "sessao_validada": True}}
        renovacao.concluir(ex_id, {"estado": "concluida", "login": "ok", "modulos": mods,
                                   "credenciais_enviadas": True, "duracao_ms": 200000}, self.relogio.t)
        st, d = self.p("GET", "status")
        self.assertEqual(d["estado"], "bloqueada")
        self.assertEqual(d["proxima_acao"], "revisar_e_liberar")
        ult = d["ultima_execucao"]
        self.assertEqual(ult["estado"], "incerta")
        self.assertEqual((ult["modulos"]["academico"]["publicacao"], ult["modulos"]["financeiro"]["publicacao"]),
                         ("ok", "incerto"))
        self.assertIs(ult["modulos"]["financeiro"]["sessao_validada"], True)
        self.assertTrue(d["episodio"]["bloqueado"])
        self.relogio.t += timedelta(minutes=3)
        self.expira("academico", "financeiro", em=self.relogio.t)
        self.assertEqual(self.sondar(self.relogio.t)["acao"], "nenhuma", "bloqueado não tenta de novo")

        # manual idempotente; outra solicitação com execução ativa → 409
        st1, d1 = self.p("POST", "solicitar", {"pedido_id": "a" * 32, "confirmacao": "substituir_sessoes"})
        st2, d2 = self.p("POST", "solicitar", {"pedido_id": "a" * 32, "confirmacao": "substituir_sessoes"})
        st3, d3 = self.p("POST", "solicitar", {"pedido_id": "b" * 32, "confirmacao": "substituir_sessoes"})
        self.assertEqual((st1, st2, st3), (201, 200, 409))
        self.assertEqual(d1["execucao"]["id"], d2["execucao"]["id"])
        self.assertEqual(d1["execucao"]["tipo"], "manual")

        # liberar com a manual pendente: recusado (não gera execução duplicada)
        st, d = self.p("GET", "status")
        versao, ep = d["config"]["versao"], d["episodio"]["id"]
        st, d = self.p("POST", "liberar", {"episodio_id": ep, "versao": versao})
        self.assertEqual(st, 409)
        # a manual não assumida expira; aí o painel libera
        self.relogio.t += timedelta(seconds=renovacao.PENDENTE_MAX_S + 5)
        st, d = self.p("GET", "status")
        self.assertIsNone(d["execucao_atual"])
        versao = d["config"]["versao"]
        st, d = self.p("POST", "liberar", {"episodio_id": ep, "versao": versao})
        self.assertEqual(st, 200)
        self.assertFalse(d["episodio"]["bloqueado"])

        # histórico paginado
        st, d = self.p("GET", "execucoes?limite=1")
        self.assertEqual((st, len(d["itens"])), (200, 1))
        self.assertTrue(d["proximo_antes"])
        st, d2 = self.p("GET", f"execucoes?limite=1&antes={d['proximo_antes']}")
        self.assertEqual(st, 200)
        self.assertNotEqual(d["itens"][0]["id"], d2["itens"][0]["id"])

        # painel nunca expôs o executor, e nada sensível saiu
        self.assertFalse(any("/executor/" in c for c in self.chamadas))
        texto = "\n".join(self.respostas) + json.dumps(self.chamadas)
        for segredo in (_TOKEN, _COOKIE, "jsid-ficticio", EXECUTOR):
            self.assertNotIn(segredo, texto)

    def test_polling_do_painel_nao_cria_execucao(self) -> None:
        self.p("PUT", "config", {"ativa": True, "versao": 0})
        self.expira("financeiro", em=T0)
        for _ in range(5):
            self.p("GET", "status")
            self.p("GET", "execucoes?limite=20")
        self.assertEqual(self.p("GET", "execucoes")[1]["itens"], [])
        self.assertTrue(all(c.startswith("GET ") for c in self.chamadas if "/config" not in c))


if __name__ == "__main__":
    unittest.main()
