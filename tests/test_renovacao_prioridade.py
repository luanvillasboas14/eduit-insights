"""P1, prioridade do Acadêmico no orçamento automático (desligada por padrão). Offline, relógio injetado."""

from __future__ import annotations

import os
from datetime import timedelta

from src import renovacao
from tests.test_renovacao import T0
from tests.test_renovacao_repeticao import EV_NAO, MIN, _OK, _Repeticao, _mods

_TELA = {"coleta": "nao_executada", "http": None, "publicacao": "nao_executada"}
_FALHA_COLETA = {"coleta": "falhou", "http": 500, "publicacao": "nao_executada"}


class _P1(_Repeticao):
    def setUp(self) -> None:
        super().setUp()
        self.ligar()
        self.ativar()
        os.environ[renovacao.PRIORIDADE_ENV] = "1"
        self.addCleanup(os.environ.pop, renovacao.PRIORIDADE_ENV, None)

    def orc(self, agora):
        return renovacao.ler_estado()[0]["episodio"]["orcamento"] if self.ep(agora) else None

    def falha_repetivel(self, ex_id, agora, mods=None):
        return self.falhar(ex_id, agora, "tela_desconhecida", evidencia=EV_NAO, mods=mods)


class DesligadaTest(_Repeticao):
    def test_sem_flag_financeiro_sozinho_usa_as_tres(self) -> None:
        self.ligar()
        self.ativar()
        agora = T0
        for _ in range(3):
            ex_id = self.iniciar(agora)
            self.falhar(ex_id, agora + MIN, "tela_desconhecida", evidencia=EV_NAO)
            agora += 20 * MIN
        orc = renovacao.ler_estado()[0]["episodio"]["orcamento"]
        self.assertEqual((orc["execucoes"], orc["so_secundario"]), (3, 0))
        self.assertNotIn("prioridade_academico", self.status(agora)["episodio"].get("repeticao", {}))

    def test_flag_sem_repeticao_nao_vale(self) -> None:
        os.environ[renovacao.PRIORIDADE_ENV] = "1"
        self.addCleanup(os.environ.pop, renovacao.PRIORIDADE_ENV, None)
        self.assertFalse(renovacao.prioridade_ativa())


class LimiteSemAcademicoTest(_P1):
    def test_financeiro_sozinho_no_maximo_uma_e_academico_segue_elegivel(self) -> None:
        ex1 = self.iniciar(T0, "financeiro")
        self.falha_repetivel(ex1, T0 + MIN)
        self.assertEqual((self.orc(T0 + MIN)["execucoes"], self.orc(T0 + MIN)["so_secundario"]), (1, 1))
        # Repetição do Financeiro sozinho: recusada (limite), sem consumir orçamento.
        self.expira("financeiro", em=T0 + 10 * MIN)
        self.assertEqual(self.sondar(T0 + 10 * MIN + timedelta(seconds=5))["acao"], "nenhuma")
        st = self.status(T0 + 10 * MIN + timedelta(seconds=6))
        self.assertEqual((st["motivo_estado"], st["proxima_acao"]), ("limite_sem_academico", "renovacao_manual"))
        pub = st["episodio"]["repeticao"]["prioridade_academico"]
        self.assertEqual((pub["sem_academico_usadas"], pub["sem_academico_limite"]), (1, 1))
        self.assertEqual(self.orc(T0 + 11 * MIN)["execucoes"], 1)
        # O Acadêmico expira: a execução que o inclui é permitida (e leva o Financeiro pendente junto).
        self.expira("academico", "financeiro", em=T0 + 12 * MIN)
        r = self.sondar(T0 + 12 * MIN + timedelta(seconds=5))
        self.assertEqual((r["acao"], r["modulos"]), ("renovar", ["academico", "financeiro"]))
        self.assertEqual(self.orc(T0 + 13 * MIN)["execucoes"], 2)


