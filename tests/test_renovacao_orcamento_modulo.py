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
                                                  "modulos": {"financeiro": FALHOU}, "credenciais_enviadas": True,
                                                  "evidencia": ev, "duracao_ms": 1000}, self.t)
            self.avancar(minutes=20)
        ep = self.ep()
        self.assertEqual(ep["orcamento"].get("falhas_login", 0) + ep["orcamento"].get("falhas_interface", 0),
                         renovacao.LIMITE_EXECUCOES_AUTOMATICAS)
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
                                              "modulos": {m: FALHOU for m in r["modulos"]}, "credenciais_enviadas": True,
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
        self.assertEqual(ep["orcamento"].get("falhas_login", 0) + ep["orcamento"].get("falhas_interface", 0), 3)
        self.assertEqual(me["academico"]["execucoes"], 1)
        for m in ("academico", "financeiro"):
            self.assertEqual((me[m]["bloqueado"], me[m]["bloqueio_motivo"], me[m]["repetir"]),
                             (True, "orcamento_esgotado", False), m)
        rep = ep["repeticao"]
        self.assertEqual((rep["saldo"], rep["proxima_tentativa_em"], rep["intervencao_necessaria"]), (0, None, True))
        self.assertEqual(self.sondar(self.t)["acao"], "nenhuma")
        self.assertIn("renovacao", {c.tipo for c in self.alerta().values()})

    def test_saldo_exposto_e_o_efetivo_com_o_teto_comum(self) -> None:
        """Revisão de 15/12: duas falhas de login do Financeiro deixam 1 no teto comum; o Acadêmico,
        que entra com 0 execuções próprias, não pode aparecer com saldo 3."""
        from src import alertas

        self.falha_login("financeiro")
        self.falha_login("financeiro")
        self.expira("academico", "financeiro", em=self.t)
        rep = self.ep()["repeticao"]
        self.assertEqual(rep["teto_login"], {"usadas": 2, "limite": 3})
        self.assertEqual(rep["limite_por_modulo"], renovacao.LIMITE_EXECUCOES_POR_MODULO)
        self.assertEqual(rep["execucoes_por_modulo"].get("financeiro"), 2)
        self.assertEqual(rep["saldo_por_modulo"]["academico"], 1)
        self.assertEqual(rep["saldo_por_modulo"]["financeiro"], 1)
        estado = renovacao.ler_estado()[0]
        for m in ("academico", "financeiro"):
            self.assertEqual(renovacao.saldo_modulo(estado, estado["episodio"], m, self.t) > 0,
                             renovacao.modulo_com_saldo(estado, estado["episodio"], m, self.t), m)
        # O 3º login falho esgota os dois — o saldo 1 exposto era exatamente o que restava.
        self.falha_login("academico", "financeiro")
        self.expira("academico", "financeiro", em=self.t)
        rep = self.ep()["repeticao"]
        self.assertEqual((rep["saldo_por_modulo"]["academico"], rep["saldo_por_modulo"]["financeiro"]), (0, 0))
        textos = " ".join(c.texto + " " + c.motivo
                          for c in alertas.condicoes(alertas.coletar(), self.t, alertas.Config())[0].values())
        self.assertIn("login compartilhado no episódio: 3 de 3", textos)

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
        self.assertEqual(ep["orcamento"].get("falhas_login", 0) + ep["orcamento"].get("falhas_interface", 0), 1)
        self.assertEqual(ep["orcamento"]["execucoes"], 1)
        # Candidato 15/12: a falha comprovadamente sem credencial é de interface; conta no teto
        # próprio da interface e sai do limite global de AUTENTICAÇÕES.
        self.assertEqual(ep["orcamento"].get("falhas_interface", 0), 1)
        self.assertEqual(len(estado["logins_automaticos"]), 0)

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
        self.assertEqual(ep["orcamento"].get("falhas_login", 0) + ep["orcamento"].get("falhas_interface", 0), 3)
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


_EV_REMOTO_NAO = {"credencial_na_etapa": "nao", "etapa": "login_remoto"}
_TELA_A, _TELA_B = "0123456789abcdef", "fedcba9876543210"


