"""Proposta: orçamento por módulo + limite global de logins automáticos (SIAA_RENOVACAO_ORCAMENTO_MODULO=1).

Reproduz o episódio ep-dacc87e2 (09/12/2026): o Financeiro falha na coleta e fica bloqueado; o
Acadêmico expira e é renovado duas vezes; na terceira expiração (19:10) o orçamento do EPISÓDIO
(3 = 1 do Financeiro + 2 do Acadêmico) barra o Acadêmico com ``orcamento_esgotado``, embora ele
não tenha bloqueio próprio. Com a proposta, a falha do Financeiro não consome o saldo do Acadêmico,
e as tentativas continuam limitadas por módulo e por um limite global entre episódios.

Sem rede e sem SIAA: keepalive fictício e relógio injetado.
"""
from __future__ import annotations

import json
import os
from datetime import timedelta
from unittest.mock import patch

from src import renovacao
from tests.test_renovacao_seletiva import FALHOU, OK, _Sel

_302 = dict(FALHOU, http=302)  # coleta 302 depois de login ok: classe repetível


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
        self.assertEqual((me["academico"]["execucoes"], me["financeiro"]["execucoes"]), (0, 1))  # sucessos zeram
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

    def test_sucessos_do_academico_nao_esgotam_o_proprio_saldo(self) -> None:
        """Financeiro bloqueado o tempo todo: o Acadêmico segue renovando depois de 3 sucessos,
        até o limite global de logins (o teto que impede tentativas ilimitadas)."""
        self.incidente()  # 1 (Financeiro) + 2 sucessos do Acadêmico
        me = self.ep()["modulos_estado"]
        self.assertEqual(me["academico"]["execucoes"], 0)
        for _ in range(renovacao.LIMITE_LOGINS_AUTOMATICOS - 3):
            r = self.sondar(self.t)
            self.assertEqual((r["acao"], r["modulos"]), ("renovar", ["academico"]))
            renovacao.progresso(r["execucao_id"], {"etapa": "credenciais_enviadas"}, self.t)
            self.concluir_mods(r["execucao_id"], "concluida", {"academico": OK})
            self.avancar(minutes=20)
            self.expira("academico", "financeiro", em=self.t)
        me = self.ep()["modulos_estado"]
        self.assertTrue(me["financeiro"]["bloqueado"])
        self.assertEqual(me["academico"]["execucoes"], 0)
        self.assertEqual(self.decisao(), (False, "limite_global_logins"))
        self.assertEqual(self.sondar(self.t)["acao"], "nenhuma")

    def test_academico_para_no_limite_de_falhas_sem_sucesso(self) -> None:
        """Sem sucesso entre as tentativas, o saldo do módulo continua valendo (3)."""
        with patch.object(renovacao, "LIMITE_COLETA_302", 10):
            self.incidente()
            for _ in range(renovacao.LIMITE_EXECUCOES_POR_MODULO):
                self.expira("academico", "financeiro", em=self.t)
                r = self.sondar(self.t)
                self.assertEqual((r["acao"], r["modulos"]), ("renovar", ["academico"]))
                self.concluir_mods(r["execucao_id"], "falhou", {"academico": _302}, erro="coleta_falhou", login="ok")
                self.avancar(minutes=20)
            self.expira("academico", "financeiro", em=self.t)
            me = self.ep()["modulos_estado"]
            self.assertEqual(me["academico"]["execucoes"], renovacao.LIMITE_EXECUCOES_POR_MODULO)
            self.assertEqual(self.sondar(self.t)["acao"], "nenhuma")
            self.assertFalse(self.decisao()[0])

    def test_falhas_de_login_esgotam_todos_os_modulos(self) -> None:
        """Login compartilhado: 3 falhas de login no episódio esgotam também o módulo que entra
        depois, sem saldo próprio usado (senão ganharia logins novos para a mesma falha)."""
        ev = {"credencial_na_etapa": "nao", "etapa": "login_remoto"}  # falha repetível
        for _ in range(renovacao.LIMITE_EXECUCOES_AUTOMATICAS):
            self.expira("financeiro", em=self.t)
            r = self.sondar(self.t)
            self.assertEqual((r["acao"], r["modulos"]), ("renovar", ["financeiro"]))
            renovacao.concluir(r["execucao_id"], {"estado": "falhou", "login": "falhou", "erro": "tela_desconhecida",
                                                  "modulos": {"financeiro": FALHOU}, "credenciais_enviadas": False,
                                                  "evidencia": ev, "duracao_ms": 1000}, self.t)
            self.avancar(minutes=20)
        ep = self.ep()
        self.assertEqual(ep["orcamento"]["falhas_login"], renovacao.LIMITE_EXECUCOES_AUTOMATICAS)
        self.expira("academico", "financeiro", em=self.t)
        self.assertEqual(self.ep()["modulos_estado"]["academico"]["execucoes"], 0)
        self.assertEqual(self.sondar(self.t)["acao"], "nenhuma")
        self.assertEqual(self.decisao(), (False, "orcamento_esgotado"))

    def test_limite_global_barra_mesmo_com_saldo_do_modulo(self) -> None:
        with patch.object(renovacao, "LIMITE_LOGINS_AUTOMATICOS", 3):
            self.incidente()  # 3 logins automáticos na janela
            self.assertEqual(self.ep()["modulos_estado"]["academico"]["execucoes"], 0)  # saldo próprio: 3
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



