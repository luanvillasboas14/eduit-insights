"""Contrato novo e política de repetição da renovação (PR 1, desligada por padrão).

Offline, com os auxiliares de ``test_renovacao``: relógio injetado, status do keepalive
fictício, nenhuma requisição ao SIAA nem ao executor e nenhum cookie real.
"""

from __future__ import annotations

import json
import os
import threading
from datetime import timedelta
from unittest.mock import patch

from src import conexao, renovacao, session_keepalive, session_store
from tests.test_renovacao import T0, _Base

ATIVA = {renovacao.REPETICAO_ENV: "1"}
MIN = timedelta(minutes=1)


def _mods(solicitados, **por_modulo) -> dict:
    saida = {}
    for m in solicitados:
        base = {"coleta": "nao_executada", "http": None, "publicacao": "nao_executada", "vinculo": None,
                "sessao_validada": None}
        base.update(por_modulo.get(m, {}))
        saida[m] = base
    return saida


_OK = {"coleta": "ok", "http": 200, "publicacao": "ok", "vinculo": "publicacao", "sessao_validada": True}
_C302 = {"coleta": "falhou", "http": 302, "publicacao": "nao_executada"}


class _Repeticao(_Base):
    def setUp(self) -> None:
        super().setUp()
        self._env_rep = os.environ.pop(renovacao.REPETICAO_ENV, None)

    def tearDown(self) -> None:
        os.environ.pop(renovacao.REPETICAO_ENV, None)
        if self._env_rep is not None:
            os.environ[renovacao.REPETICAO_ENV] = self._env_rep
        super().tearDown()

    def ligar(self) -> None:
        os.environ[renovacao.REPETICAO_ENV] = "1"

    def iniciar(self, agora, *modulos) -> str:
        self.expira(*(modulos or ("financeiro",)), em=agora - timedelta(seconds=2))
        r = self.sondar(agora)
        self.assertEqual(r["acao"], "renovar", r)
        return r["execucao_id"]

    def falhar(self, ex_id, agora, erro, *, evidencia=None, login="falhou", mods=None, estado="falhou",
               cred=True) -> dict:
        atual = renovacao.ler_estado()[0].get("execucao_atual") or {}
        sol = atual.get("modulos_solicitados") or list(session_store.VALID_MODULES)
        corpo = {"estado": estado, "login": login, "modulos": mods if mods is not None else _mods(sol),
                 "erro": erro, "credenciais_enviadas": cred, "duracao_ms": 1000}
        if evidencia is not None:
            corpo["evidencia"] = evidencia
        return renovacao.concluir(ex_id, corpo, agora)

    def ep(self, agora):
        return self.status(agora)["episodio"]


