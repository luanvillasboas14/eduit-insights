"""Proposta: orçamento por módulo + limite global de logins automáticos (SIAA_RENOVACAO_ORCAMENTO_MODULO=1).

Reproduz o episódio ep-dacc87e2 (09/12/2026): o Financeiro falha na coleta e fica bloqueado; o
Acadêmico expira e é renovado duas vezes; na terceira expiração (19:10) o orçamento do EPISÓDIO
(3 = 1 do Financeiro + 2 do Acadêmico) barra o Acadêmico com ``orcamento_esgotado``, embora ele
não tenha bloqueio próprio. Com a proposta, a falha do Financeiro não consome o saldo do Acadêmico,
e as tentativas continuam limitadas por módulo e por um limite global entre episódios.

Sem rede e sem SIAA: keepalive fictício e relógio injetado.
"""
from __future__ import annotations

import os
from datetime import timedelta
from unittest.mock import patch

from src import renovacao
from tests.test_renovacao_seletiva import FALHOU, OK, _Sel


class _Proposta(_Sel):
    POLITICA = True
    FLAG = True

    def setUp(self) -> None:
        self._env_flag = os.environ.get(renovacao.ORCAMENTO_MODULO_ENV)
        if self.FLAG:
            os.environ[renovacao.ORCAMENTO_MODULO_ENV] = "1"
        else:
            os.environ.pop(renovacao.ORCAMENTO_MODULO_ENV, None)
        super().setUp()

    def tearDown(self) -> None:
        super().tearDown()
        if self._env_flag is None:
            os.environ.pop(renovacao.ORCAMENTO_MODULO_ENV, None)
        else:
            os.environ[renovacao.ORCAMENTO_MODULO_ENV] = self._env_flag

    def decisao(self) -> tuple[bool, str]:
        estado = renovacao.ler_estado()[0]
        obs = renovacao.observar(self.t)
        renovacao._manter(estado, obs, self.t)
        return renovacao._elegivel_automatica(estado, obs, self.t)

    def renovar_academico_ok(self) -> None:
        self.expira("academico", "financeiro", em=self.t)
        r = self.sondar(self.t)
        self.assertEqual((r["acao"], r["modulos"]), ("renovar", ["academico"]))
        renovacao.progresso(r["execucao_id"], {"etapa": "credenciais_enviadas"}, self.t)
        self.concluir_mods(r["execucao_id"], "concluida", {"academico": OK})

    def incidente(self) -> None:
        """Financeiro falha (bloqueado); Acadêmico renovado duas vezes; terceira expiração."""
        r = self.atribuir("financeiro")
        self.assertEqual(r["modulos"], ["financeiro"])
        self.concluir_mods(r["execucao_id"], "falhou", {"financeiro": FALHOU}, erro="coleta_falhou")
        me = self.ep()["modulos_estado"]
        self.assertEqual((me["financeiro"]["bloqueado"], me["financeiro"]["bloqueio_motivo"]), (True, "falha_execucao"))
        self.avancar(minutes=10)
        self.renovar_academico_ok()
        self.avancar(minutes=20)
        self.renovar_academico_ok()
        self.avancar(minutes=20)
        self.expira("academico", "financeiro", em=self.t)  # reexpiração das 19:10


class IncidenteSemPropostaTest(_Proposta):
    """Flag desligada: comportamento atual reproduzido (o Acadêmico é barrado)."""
    FLAG = False

    def test_orcamento_do_episodio_barra_o_academico(self) -> None:
        self.incidente()
        ep = self.ep()
        self.assertEqual((ep["orcamento"]["execucoes"], ep["orcamento"]["limite"]), (3, 3))
        me = ep["modulos_estado"]
        self.assertFalse(me["academico"]["bloqueado"])
        self.assertEqual(me["academico"]["tentativas_automaticas"], 2)
        self.assertEqual(self.decisao(), (False, "orcamento_esgotado"))
        self.assertEqual(self.status(self.t)["alvos"]["automatica"], [])
        self.assertEqual(self.sondar(self.t)["acao"], "nenhuma")