NAO_EXEC = {"coleta": "nao_executada", "http": None, "publicacao": "nao_executada", "vinculo": None,
            "sessao_validada": None}


class OQueContaComoLoginTest(_Proposta):
    """Unidade do limite global: execução automática atribuída (uma vez por execução)."""

    def test_conta_na_atribuicao_antes_de_qualquer_credencial(self) -> None:
        self.expira("academico", em=self.t)
        r = self.sondar(self.t)
        self.assertEqual(r["acao"], "renovar")
        self.assertEqual(len(renovacao.ler_estado()[0]["logins_automaticos"]), 1)  # sem progresso ainda

    def test_reentrega_da_mesma_atribuicao_nao_conta_de_novo(self) -> None:
        self.expira("academico", em=self.t)
        r1 = self.sondar(self.t)
        r2 = self.sondar(self.t)
        self.assertEqual(r1["execucao_id"], r2["execucao_id"])
        self.assertEqual(len(renovacao.ler_estado()[0]["logins_automaticos"]), 1)

    def test_falha_sem_credencial_continua_contando(self) -> None:
        self.expira("academico", em=self.t)
        r = self.sondar(self.t)
        renovacao.concluir(r["execucao_id"], {"estado": "falhou", "login": "falhou", "modulos": {"academico": NAO_EXEC},
                                              "erro": "tela_desconhecida", "credenciais_enviadas": False,
                                              "duracao_ms": 1000}, self.t)
        self.assertEqual(len(renovacao.ler_estado()[0]["logins_automaticos"]), 1)

    def test_cancelada_nao_devolve_o_registro_global(self) -> None:
        self.expira("academico", em=self.t)
        r = self.sondar(self.t)
        renovacao.concluir(r["execucao_id"], {"estado": "cancelada", "login": "nao_executado",
                                              "modulos": {"academico": NAO_EXEC}, "erro": "prova_ja_ativa",
                                              "credenciais_enviadas": False, "duracao_ms": 10}, self.t)
        estado = renovacao.ler_estado()[0]
        self.assertEqual(estado["episodio"]["modulos_estado"]["academico"]["tentativas_automaticas"], 0)  # devolvida
        self.assertEqual(len(estado["logins_automaticos"]), 1)  # o limite global não devolve

    def test_liberar_nao_zera_o_registro_global(self) -> None:
        self.incidente()
        ep = self.ep()
        versao = self.status(self.t)["config"]["versao"]
        renovacao.liberar({"episodio_id": ep["id"], "versao": versao}, self.t)
        estado = renovacao.ler_estado()[0]
        self.assertEqual(len(estado["logins_automaticos"]), 3)
        self.assertEqual(estado["episodio"]["modulos_estado"]["financeiro"]["execucoes"], 0)