class CategoriasESemProgressoTest(_Proposta):
    """15/12/2026: falha de interface (sem credencial comprovado) separada da de autenticação, e
    duas falhas seguidas sobre a mesma tela não geram a terceira (14/12: 20:58, 21:06, 21:27)."""

    def falhar(self, tela: str | None, ev: dict | None = None, cred: bool = False, mods=("academico",)) -> dict:
        self.expira(*mods, em=self.t)
        r = self.sondar(self.t)
        self.assertEqual(r["acao"], "renovar", self.decisao())
        evidencia = dict(ev if ev is not None else _EV_REMOTO_NAO)
        if tela is not None:
            evidencia["tela"] = tela
        renovacao.concluir(r["execucao_id"], {"estado": "falhou", "login": "falhou", "erro": "tela_desconhecida",
                                              "modulos": {m: NAO_EXEC for m in r["modulos"]},
                                              "credenciais_enviadas": cred, "evidencia": evidencia,
                                              "duracao_ms": 1000}, self.t)
        self.avancar(minutes=20)
        return r

    def me(self, m: str = "academico") -> dict:
        return self.ep()["modulos_estado"][m]

    def test_interface_comprovada_nao_conta_como_falha_de_login(self) -> None:
        self.falhar(_TELA_A)
        orc = self.ep()["orcamento"]
        self.assertEqual((orc.get("falhas_login", 0), orc.get("falhas_interface", 0)), (0, 1))

    def test_sem_prova_de_nao_envio_continua_falha_de_login(self) -> None:
        self.falhar(None, ev={"credencial_na_etapa": "desconhecido", "etapa": "login_remoto"})
        orc = self.ep()["orcamento"]
        self.assertEqual((orc.get("falhas_login", 0), orc.get("falhas_interface", 0)), (1, 0))

    def test_mesma_tela_duas_vezes_bloqueia_sem_progresso(self) -> None:
        self.falhar(_TELA_A)
        self.assertEqual((self.me()["bloqueado"], self.me()["repetir"]), (False, True))
        self.falhar(_TELA_A)
        self.expira("academico", em=self.t)
        self.assertEqual((self.me()["bloqueado"], self.me()["bloqueio_motivo"]), (True, "sem_progresso"))
        self.assertEqual(self.sondar(self.t)["acao"], "nenhuma")

    def test_telas_diferentes_repetem(self) -> None:
        self.falhar(_TELA_A)
        self.falhar(_TELA_B)
        self.assertEqual((self.me()["bloqueado"], self.me()["repetir"]), (False, True))

    def test_sem_tela_na_evidencia_nada_muda(self) -> None:
        self.falhar(None)
        self.falhar(None)
        self.assertFalse(self.me()["bloqueado"])

    def test_recuperacao_controlada_uma_vez(self) -> None:
        self.falhar(_TELA_A)
        self.falhar(_TELA_A)
        self.avancar(minutes=30)
        self.expira("academico", em=self.t)
        self.assertEqual(self.sondar(self.t)["acao"], "nenhuma")  # 50 min: ainda bloqueado
        self.avancar(minutes=20)
        self.expira("academico", em=self.t)
        self.assertEqual(self.me()["bloqueio_motivo"], None)
        self.falhar(_TELA_A)  # a única liberação automática encontrou a mesma tela
        self.expira("academico", em=self.t)
        self.assertEqual(self.me()["bloqueio_motivo"], "sem_progresso")
        self.avancar(minutes=180)
        self.expira("academico", em=self.t)
        self.assertEqual(self.sondar(self.t)["acao"], "nenhuma")
        self.assertEqual(self.me()["sem_progresso_recuperacoes"], 1)

    def test_liberar_zera_a_tela_e_a_recuperacao(self) -> None:
        self.falhar(_TELA_A)
        self.falhar(_TELA_A)
        versao = self.status(self.t)["config"]["versao"]
        renovacao.liberar({"episodio_id": self.ep()["id"], "versao": versao}, self.t)
        d = self.me()
        self.assertEqual((d["ultima_tela"], d["sem_progresso_recuperacoes"], d["bloqueado"]), (None, 0, False))
        self.assertEqual(self.ep()["orcamento"]["falhas_interface"], 0)

    def test_tela_invalida_recusada(self) -> None:
        self.expira("academico", em=self.t)
        r = self.sondar(self.t)
        for ruim in ("0123", "0123456789ABCDEF", 123, "g123456789abcdef"):
            with self.subTest(ruim=ruim), self.assertRaises(renovacao.Recusa):
                renovacao.concluir(r["execucao_id"], {"estado": "falhou", "login": "falhou", "erro": "tela_desconhecida",
                                                      "modulos": {"academico": NAO_EXEC}, "credenciais_enviadas": False,
                                                      "evidencia": {**_EV_REMOTO_NAO, "tela": ruim}, "duracao_ms": 1}, self.t)

    def test_alerta_com_motivo_legivel(self) -> None:
        from src import alertas

        self.falhar(_TELA_A)
        self.falhar(_TELA_A)
        self.expira("academico", em=self.t)
        textos = " ".join(c.texto for c in alertas.condicoes(alertas.coletar(), self.t, alertas.Config())[0].values())
        self.assertIn("mesma tela", textos)