class IncidenteComPropostaTest(_Proposta):
    def test_falha_do_financeiro_nao_impede_o_academico(self) -> None:
        self.incidente()
        me = self.ep()["modulos_estado"]
        self.assertEqual((me["academico"]["execucoes"], me["financeiro"]["execucoes"]), (2, 1))
        self.assertEqual(self.decisao(), (True, "aguardando_executor"))
        self.assertEqual(self.status(self.t)["alvos"]["automatica"], ["academico"])
        r = self.sondar(self.t)
        self.assertEqual((r["acao"], r["modulos"]), ("renovar", ["academico"]))

    def test_financeiro_bloqueado_continua_fora(self) -> None:
        self.incidente()
        r = self.sondar(self.t)
        self.assertNotIn("financeiro", r["modulos"])
        me = self.ep()["modulos_estado"]
        self.assertTrue(me["financeiro"]["bloqueado"])
        self.assertEqual(me["financeiro"]["execucoes"], 1)

    def test_academico_para_no_limite_do_proprio_modulo(self) -> None:
        self.incidente()
        r = self.sondar(self.t)  # 3ª do Acadêmico
        renovacao.progresso(r["execucao_id"], {"etapa": "credenciais_enviadas"}, self.t)
        self.concluir_mods(r["execucao_id"], "concluida", {"academico": OK})
        self.avancar(minutes=20)
        self.expira("academico", "financeiro", em=self.t)  # 4ª expiração
        self.assertEqual(self.ep()["modulos_estado"]["academico"]["execucoes"], renovacao.LIMITE_EXECUCOES_POR_MODULO)
        self.assertEqual(self.decisao(), (False, "orcamento_esgotado"))
        self.assertEqual(self.sondar(self.t)["acao"], "nenhuma")
        self.avancar(hours=3)
        self.expira("academico", "financeiro", em=self.t)
        self.assertEqual(self.sondar(self.t)["acao"], "nenhuma")  # sem tentativas ilimitadas

    def test_limite_global_barra_mesmo_com_saldo_do_modulo(self) -> None:
        with patch.object(renovacao, "LIMITE_LOGINS_AUTOMATICOS", 3):
            self.incidente()  # 3 logins automáticos na janela
            self.assertEqual(self.ep()["modulos_estado"]["academico"]["execucoes"], 2)  # saldo próprio: 1
            self.assertEqual(self.decisao(), (False, "limite_global_logins"))
            self.assertEqual(self.sondar(self.t)["acao"], "nenhuma")
            # A janela é móvel: 24 h depois do primeiro login a tentativa volta a caber.
            self.avancar(hours=24)
            self.expira("academico", "financeiro", em=self.t)
            r = self.sondar(self.t)
            self.assertEqual((r["acao"], r["modulos"]), ("renovar", ["academico"]))

    def test_limite_global_vale_entre_episodios(self) -> None:
        with patch.object(renovacao, "LIMITE_LOGINS_AUTOMATICOS", 2):
            for _ in range(2):  # dois episódios só do Acadêmico, cada um fechado pela publicação
                r = self.atribuir("academico")
                self.concluir_mods(r["execucao_id"], "concluida", {"academico": OK})
                self.assertIsNone(self.ep())
                self.avancar(minutes=30)
            self.expira("academico", em=self.t)  # terceiro episódio, contadores do episódio zerados
            ep = self.ep()
            self.assertEqual(ep["modulos_estado"]["academico"]["execucoes"], 0)
            self.assertEqual(self.decisao(), (False, "limite_global_logins"))
            self.assertEqual(self.sondar(self.t)["acao"], "nenhuma")
            self.assertEqual(len(renovacao.ler_estado()[0]["logins_automaticos"]), 2)

    def test_manual_nao_conta_no_limite_global(self) -> None:
        self.expira("academico", "financeiro", em=self.t)
        self.status(self.t)
        renovacao.solicitar({"pedido_id": "a" * 32, "confirmacao": "substituir_sessoes"}, self.t)
        r = self.sondar(self.t)
        renovacao.progresso(r["execucao_id"], {"etapa": "credenciais_enviadas"}, self.t)
        self.concluir_mods(r["execucao_id"], "concluida", {"academico": OK, "financeiro": OK})
        self.assertEqual(renovacao.ler_estado()[0]["logins_automaticos"], [])


if __name__ == "__main__":  # pragma: no cover
    import unittest
    unittest.main()