class PersistenciaDoLimiteTest(_Proposta):
    def test_registro_sobrevive_ao_reinicio(self) -> None:
        with patch.object(renovacao, "LIMITE_LOGINS_AUTOMATICOS", 3):
            self.incidente()
            bruto = json.loads(renovacao.estado_path().read_text(encoding="utf-8"))  # o que está no disco
            self.assertEqual(len(bruto["logins_automaticos"]), 3)
            # "Processo novo": nada em memória; a decisão vem só do arquivo.
            estado, ilegivel = renovacao.ler_estado()
            self.assertFalse(ilegivel)
            self.assertEqual(estado["logins_automaticos"], bruto["logins_automaticos"])
            self.assertEqual(self.decisao(), (False, "limite_global_logins"))
            self.assertEqual(self.sondar(self.t)["acao"], "nenhuma")

    def test_registro_ilegivel_falha_fechado(self) -> None:
        self.incidente()
        path = renovacao.estado_path()
        bruto = json.loads(path.read_text(encoding="utf-8"))
        bruto["logins_automaticos"] = ["nao-e-data"]
        path.write_text(json.dumps(bruto), encoding="utf-8")
        self.assertTrue(renovacao.ler_estado()[1])  # ilegível: não atribui nada
        self.assertEqual(self.sondar(self.t)["acao"], "nenhuma")


class EsperasContinuamTest(_Proposta):
    """A espera entre execuções automáticas do episódio (5 min e 15 min) continua valendo."""

    def test_espera_de_5_min_depois_da_primeira(self) -> None:
        r = self.atribuir("financeiro")
        self.concluir_mods(r["execucao_id"], "falhou", {"financeiro": FALHOU}, erro="coleta_falhou")
        self.avancar(minutes=1)
        self.expira("academico", "financeiro", em=self.t)
        self.assertEqual(self.decisao(), (False, "aguardando_repeticao"))
        self.assertEqual(self.sondar(self.t)["acao"], "nenhuma")
        self.avancar(minutes=5)
        self.expira("academico", "financeiro", em=self.t)
        r2 = self.sondar(self.t)
        self.assertEqual((r2["acao"], r2["modulos"]), ("renovar", ["academico"]))

    def test_espera_de_15_min_depois_da_segunda(self) -> None:
        r = self.atribuir("financeiro")
        self.concluir_mods(r["execucao_id"], "falhou", {"financeiro": FALHOU}, erro="coleta_falhou")
        self.avancar(minutes=10)
        self.renovar_academico_ok()  # 2ª execução do episódio
        self.avancar(minutes=10)
        self.expira("academico", "financeiro", em=self.t)
        self.assertEqual(self.decisao(), (False, "aguardando_repeticao"))
        self.avancar(minutes=6)
        self.expira("academico", "financeiro", em=self.t)
        r3 = self.sondar(self.t)
        self.assertEqual((r3["acao"], r3["modulos"]), ("renovar", ["academico"]))


_EV_SEM_CREDENCIAL = {"credencial_na_etapa": "nao", "etapa": "login_remoto"}