class CategoriasSemFlagTest(_Proposta):
    """Flag desligada: ``tela`` é aceita (para o executor poder enviar) e ignorada."""
    FLAG = False

    def test_tela_aceita_e_ignorada(self) -> None:
        for _ in range(2):
            self.expira("academico", em=self.t)
            r = self.sondar(self.t)
            self.assertEqual(r["acao"], "renovar")
            renovacao.concluir(r["execucao_id"], {"estado": "falhou", "login": "falhou", "erro": "tela_desconhecida",
                                                  "modulos": {"academico": NAO_EXEC}, "credenciais_enviadas": False,
                                                  "evidencia": {**_EV_REMOTO_NAO, "tela": _TELA_A}, "duracao_ms": 1}, self.t)
            self.avancar(minutes=20)
        ep = self.ep()
        self.assertNotEqual(ep["modulos_estado"]["academico"].get("bloqueio_motivo"), "sem_progresso")
        self.assertEqual(ep["orcamento"]["falhas_login"], 2)


if __name__ == "__main__":  # pragma: no cover
    import unittest
    unittest.main()


class InterfaceForaDosLimitesDeAutenticacaoTest(_Proposta):
    """Candidato 15/12/2026 (auditoria): falha técnica de interface com prova de que nenhuma
    credencial saiu não consome o teto de autenticação nem o limite global de 24 h; tem teto próprio
    por episódio. O que pode ter enviado credencial continua contando e protegido contra repetição."""

    def falha(self, mods=("academico",), cred=False, ev=None, tela=None) -> dict:
        self.expira(*mods, em=self.t)
        r = self.sondar(self.t)
        self.assertEqual(r["acao"], "renovar", self.decisao())
        evidencia = dict(ev if ev is not None else _EV_REMOTO_NAO)
        if tela:
            evidencia["tela"] = tela
        renovacao.concluir(r["execucao_id"], {"estado": "falhou", "login": "falhou", "erro": "tela_desconhecida",
                                              "modulos": {m: NAO_EXEC for m in r["modulos"]},
                                              "credenciais_enviadas": cred, "evidencia": evidencia,
                                              "duracao_ms": 1000}, self.t)
        self.avancar(minutes=20)
        return r

    def test_interface_nao_consome_teto_de_autenticacao_nem_limite_global(self) -> None:
        self.falha(tela=_TELA_A)
        self.falha(tela=_TELA_B)
        estado = renovacao.ler_estado()[0]
        orc = estado["episodio"]["orcamento"]
        self.assertEqual((orc.get("falhas_login", 0), orc["falhas_interface"]), (0, 2))
        self.assertEqual(renovacao.falhas_teto_login(estado["episodio"]), 0)
        self.assertEqual(estado["logins_automaticos"], [])
        rep = self.ep()["repeticao"]
        self.assertEqual(rep["teto_login"], {"usadas": 0, "limite": 3})
        self.assertEqual(rep["teto_interface"], {"usadas": 2, "limite": renovacao.LIMITE_FALHAS_INTERFACE})

    def test_teto_proprio_da_interface_limita_mesmo_com_saldo_devolvido(self) -> None:
        """Falha no login: os dois módulos não tentados recebem o saldo de volta (#77); sem o teto
        próprio, nada limitaria a repetição."""
        for tela in (_TELA_A, _TELA_B, "00112233445566ff"):
            self.falha(mods=("academico", "financeiro"), tela=tela)
        ep = self.ep()
        self.assertEqual({m: d["execucoes"] for m, d in ep["modulos_estado"].items()}, {"academico": 0, "financeiro": 0})
        me = self.ep()["modulos_estado"]
        self.assertEqual({m: (d["bloqueado"], d["bloqueio_motivo"]) for m, d in me.items()},
                         {m: (True, "orcamento_esgotado") for m in ("academico", "financeiro")})
        self.expira("academico", "financeiro", em=self.t)
        self.assertEqual(self.sondar(self.t)["acao"], "nenhuma")
        self.assertFalse(self.decisao()[0])
        self.assertEqual(renovacao.ler_estado()[0]["logins_automaticos"], [])

    def test_credencial_possivelmente_enviada_continua_no_teto_e_no_global(self) -> None:
        self.falha(cred=True)  # local já enviou: falha de autenticação
        estado = renovacao.ler_estado()[0]
        self.assertEqual((estado["episodio"]["orcamento"].get("falhas_login"),
                          estado["episodio"]["orcamento"].get("falhas_interface", 0)), (1, 0))
        self.assertEqual(len(estado["logins_automaticos"]), 1)

    def test_sem_prova_de_nao_envio_nao_repete_e_conta_como_autenticacao(self) -> None:
        self.falha(ev={"credencial_na_etapa": "desconhecido", "etapa": "login_remoto"})
        estado = renovacao.ler_estado()[0]
        me = estado["episodio"]["modulos_estado"]["academico"]
        self.assertEqual(estado["episodio"]["orcamento"].get("falhas_login"), 1)
        self.assertEqual(len(estado["logins_automaticos"]), 1)
        self.assertFalse(me["repetir"])  # proteção contra repetir credencial preservada
        self.assertTrue(me["bloqueado"])

    def test_reconstrucao_do_global_exclui_interface_comprovada(self) -> None:
        self.falha(tela=_TELA_A)
        self.falha(cred=True)
        path = renovacao.estado_path()
        bruto = json.loads(path.read_text(encoding="utf-8"))
        esperado = bruto.pop("logins_automaticos")
        path.write_text(json.dumps(bruto), encoding="utf-8")
        self.assertEqual(len(esperado), 1)
        self.assertEqual(renovacao.ler_estado()[0]["logins_automaticos"], esperado)

    def test_alerta_mostra_os_dois_tetos(self) -> None:
        from src import alertas

        for tela in (_TELA_A, _TELA_B, "00112233445566ff"):
            self.falha(mods=("academico", "financeiro"), tela=tela)
        self.expira("academico", "financeiro", em=self.t)
        self.sondar(self.t)
        textos = " ".join(c.texto + " " + c.motivo
                          for c in alertas.condicoes(alertas.coletar(), self.t, alertas.Config())[0].values())
        self.assertIn("Falhas de interface sem credencial: 3 de 3", textos)
        self.assertIn("login compartilhado no episódio: 0 de 3", textos)


class InterfaceSemFlagTest(InterfaceForaDosLimitesDeAutenticacaoTest):
    """Flag desligada: comportamento atual (falha sem login confirmado conta em ``falhas_login``)."""
    FLAG = False

    def test_interface_nao_consome_teto_de_autenticacao_nem_limite_global(self) -> None:
        self.falha(tela=_TELA_A)
        orc = self.ep()["orcamento"] if self.ep() else {}
        self.assertEqual(orc.get("falhas_interface", 0), 0)

    test_teto_proprio_da_interface_limita_mesmo_com_saldo_devolvido = None
    test_credencial_possivelmente_enviada_continua_no_teto_e_no_global = None
    test_sem_prova_de_nao_envio_nao_repete_e_conta_como_autenticacao = None
    test_reconstrucao_do_global_exclui_interface_comprovada = None
    test_alerta_mostra_os_dois_tetos = None