class ContratoCompativelTest(_Repeticao):
    """Política desligada (padrão): as classes novas são aceitas e nada repete."""

    def test_classes_novas_aceitas_e_bloqueiam_como_hoje(self) -> None:
        self.ativar()
        casos = {
            "tela_desconhecida": "revisar_e_liberar",
            "desafio_expirado": "revisar_e_liberar",
            "transacao_invalida": "revisar_e_liberar",
            "credencial_rejeitada": "intervencao_humana",
            "conta_bloqueada": "intervencao_humana",
            "codigo_rejeitado": "intervencao_humana",
            "solicitacao_negada": "intervencao_humana",
        }
        for i, (erro, acao) in enumerate(casos.items()):
            with self.subTest(erro=erro):
                self._novo_dir()
                self.ativar()
                ex_id = self.iniciar(T0)
                corpo = self.falhar(ex_id, T0 + MIN, erro, evidencia={"credencial_na_etapa": "nao"})
                self.assertEqual(corpo["execucao"]["erro"], erro)
                self.assertEqual(corpo["execucao"]["proxima_acao"], acao)
                ep = self.ep(T0 + MIN)
                self.assertTrue(ep["bloqueado"])
                self.assertEqual(ep["bloqueio_motivo"], "falha_login")
                self.expira("financeiro", em=T0 + 10 * MIN)
                self.assertEqual(self.sondar(T0 + 10 * MIN + timedelta(seconds=5))["acao"], "nenhuma")

    def test_evidencia_ausente_fica_desconhecida_e_invalida_recusada(self) -> None:
        self.ativar()
        ex_id = self.iniciar(T0)
        with self.assertRaises(renovacao.Recusa):
            self.falhar(ex_id, T0 + MIN, "tela_desconhecida", evidencia={"credencial_na_etapa": "talvez"})
        with self.assertRaises(renovacao.Recusa):
            self.falhar(ex_id, T0 + MIN, "tela_desconhecida", evidencia={"outro": True})
        with self.assertRaises(renovacao.Recusa):
            self.falhar(ex_id, T0 + MIN, "erro_inventado")
        corpo = self.falhar(ex_id, T0 + MIN, "tela_desconhecida")
        self.assertEqual(corpo["execucao"]["evidencia"], {"credencial_na_etapa": "desconhecido"})

    def test_estado_gravado_pela_versao_anterior_continua_legivel(self) -> None:
        self.ativar()
        ex_id = self.iniciar(T0)
        self.falhar(ex_id, T0 + MIN, "login_falhou")
        caminho = renovacao.estado_path()
        dados = json.loads(caminho.read_text(encoding="utf-8"))
        dados["episodio"].pop("orcamento")
        for d in dados["episodio"]["modulos_estado"].values():
            for chave in ("repetir", "recuperacao_vista_em", "recuperacao_hash"):
                d.pop(chave)
        dados["ultima_execucao"].pop("evidencia")
        caminho.write_text(json.dumps(dados), encoding="utf-8")
        estado, ilegivel = renovacao.ler_estado()
        self.assertFalse(ilegivel)
        self.assertEqual(estado["episodio"]["orcamento"]["execucoes"], 0)
        self.assertTrue(estado["episodio"]["bloqueado"])

    def test_desligada_nao_repete_mesmo_com_evidencia(self) -> None:
        self.ativar()
        ex_id = self.iniciar(T0)
        self.falhar(ex_id, T0 + MIN, "tela_desconhecida", evidencia={"credencial_na_etapa": "nao"})
        self.expira("financeiro", em=T0 + 20 * MIN)
        self.assertEqual(self.sondar(T0 + 20 * MIN + timedelta(seconds=5))["acao"], "nenhuma")
        self.assertEqual(self.status(T0 + 21 * MIN)["estado"], "bloqueada")