class RevisaoTest(_Proposta):
    """Revisão de 14/12/2026, reproduzida sobre uma cópia do estado de produção (Financeiro
    bloqueado, Acadêmico renovando e reexpirando com o episódio aberto)."""

    def falha_login(self, *mods: str) -> dict:
        self.expira(*mods, em=self.t)
        r = self.sondar(self.t)
        self.assertEqual(r["acao"], "renovar", self.decisao())
        renovacao.concluir(r["execucao_id"], {"estado": "falhou", "login": "falhou", "erro": "tela_desconhecida",
                                              "modulos": {m: FALHOU for m in r["modulos"]}, "credenciais_enviadas": False,
                                              "evidencia": _EV_SEM_CREDENCIAL, "duracao_ms": 1000}, self.t)
        self.avancar(minutes=20)
        return r

    def alerta(self) -> dict:
        from src import alertas

        return alertas.condicoes(alertas.coletar(), self.t, alertas.Config())[0]

    def test_terceira_falha_de_login_bloqueia_mesmo_com_saldo_no_modulo(self) -> None:
        """A falha que atinge o teto comum bloqueia já (antes ficava 'aguardando repetição' sem
        saldo: painel com próxima tentativa e alerta suprimido)."""
        self.falha_login("financeiro")
        self.falha_login("financeiro")
        # Financeiro tem 2 de saldo usados; o Acadêmico entra com 0 e a 3ª falha é dos dois.
        r = self.falha_login("academico", "financeiro")
        self.assertEqual(r["modulos"], ["academico", "financeiro"])
        self.expira("academico", "financeiro", em=self.t)
        ep = self.ep()
        me = ep["modulos_estado"]
        self.assertEqual(ep["orcamento"]["falhas_login"], 3)
        self.assertEqual(me["academico"]["execucoes"], 1)
        for m in ("academico", "financeiro"):
            self.assertEqual((me[m]["bloqueado"], me[m]["bloqueio_motivo"], me[m]["repetir"]),
                             (True, "orcamento_esgotado", False), m)
        rep = ep["repeticao"]
        self.assertEqual((rep["saldo"], rep["proxima_tentativa_em"], rep["intervencao_necessaria"]), (0, None, True))
        self.assertEqual(self.sondar(self.t)["acao"], "nenhuma")
        self.assertIn("renovacao", {c.tipo for c in self.alerta().values()})

    def test_academico_repetindo_com_episodio_acima_de_3(self) -> None:
        """Painel, alerta e espaçamento seguem o saldo do módulo, não o contador do episódio."""
        from src import alertas, espacamento_pings

        self.incidente()  # episódio com 3 execuções; Acadêmico com saldo próprio 3
        r = self.sondar(self.t)
        self.concluir_mods(r["execucao_id"], "falhou", {"academico": _302}, erro="coleta_falhou")
        estado = renovacao.ler_estado()[0]
        ep = estado["episodio"]
        self.assertEqual(ep["orcamento"]["execucoes"], 4)
        self.assertTrue(ep["modulos_estado"]["academico"]["repetir"])
        rep = self.ep()["repeticao"]
        self.assertEqual(rep["saldo_por_modulo"]["academico"], 2)
        self.assertEqual(rep["saldo_por_modulo"]["financeiro"], 2)  # orçamento; o bloqueio é à parte
        self.assertEqual(rep["saldo"], 2)
        self.assertIsNotNone(rep["proxima_tentativa_em"])
        self.assertEqual(rep["aguardando_repeticao"], ["academico"])
        self.assertTrue(alertas._repeticao_prevista(ep, estado, self.t))
        agora_ms = int(self.t.timestamp() * 1000)
        self.assertEqual(espacamento_pings.situacao("academico", agora_ms)[0], "aguardando_repeticao")
        self.assertEqual(espacamento_pings.situacao("financeiro", agora_ms)[0], "bloqueado")

    def test_limite_global_abre_alerta(self) -> None:
        with patch.object(renovacao, "LIMITE_LOGINS_AUTOMATICOS", 3):
            self.incidente()
            self.assertEqual(self.decisao(), (False, "limite_global_logins"))
            self.assertEqual(self.sondar(self.t)["acao"], "nenhuma")  # grava a reexpiração do Acadêmico
            conds = [c for c in self.alerta().values() if c.tipo == "renovacao"]
            self.assertEqual(len(conds), 1)
            self.assertIn("limite global", conds[0].motivo)
            self.assertIn("Acadêmico 0 de 3", conds[0].motivo)

    def test_registro_global_reconstruido_do_historico(self) -> None:
        """Volta à versão anterior (que descarta ``logins_automaticos`` ao gravar) e de novo à
        proposta: o limite global recomeça do histórico de execuções, não de zero."""
        with patch.object(renovacao, "LIMITE_LOGINS_AUTOMATICOS", 3):
            self.incidente()
            path = renovacao.estado_path()
            bruto = json.loads(path.read_text(encoding="utf-8"))
            esperado = bruto.pop("logins_automaticos")
            path.write_text(json.dumps(bruto), encoding="utf-8")
            self.assertEqual(renovacao.ler_estado()[0]["logins_automaticos"], esperado)
            self.assertEqual(self.decisao(), (False, "limite_global_logins"))
            self.assertEqual(self.sondar(self.t)["acao"], "nenhuma")

    def test_desligar_a_flag_preserva_e_volta_ao_saldo_do_episodio(self) -> None:
        self.incidente()
        antes = renovacao.ler_estado()[0]
        os.environ.pop(renovacao.ORCAMENTO_MODULO_ENV, None)
        self.assertEqual(self.decisao(), (False, "orcamento_esgotado"))  # comportamento atual
        depois = renovacao.ler_estado()[0]
        self.assertEqual(depois["logins_automaticos"], antes["logins_automaticos"])
        self.assertEqual({m: d["execucoes"] for m, d in depois["episodio"]["modulos_estado"].items()},
                         {m: d["execucoes"] for m, d in antes["episodio"]["modulos_estado"].items()})
        self.assertNotIn("saldo_por_modulo", self.ep()["repeticao"])
        os.environ[renovacao.ORCAMENTO_MODULO_ENV] = "1"
        self.assertEqual(self.decisao(), (True, "aguardando_executor"))


