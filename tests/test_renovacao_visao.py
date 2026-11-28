"""Visão por módulo no status (painel) e alertas por transição do incidente (PR 4, parte API)."""

from __future__ import annotations

import os
from datetime import timedelta

from src import alertas, conexao, espacamento_pings, renovacao, session_keepalive, session_store
from tests.test_alertas import Simulado
from tests.test_renovacao import T0
from tests.test_renovacao_repeticao import EV_NAO, MIN, _C302, _OK, _mods, _Repeticao

CFG = alertas.Config()


class _Visao(_Repeticao):
    def visao(self, t, modulo="financeiro") -> dict:
        return self.status(t)["episodio"]["modulos_visao"][modulo]

    def alertas_renovacao(self, t) -> bool:
        return "renovacao" in {c.tipo for c in alertas.condicoes(alertas.coletar(), t, CFG)[0].values()}


class DesligadaTest(_Visao):
    def test_bloqueio_sem_politica_nao_mostra_repeticao(self) -> None:
        self.ativar()
        ex = self.iniciar(T0)
        self.falhar(ex, T0 + MIN, "tela_desconhecida", evidencia=EV_NAO)
        v = self.visao(T0 + 2 * MIN)
        self.assertEqual((v["estado"], v["acao_manual"], v["repeticao_ativa"]), ("acao_manual", True, False))
        self.assertEqual(v["tentativas"], {"compartilhado": False, "usadas": 1, "limite": 1, "restantes": 0})
        self.assertIsNone(v["proxima_tentativa"])
        self.assertEqual((v["motivo"], v["ultima_falha"]), ("falha_login", "tela_desconhecida"))
        self.assertTrue(self.alertas_renovacao(T0 + 2 * MIN))


class PoliticaTest(_Visao):
    POLITICA = True

    def test_espera_mostra_proxima_tentativa_e_nao_alerta(self) -> None:
        self.ativar()
        ex = self.iniciar(T0)
        self.falhar(ex, T0 + MIN, "tela_desconhecida", evidencia=EV_NAO)
        v = self.visao(T0 + 2 * MIN)
        self.assertEqual(v["estado"], "aguardando_tentativa")
        self.assertEqual(conexao.parse_iso(v["proxima_tentativa"]), T0 + 6 * MIN)
        self.assertEqual(v["tentativas"], {"compartilhado": True, "usadas": 1, "limite": 3, "restantes": 2})
        self.assertFalse(v["acao_manual"])
        self.assertEqual(v["ultima_falha"], "tela_desconhecida")
        self.assertFalse(self.alertas_renovacao(T0 + 2 * MIN))

    def test_orcamento_esgotado_pede_acao_manual_e_alerta_uma_vez(self) -> None:
        self.ativar()
        t, estado_alertas = Simulado(), {}
        agora = T0
        for _ in range(3):
            ex = self.iniciar(agora)
            self.falhar(ex, agora + MIN, "tela_desconhecida", evidencia=EV_NAO)
            for i in range(3):  # pings e avaliações repetidas no mesmo estado
                alertas.ciclo(alertas.coletar(), agora + (2 + i) * MIN, CFG, t, estado_alertas)
            agora += 20 * MIN
        v = self.visao(agora)
        self.assertEqual((v["estado"], v["motivo"]), ("acao_manual", "orcamento_esgotado"))
        self.assertEqual(v["tentativas"]["restantes"], 0)
        self.assertEqual([e for e in t.eventos() if e[1] == "renovacao"], [("alerta", "renovacao")])

    def test_recuperacao_parcial_por_modulo(self) -> None:
        self.ativar()
        ex = self.iniciar(T0, "academico", "financeiro")
        self.falhar(ex, T0 + MIN, "coleta_falhou", login="ok",
                    mods=_mods(["academico", "financeiro"], academico=_OK, financeiro=_C302))
        ep = self.status(T0 + 2 * MIN)["episodio"]["modulos_visao"]
        self.assertEqual(ep["academico"]["estado"], "resolvido")
        self.assertIsNone(ep["academico"]["proxima_verificacao"])
        self.assertEqual(ep["financeiro"]["estado"], "aguardando_tentativa")
        self.assertEqual(ep["financeiro"]["ultima_falha"], "coleta_falhou")

    def test_confirmacao_de_recuperacao(self) -> None:
        self.ativar(False)
        self.expira("financeiro", em=T0)
        self.ativar(True)
        self.ka({}, T0 + 3 * MIN)
        v = self.visao(T0 + 3 * MIN + timedelta(seconds=1))
        self.assertEqual(v["estado"], "confirmando_recuperacao")
        self.assertFalse(v["acao_manual"])


class ProximaVerificacaoTest(_Visao):
    def setUp(self) -> None:
        super().setUp()
        os.environ[espacamento_pings.ENV] = "1"

    def tearDown(self) -> None:
        os.environ.pop(espacamento_pings.ENV, None)
        super().tearDown()

    def test_verificacao_distinta_da_tentativa(self) -> None:
        self.ativar()
        ex = self.iniciar(T0)
        self.falhar(ex, T0 + MIN, "login_falhou")
        espacamento_pings.decidir("financeiro", int((T0 + 2 * MIN).timestamp() * 1000))
        v = self.visao(T0 + 3 * MIN)
        self.assertIsNone(v["proxima_tentativa"])
        self.assertEqual(v["proxima_verificacao"]["motivo"], "espacamento")
        self.assertEqual(conexao.parse_iso(v["proxima_verificacao"]["em"]), T0 + 17 * MIN)

    def test_indisponibilidade_isolada_aparece_como_verificacao(self) -> None:
        self.ativar()
        ex = self.iniciar(T0)
        self.falhar(ex, T0 + MIN, "login_falhou")
        session_store.registrar_falha_modulo("financeiro", int((T0 + 2 * MIN).timestamp() * 1000), 0)
        v = self.visao(T0 + 3 * MIN)
        self.assertEqual(v["proxima_verificacao"]["motivo"], "indisponibilidade")


class PublicacaoRetomaPingsTest(_Visao):
    """Revisão conjunta #43–#45: publicação nova devolve o ritmo normal nos dois espaçamentos."""

    def test_publicacao_limpa_espacamento_por_indisponibilidade(self) -> None:
        agora = int(T0.timestamp() * 1000)
        session_store.registrar_falha_modulo("financeiro", agora, 0)
        self.assertTrue(session_store.modulo_espacado("financeiro", agora + 60_000))
        session_store.save_module_cookies("financeiro", "JSESSIONID=novo-ficticio; TS01x=novo", publicacao_id="d" * 32)
        self.assertFalse(session_store.modulo_espacado("financeiro", agora + 60_000))

    def test_rotacao_do_keepalive_nao_limpa(self) -> None:
        agora = int(T0.timestamp() * 1000)
        session_store.registrar_falha_modulo("financeiro", agora, 0)
        atual = session_store.read_module_cookies("financeiro")
        session_store.save_module_cookies("financeiro", "JSESSIONID=rotacionado; TS01x=r", expected=atual)
        self.assertTrue(session_store.modulo_espacado("financeiro", agora + 60_000))