class PoliticaTest(_Repeticao):
    def setUp(self) -> None:
        super().setUp()
        self.ligar()
        self.ativar()

    def test_tela_desconhecida_sem_credencial_repete_depois_de_5_e_15_min(self) -> None:
        ex1 = self.iniciar(T0)
        self.falhar(ex1, T0 + MIN, "tela_desconhecida", evidencia={"credencial_na_etapa": "nao"})
        ep = self.ep(T0 + MIN)
        self.assertFalse(ep["bloqueado"])
        self.assertEqual(ep["orcamento"]["execucoes"], 1)
        st = self.status(T0 + 2 * MIN)
        self.assertEqual(st["motivo_estado"], "aguardando_repeticao")
        # Antes de 5 min do fim: nada, mesmo com evidência fresca.
        self.expira("financeiro", em=T0 + 5 * MIN)
        self.assertEqual(self.sondar(T0 + 5 * MIN + timedelta(seconds=5))["acao"], "nenhuma")
        # Depois: conferência fresca, posterior à hora prevista.
        ex2 = self.iniciar(T0 + 6 * MIN + timedelta(seconds=10))
        self.assertEqual(self.ep(T0 + 7 * MIN)["orcamento"]["execucoes"], 2)
        self.falhar(ex2, T0 + 7 * MIN, "tela_desconhecida", evidencia={"credencial_na_etapa": "nao"})
        proxima = conexao.parse_iso(self.ep(T0 + 7 * MIN)["orcamento"]["proxima_em"])
        self.assertEqual(proxima, T0 + 22 * MIN)
        self.expira("financeiro", em=T0 + 20 * MIN)
        self.assertEqual(self.sondar(T0 + 20 * MIN + timedelta(seconds=5))["acao"], "nenhuma")
        ex3 = self.iniciar(T0 + 23 * MIN)
        self.falhar(ex3, T0 + 24 * MIN, "tela_desconhecida", evidencia={"credencial_na_etapa": "nao"})
        ep = self.ep(T0 + 24 * MIN)
        self.assertTrue(ep["bloqueado"])
        self.assertEqual(ep["bloqueio_motivo"], "orcamento_esgotado")
        self.assertEqual(ep["orcamento"]["execucoes"], 3)
        self.expira("financeiro", em=T0 + 60 * MIN)
        self.assertEqual(self.sondar(T0 + 60 * MIN + timedelta(seconds=5))["acao"], "nenhuma")

    def test_tela_desconhecida_com_credencial_ou_sem_prova_bloqueia(self) -> None:
        for ev in ({"credencial_na_etapa": "sim"}, {"credencial_na_etapa": "desconhecido"}, None):
            with self.subTest(evidencia=ev):
                self._novo_dir()
                self.ativar()
                ex_id = self.iniciar(T0)
                self.falhar(ex_id, T0 + MIN, "tela_desconhecida", evidencia=ev)
                ep = self.ep(T0 + MIN)
                self.assertTrue(ep["bloqueado"])
                self.assertEqual(ep["bloqueio_motivo"], "falha_login")

    def test_erros_genericos_e_recusas_nao_repetem(self) -> None:
        for erro in ("login_falhou", "desconhecido", "saida_inesperada", "prazo_excedido", "credencial_rejeitada",
                     "conta_bloqueada", "solicitacao_negada", "conta_divergente", "mfa_herdado_ou_ambiguo",
                     "politica_inesperada", "autenticacao_recusada"):
            with self.subTest(erro=erro):
                self._novo_dir()
                self.ativar()
                ex_id = self.iniciar(T0)
                self.falhar(ex_id, T0 + MIN, erro, evidencia={"credencial_na_etapa": "nao"})
                self.assertTrue(self.ep(T0 + MIN)["bloqueado"])

    def test_totp_fica_desligado_mesmo_com_evidencia(self) -> None:
        ex_id = self.iniciar(T0)
        self.falhar(ex_id, T0 + MIN, "codigo_rejeitado",
                    evidencia={"credencial_na_etapa": "sim", "relogio_verificado": True, "codigo_novo": True})
        ep = self.ep(T0 + MIN)
        self.assertTrue(ep["bloqueado"])
        self.assertEqual(ep["orcamento"]["totp"], 0)

    def test_coleta_302_repete_uma_vez_so_o_modulo_pendente(self) -> None:
        ex1 = self.iniciar(T0, "academico", "financeiro")
        mods = _mods(["academico", "financeiro"], academico=_OK, financeiro=_C302)
        self.falhar(ex1, T0 + MIN, "coleta_falhou", login="ok", mods=mods)
        ep = self.ep(T0 + MIN)
        self.assertTrue(ep["modulos_estado"]["academico"]["resolvido"])
        self.assertFalse(ep["modulos_estado"]["financeiro"]["bloqueado"])
        self.assertEqual(ep["orcamento"]["coleta_302"], 1)
        r = None
        self.expira("financeiro", em=T0 + 7 * MIN)
        r = self.sondar(T0 + 7 * MIN + timedelta(seconds=5))
        self.assertEqual(r["acao"], "renovar")
        self.assertEqual(r["modulos"], ["financeiro"])
        self.falhar(r["execucao_id"], T0 + 8 * MIN, "coleta_falhou", login="ok",
                    mods=_mods(["financeiro"], financeiro=_C302))
        ep = self.ep(T0 + 8 * MIN)
        self.assertTrue(ep["modulos_estado"]["financeiro"]["bloqueado"])
        self.assertEqual(ep["modulos_estado"]["financeiro"]["bloqueio_motivo"], "orcamento_esgotado")
        self.assertEqual(ep["orcamento"]["execucoes"], 2)

    def test_modulo_que_entra_depois_nao_ganha_orcamento(self) -> None:
        agora = T0
        for i in range(3):
            ex_id = self.iniciar(agora)
            self.falhar(ex_id, agora + MIN, "tela_desconhecida", evidencia={"credencial_na_etapa": "nao"})
            agora += 20 * MIN
        self.assertEqual(self.ep(agora)["orcamento"]["execucoes"], 3)
        self.expira("academico", "financeiro", em=agora)
        self.assertEqual(self.sondar(agora + timedelta(seconds=5))["acao"], "nenhuma")
        ep = self.ep(agora + timedelta(seconds=5))
        self.assertIn("academico", ep["modulos_estado"])
        self.assertEqual(ep["orcamento"]["execucoes"], 3)

    def test_reinicio_mantem_orcamento_e_espera(self) -> None:
        ex1 = self.iniciar(T0)
        self.falhar(ex1, T0 + MIN, "tela_desconhecida", evidencia={"credencial_na_etapa": "nao"})
        gravado = json.loads(renovacao.estado_path().read_text(encoding="utf-8"))
        self.assertEqual(gravado["episodio"]["orcamento"]["execucoes"], 1)
        self.assertIsNotNone(gravado["episodio"]["orcamento"]["proxima_em"])
        # "Reinício": só o arquivo conta; nenhuma memória do processo.
        renovacao.estado_path().write_text(json.dumps(gravado), encoding="utf-8")
        self.expira("financeiro", em=T0 + 3 * MIN)
        self.assertEqual(self.sondar(T0 + 3 * MIN + timedelta(seconds=5))["acao"], "nenhuma")
        self.iniciar(T0 + 7 * MIN)

    def test_agenda_fechada_e_virada_do_dia_nao_renovam_orcamento(self) -> None:
        ex1 = self.iniciar(T0)
        self.falhar(ex1, T0 + MIN, "tela_desconhecida", evidencia={"credencial_na_etapa": "nao"})
        self.agenda("08:00", "09:00")  # fechada às 12:00 de São Paulo
        self.expira("financeiro", em=T0 + 10 * MIN)
        self.assertEqual(self.sondar(T0 + 10 * MIN + timedelta(seconds=5))["acao"], "nenhuma")
        dia_seguinte = T0 + timedelta(days=1)
        self.agenda("00:00", "23:59")
        self.expira("financeiro", em=dia_seguinte)
        r = self.sondar(dia_seguinte + timedelta(seconds=5))
        self.assertEqual(r["acao"], "renovar")
        self.assertEqual(self.ep(dia_seguinte + timedelta(seconds=5))["orcamento"]["execucoes"], 2)

    def test_concorrencia_uma_atribuicao_por_repeticao(self) -> None:
        ex1 = self.iniciar(T0)
        self.falhar(ex1, T0 + MIN, "tela_desconhecida", evidencia={"credencial_na_etapa": "nao"})
        agora = T0 + 7 * MIN
        self.expira("financeiro", em=agora - timedelta(seconds=2))
        respostas = []

        def sondar(executor):
            respostas.append(renovacao.sondar({"executor_id": executor, "trava_livre": True}, agora))

        threads = [threading.Thread(target=sondar, args=(f"{i:08x}",)) for i in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(sum(1 for r in respostas if r["acao"] == "renovar"), 1)
        self.assertEqual(self.ep(agora)["orcamento"]["execucoes"], 2)

    def test_publicacao_incerta_nao_repete_e_reconcilia_com_duas_sondas(self) -> None:
        ex1 = self.iniciar(T0)
        incerta = {"coleta": "ok", "http": 200, "publicacao": "incerto", "vinculo": None, "sessao_validada": True}
        corpo = self.falhar(ex1, T0 + MIN, None, login="ok", estado="concluida",
                            mods=_mods(["financeiro"], financeiro=incerta))
        self.assertEqual(corpo["execucao"]["estado"], "incerta")
        ep = self.ep(T0 + MIN)
        self.assertEqual(ep["modulos_estado"]["financeiro"]["bloqueio_motivo"], "resultado_incerto")
        # Uma sonda autenticada na versão gravada: ainda não fecha.
        self.ka({}, T0 + 3 * MIN)
        self.assertIsNotNone(self.ep(T0 + 3 * MIN + timedelta(seconds=1)))
        # Segunda sonda, de ciclo posterior, na mesma versão: reconciliada e episódio encerrado.
        self.ka({}, T0 + 9 * MIN)
        self.assertIsNone(self.ep(T0 + 9 * MIN + timedelta(seconds=1)))
        self.assertEqual(len({x["id"] for x in self.linhas_execucoes()}), 1)

    def test_recuperacao_com_mesmo_hash_suspende_e_confirma(self) -> None:
        self.ativar(False)
        self.expira("financeiro", em=T0)
        self.ativar(True)
        self.ka({}, T0 + 3 * MIN)  # 200 autenticado, mesmo hash
        st = self.status(T0 + 3 * MIN + timedelta(seconds=1))
        self.assertEqual(st["motivo_estado"], "confirmando_recuperacao")
        self.assertIsNotNone(st["episodio"]["modulos_estado"]["financeiro"]["recuperacao_vista_em"])
        self.assertEqual(self.sondar(T0 + 3 * MIN + timedelta(seconds=2))["acao"], "nenhuma")
        # Nova expiração antes da confirmação: volta a pendente.
        self.expira("financeiro", em=T0 + 8 * MIN)
        ep = self.ep(T0 + 8 * MIN + timedelta(seconds=1))
        self.assertIsNone(ep["modulos_estado"]["financeiro"]["recuperacao_vista_em"])
        # Duas sondas autenticadas seguidas: encerra sem execução.
        self.ka({}, T0 + 14 * MIN)
        self.status(T0 + 14 * MIN + timedelta(seconds=1))
        self.ka({}, T0 + 20 * MIN)
        self.assertIsNone(self.ep(T0 + 20 * MIN + timedelta(seconds=1)))

    def test_liberar_da_orcamento_novo_auditado_sem_recuperar(self) -> None:
        agora = T0
        for _ in range(3):
            ex_id = self.iniciar(agora)
            self.falhar(ex_id, agora + MIN, "tela_desconhecida", evidencia={"credencial_na_etapa": "nao"})
            agora += 20 * MIN
        ep = self.ep(agora)
        versao = renovacao.ler_estado()[0]["config"]["versao"]
        corpo = renovacao.liberar({"episodio_id": ep["id"], "versao": versao}, agora)
        orc = corpo["episodio"]["orcamento"]
        self.assertEqual(orc["execucoes"], 0)
        self.assertEqual(orc["liberacoes"][-1]["execucoes_antes"], 3)
        self.assertEqual(orc["liberacoes"][-1]["modulos"], ["financeiro"])
        self.assertFalse(corpo["episodio"]["modulos_estado"]["financeiro"]["resolvido"])
        self.assertIsNotNone(self.ep(agora))
        self.iniciar(agora + 5 * MIN)

    def test_reexpiracao_no_episodio_usa_saldo(self) -> None:
        ex1 = self.iniciar(T0, "academico", "financeiro")
        mods = _mods(["academico", "financeiro"], academico=_OK, financeiro=_C302)
        self.falhar(ex1, T0 + MIN, "coleta_falhou", login="ok", mods=mods)
        # Acadêmico (resolvido) expira de novo dentro do episódio aberto.
        self.expira("academico", "financeiro", em=T0 + 7 * MIN)
        r = self.sondar(T0 + 7 * MIN + timedelta(seconds=5))
        self.assertEqual(r["acao"], "renovar")
        self.assertEqual(r["modulos"], ["academico", "financeiro"])
        self.assertEqual(self.ep(T0 + 8 * MIN)["orcamento"]["execucoes"], 2)

    def test_sucesso_fecha_e_nova_expiracao_abre_outro_episodio(self) -> None:
        ex1 = self.iniciar(T0)
        corpo = renovacao.concluir(ex1, {"estado": "concluida", "login": "ok",
                                         "modulos": _mods(["financeiro"], financeiro=_OK),
                                         "credenciais_enviadas": True}, T0 + MIN)
        self.assertEqual(corpo["execucao"]["estado"], "concluida")
        self.assertIsNone(self.ep(T0 + MIN))
        self.expira("financeiro", em=T0 + 30 * MIN)
        ep = self.ep(T0 + 30 * MIN + timedelta(seconds=1))
        self.assertEqual(ep["orcamento"]["execucoes"], 0)


class IndisponibilidadeIsoladaTest(_Base):
    def _pausa(self, modulo: str, status: int) -> str:
        versao = session_store.read_module_cookies(modulo)
        agora = int(T0.timestamp() * 1000)
        session_keepalive._pausa_confirmada(modulo, None, agora, 0, "indisponivel_siaa", 0, versao, status)
        return session_store.ler_disponibilidade()["estado"]

    def test_503_isolado_com_outro_modulo_saudavel_nao_pausa(self) -> None:
        self.ka({"financeiro": "indisponivel_siaa"}, T0 - MIN)
        self.assertEqual(self._pausa("financeiro", 503), "disponivel")

    def test_falha_de_rede_continua_pausando(self) -> None:
        self.ka({"financeiro": "indisponivel_siaa"}, T0 - MIN)
        self.assertEqual(self._pausa("financeiro", 0), "pausa")

    def test_503_sem_prova_de_saude_do_outro_pausa(self) -> None:
        self.ka({"academico": "indisponivel_siaa", "financeiro": "indisponivel_siaa"}, T0 - MIN)
        self.assertEqual(self._pausa("financeiro", 503), "pausa")

    def test_saude_antiga_do_outro_nao_vale(self) -> None:
        self.ka({"financeiro": "indisponivel_siaa"}, T0 - timedelta(minutes=30))
        self.assertEqual(self._pausa("financeiro", 503), "pausa")