class NaoExecutadoTest(_Proposta):
    """15/12/2026: módulo que a execução nem tentou não gasta o saldo próprio. O custo comum
    (falhas de login, orçamento do episódio e limite global) continua contado."""

    def concluir_falha(self, r: dict, modulos: dict, login: str, erro: str) -> None:
        renovacao.concluir(r["execucao_id"], {"estado": "falhou", "login": login, "erro": erro,
                                              "modulos": modulos, "credenciais_enviadas": login == "ok",
                                              "evidencia": _EV_SEM_CREDENCIAL if login != "ok" else None,
                                              "duracao_ms": 1000}, self.t)

    def test_login_falhou_devolve_o_saldo_dos_dois_e_conta_o_teto_comum(self) -> None:
        self.expira("academico", "financeiro", em=self.t)
        r = self.sondar(self.t)
        self.assertEqual(r["modulos"], ["academico", "financeiro"])
        self.concluir_falha(r, {"academico": NAO_EXEC, "financeiro": NAO_EXEC}, "falhou", "prazo_excedido")
        estado = renovacao.ler_estado()[0]
        ep = estado["episodio"]
        self.assertEqual({m: d["execucoes"] for m, d in ep["modulos_estado"].items()},
                         {"academico": 0, "financeiro": 0})
        self.assertEqual(ep["orcamento"]["falhas_login"], 1)
        self.assertEqual(ep["orcamento"]["execucoes"], 1)
        self.assertEqual(len(estado["logins_automaticos"]), 1)

    def test_so_o_modulo_nao_tentado_e_devolvido(self) -> None:
        self.expira("academico", "financeiro", em=self.t)
        r = self.sondar(self.t)
        self.concluir_falha(r, {"academico": FALHOU, "financeiro": NAO_EXEC}, "ok", "coleta_falhou")
        me = self.ep()["modulos_estado"]
        self.assertEqual((me["academico"]["execucoes"], me["financeiro"]["execucoes"]), (1, 0))
        self.assertEqual(self.ep()["orcamento"]["falhas_login"], 0)

    def test_tres_falhas_de_login_bloqueiam_mesmo_com_saldo_devolvido(self) -> None:
        for _ in range(3):
            self.expira("academico", em=self.t)
            r = self.sondar(self.t)
            self.assertEqual(r["acao"], "renovar", self.decisao())
            self.concluir_falha(r, {"academico": NAO_EXEC}, "falhou", "tela_desconhecida")
            self.avancar(minutes=20)
        self.expira("academico", em=self.t)
        ep = self.ep()
        self.assertEqual(ep["modulos_estado"]["academico"]["execucoes"], 0)
        self.assertEqual(ep["orcamento"]["falhas_login"], 3)
        self.assertEqual(self.sondar(self.t)["acao"], "nenhuma")


class NaoExecutadoSemFlagTest(NaoExecutadoTest):
    """Flag desligada: nada muda (o saldo é o do episódio)."""
    FLAG = False

    def test_login_falhou_devolve_o_saldo_dos_dois_e_conta_o_teto_comum(self) -> None:
        self.expira("academico", "financeiro", em=self.t)
        r = self.sondar(self.t)
        self.concluir_falha(r, {"academico": NAO_EXEC, "financeiro": NAO_EXEC}, "falhou", "prazo_excedido")
        me = self.ep()["modulos_estado"]
        self.assertEqual((me["academico"]["execucoes"], me["financeiro"]["execucoes"]), (1, 1))
        self.assertEqual(self.ep()["orcamento"]["execucoes"], 1)

    def test_so_o_modulo_nao_tentado_e_devolvido(self) -> None:
        self.skipTest("só com a flag")

    def test_tres_falhas_de_login_bloqueiam_mesmo_com_saldo_devolvido(self) -> None:
        self.skipTest("coberto por test_renovacao")


if __name__ == "__main__":  # pragma: no cover
    import unittest
    unittest.main()