class ReservaTest(_P1):
    def test_ultima_unidade_fica_para_o_academico(self) -> None:
        ex1 = self.iniciar(T0, "academico", "financeiro")
        self.falha_repetivel(ex1, T0 + MIN)
        self.expira("academico", "financeiro", em=T0 + 7 * MIN)
        r = self.sondar(T0 + 7 * MIN + timedelta(seconds=5))
        self.assertEqual(r["modulos"], ["academico", "financeiro"])
        # 2ª: Acadêmico publica; Financeiro para numa tela (repetível).
        self.falha_repetivel(r["execucao_id"], T0 + 8 * MIN,
                             mods=_mods(["academico", "financeiro"], academico=_OK, financeiro=_TELA))
        orc = self.orc(T0 + 8 * MIN)
        self.assertEqual((orc["execucoes"], orc["so_secundario"]), (2, 0))
        # Depois da espera de 15 min, só o Financeiro: seria a última unidade -> reservada.
        self.expira("financeiro", em=T0 + 25 * MIN)
        self.assertEqual(self.sondar(T0 + 25 * MIN + timedelta(seconds=5))["acao"], "nenhuma")
        self.assertEqual(self.status(T0 + 25 * MIN + timedelta(seconds=6))["motivo_estado"], "reserva_academico")
        # O Acadêmico reexpira: usa a unidade reservada.
        self.expira("academico", "financeiro", em=T0 + 30 * MIN)
        r = self.sondar(T0 + 30 * MIN + timedelta(seconds=5))
        self.assertEqual((r["acao"], r["modulos"]), ("renovar", ["academico", "financeiro"]))
        self.assertEqual(self.orc(T0 + 31 * MIN)["execucoes"], 3)

    def test_nunca_passa_do_orcamento(self) -> None:
        agora = T0
        execucoes = 0
        for k in range(6):
            mods = ("academico", "financeiro") if k % 2 else ("financeiro",)
            self.expira(*mods, em=agora)
            r = self.sondar(agora + timedelta(seconds=5))
            if r["acao"] == "renovar":
                execucoes += 1
                self.falha_repetivel(r["execucao_id"], agora + MIN)
            agora += 20 * MIN
        self.assertLessEqual(execucoes, renovacao.LIMITE_EXECUCOES_AUTOMATICAS)
        self.assertLessEqual(self.orc(agora)["so_secundario"], renovacao.LIMITE_SO_SECUNDARIO)


class FalhaSoDoFinanceiroTest(_P1):
    def test_falha_exclusiva_do_financeiro_nao_bloqueia_o_academico(self) -> None:
        ex1 = self.iniciar(T0, "academico", "financeiro")
        mods = _mods(["academico", "financeiro"], academico=_OK, financeiro=_FALHA_COLETA)
        self.falhar(ex1, T0 + MIN, "coleta_falhou", login="ok", mods=mods)
        me = renovacao.ler_estado()[0]["episodio"]["modulos_estado"]
        self.assertTrue(me["financeiro"]["bloqueado"])
        self.assertTrue(me["academico"]["resolvido"])
        self.expira("academico", "financeiro", em=T0 + 7 * MIN)
        r = self.sondar(T0 + 7 * MIN + timedelta(seconds=5))
        self.assertEqual((r["acao"], r["modulos"]), ("renovar", ["academico"]))

    def test_restricao_compartilhada_continua_valendo(self) -> None:
        ex1 = self.iniciar(T0, "academico", "financeiro")
        self.falhar(ex1, T0 + MIN, "credencial_rejeitada")
        self.expira("academico", "financeiro", em=T0 + 30 * MIN)
        self.assertEqual(self.sondar(T0 + 30 * MIN + timedelta(seconds=5))["acao"], "nenhuma")
        self.assertEqual(self.status(T0 + 30 * MIN + timedelta(seconds=6))["motivo_estado"], "episodio_bloqueado")

    def test_espera_entre_logins_continua_compartilhada(self) -> None:
        ex1 = self.iniciar(T0, "financeiro")
        self.falha_repetivel(ex1, T0 + MIN)
        self.expira("academico", "financeiro", em=T0 + 3 * MIN)
        self.assertEqual(self.sondar(T0 + 3 * MIN + timedelta(seconds=5))["acao"], "nenhuma")
        self.assertEqual(self.status(T0 + 3 * MIN + timedelta(seconds=6))["motivo_estado"], "aguardando_repeticao")


class LiberarTest(_P1):
    def test_liberar_zera_o_contador_sem_academico(self) -> None:
        ex1 = self.iniciar(T0, "financeiro")
        self.falhar(ex1, T0 + MIN, "coleta_falhou", login="ok",
                    mods=_mods(["financeiro"], financeiro=_FALHA_COLETA))
        ep = self.ep(T0 + 2 * MIN)
        versao = renovacao.ler_estado()[0]["config"]["versao"]
        corpo = renovacao.liberar({"episodio_id": ep["id"], "versao": versao}, T0 + 2 * MIN)
        self.assertEqual((corpo["episodio"]["orcamento"]["execucoes"], corpo["episodio"]["orcamento"]["so_secundario"]),
                         (0, 0))
