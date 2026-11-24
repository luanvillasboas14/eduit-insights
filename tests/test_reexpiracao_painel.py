"""Reexpiração (24/11) ponta a ponta: blueprint real do painel × rotas reais da session-api, sem rede.

Reaproveita o transporte em memória de ``test_renovacao_integracao_painel``. Aponte ``PAINEL_DIR`` para o
checkout do painel com a mudança dos alvos confirmados (``fix/renovacao-alvos-confirmados``).
"""
from __future__ import annotations

import unittest
from datetime import timedelta

from src import renovacao
from tests.test_renovacao import T0
from tests.test_renovacao_integracao_painel import PainelComApiRealTest, _PAINEL
from tests.test_renovacao_seletiva import FALHOU, OK

_PAINEL_NOVO = (_PAINEL / "routes" / "conexao_siaa.py").is_file() and \
    "_com_modulos_confirmados" in (_PAINEL / "routes" / "conexao_siaa.py").read_text(encoding="utf-8")


@unittest.skipUnless(_PAINEL_NOVO, "checkout do painel sem os alvos confirmados (PAINEL_DIR)")
class ReexpiracaoPeloPainelTest(PainelComApiRealTest):
    test_ciclo_completo_pelo_painel = None  # já coberto no módulo de origem

    def _estado_24(self) -> str:
        st, d = self.p("GET", "status")
        self.p("PUT", "config", {"ativa": True, "versao": d["config"]["versao"]})
        self.relogio.t = T0 + timedelta(minutes=3)
        self.expira("academico", "financeiro", em=self.relogio.t)
        at = self.sondar(self.relogio.t)
        renovacao.progresso(at["execucao_id"], {"etapa": "credenciais_enviadas"}, self.relogio.t)
        renovacao.concluir(at["execucao_id"], {"estado": "falhou", "login": "ok", "erro": "coleta_falhou",
                                               "modulos": {"academico": OK, "financeiro": FALHOU},
                                               "credenciais_enviadas": True, "duracao_ms": 1000}, self.relogio.t)
        # acadêmico expira de novo sobre o cookie publicado
        self.relogio.t += timedelta(minutes=10)
        self.expira("academico", "financeiro", em=self.relogio.t)
        st, d = self.p("GET", "status")
        self.assertEqual(st, 200)
        return d

    def test_status_do_painel_mostra_os_dois_alvos_e_o_reexpirado(self) -> None:
        d = self._estado_24()
        self.assertEqual(d["alvos"]["renovar_agora"], ["academico", "financeiro"])
        self.assertEqual(d["alvos"]["liberar"], ["academico", "financeiro"])
        self.assertEqual(d["alvos"]["automatica"], [])
        me = d["episodio"]["modulos_estado"]
        self.assertFalse(me["academico"]["resolvido"])
        self.assertIsNotNone(me["academico"]["reexpirado_em"])
        self.assertTrue(me["financeiro"]["bloqueado"])
        self.assertEqual(self.sondar(self.relogio.t)["acao"], "nenhuma")

    def test_renovar_agora_pelo_painel_com_alvos_confirmados(self) -> None:
        d = self._estado_24()
        st, r = self.p("POST", "solicitar", {"pedido_id": "c" * 32, "confirmacao": "substituir_sessoes",
                                             "modulos": d["alvos"]["renovar_agora"]})
        self.assertEqual(st, 201)
        self.assertEqual(r["execucao"]["modulos_solicitados"], ["academico", "financeiro"])
        at = self.sondar(self.relogio.t)
        self.assertEqual((at["acao"], at["modulos"]), ("renovar", ["academico", "financeiro"]))
        self.assertEqual(self.sondar(self.relogio.t, executor="ff" * 6)["acao"], "nenhuma")  # sem duplicata
        # Liberar com a manual ativa: recusado pelo painel/API
        st, d2 = self.p("GET", "status")
        st, r = self.p("POST", "liberar", {"episodio_id": d2["episodio"]["id"], "versao": d2["config"]["versao"]})
        self.assertEqual((st, r["error"]), (409, "execucao_ativa"))

    def test_alvos_que_mudaram_sao_recusados_com_mensagem(self) -> None:
        d = self._estado_24()
        st, r = self.p("POST", "solicitar", {"pedido_id": "d" * 32, "confirmacao": "substituir_sessoes",
                                             "modulos": ["financeiro"]})
        self.assertEqual((st, r["error"]), (409, "alvos_mudaram"))
        self.assertIn("mudaram", r["message"])
        st, d2 = self.p("GET", "status")
        self.assertIsNone(d2["execucao_atual"])
        st, r = self.p("POST", "liberar", {"episodio_id": d["episodio"]["id"], "versao": d["config"]["versao"],
                                           "modulos": ["financeiro"]})
        self.assertEqual((st, r["error"]), (409, "alvos_mudaram"))

    def test_liberar_pelo_painel_da_uma_tentativa_e_uma_execucao(self) -> None:
        d = self._estado_24()
        st, r = self.p("POST", "liberar", {"episodio_id": d["episodio"]["id"], "versao": d["config"]["versao"],
                                           "modulos": d["alvos"]["liberar"]})
        self.assertEqual(st, 200)
        self.assertEqual(r["modulos_liberados"], ["academico", "financeiro"])
        self.relogio.t += timedelta(minutes=3)
        self.expira("academico", "financeiro", em=self.relogio.t)
        at = self.sondar(self.relogio.t)
        self.assertEqual((at["acao"], at["modulos"]), ("renovar", ["academico", "financeiro"]))
        self.assertEqual(self.sondar(self.relogio.t, executor="ff" * 6)["acao"], "nenhuma")

    def test_painel_recusa_modulos_invalidos_sem_chamar_a_api(self) -> None:
        self._estado_24()
        antes = len(self.chamadas)
        for ruim in ([], ["inscricoes"], ["academico", "academico"], "academico"):
            st, r = self.p("POST", "solicitar", {"pedido_id": "e" * 32, "confirmacao": "substituir_sessoes",
                                                 "modulos": ruim})
            self.assertEqual(st, 400)
        self.assertEqual(len(self.chamadas), antes)


if __name__ == "__main__":
    unittest.main()
