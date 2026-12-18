"""Exportação de diagnóstico, formato 2: orçamento, elegibilidade, versões, publicações e quedas.

Offline (diretório temporário, relógio injetado). Prova também que nenhum id, hash, sal, cookie ou
identificador de publicação/execução/episódio aparece nas seções novas, e que eventos antigos
(sem os campos do #85/#90) continuam exportados.
"""

from __future__ import annotations

import json
import os
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from src import conexao, diagnostico, renovacao, session_store
from tests.test_diagnostico import _Diag
from tests.test_renovacao import EXECUTOR, T0

iso = conexao.iso


class _V2(_Diag):
    def corpo(self, query: str = "") -> dict:
        r = self.get(query)
        self.assertEqual(r.status_code, 200)
        return r.get_json()

    def episodio_bloqueado(self) -> list[str]:
        """Episódio com o Financeiro bloqueado depois de uma automática que falhou."""
        self.ativar()
        self.expira("financeiro", em=T0 - timedelta(minutes=10))
        r = self.sondar(T0 - timedelta(minutes=9))
        renovacao.progresso(r["execucao_id"], {"etapa": "credenciais_enviadas"}, T0 - timedelta(minutes=8))
        self.concluir(r["execucao_id"], "falhou", T0 - timedelta(minutes=7), login="falhou", pub="nao_executada",
                      erro="conta_divergente")
        return [r["execucao_id"], renovacao.status(T0 - timedelta(minutes=6))["episodio"]["id"]]


class FormatoTest(_V2):
    def test_versao_2_e_secoes_novas(self) -> None:
        corpo = self.corpo()
        self.assertEqual(corpo["versao_formato"], 2)
        for chave in ("versoes", "publicacoes", "quedas"):
            self.assertIn(chave, corpo)
        for chave in ("orcamento", "elegibilidade", "coletor_remoto", "episodio_anterior"):
            self.assertIn(chave, corpo["renovacao"])


class OrcamentoElegibilidadeTest(_V2):
    def test_sem_episodio_orcamento_inteiro_e_sem_queda(self) -> None:
        self.ativar()
        ren = self.corpo()["renovacao"]
        self.assertEqual(ren["orcamento"], {"episodio_aberto": False, "limite": 3, "execucoes": 0, "saldo": 3,
                                            "coleta_302": 0, "totp": 0, "proxima_em": None, "ultima_falha": None,
                                            "liberacoes": 0})
        for m in session_store.VALID_MODULES:
            self.assertEqual(ren["elegibilidade"][m], {"elegivel": False, "motivo": "sem_queda", "bloqueio_motivo": None})

    def test_episodio_bloqueado_saldo_e_motivo_por_modulo(self) -> None:
        self.episodio_bloqueado()
        ren = self.corpo()["renovacao"]
        orc = ren["orcamento"]
        self.assertTrue(orc["episodio_aberto"])
        self.assertEqual((orc["limite"], orc["execucoes"], orc["saldo"]), (3, 1, 2))
        self.assertEqual(ren["elegibilidade"]["financeiro"],
                         {"elegivel": False, "motivo": "bloqueado", "bloqueio_motivo": "falha_login"})
        self.assertEqual(ren["elegibilidade"]["academico"]["motivo"], "sem_queda")
        self.assertEqual(ren["episodio"]["idade_s"], 600)

    def test_saldo_nunca_negativo_e_ultima_falha_sanitizada(self) -> None:
        ep = {"orcamento": {"limite": 3, "execucoes": 5, "liberacoes": [{"em": "x"}], "ultima_falha": "Texto Livre!"}}
        orc = diagnostico._orcamento(ep)
        self.assertEqual((orc["saldo"], orc["liberacoes"], orc["ultima_falha"]), (0, 1, None))

    def test_modulo_livre_recebe_o_motivo_geral(self) -> None:
        self.ativar()
        self.expira("financeiro", em=T0 - timedelta(minutes=2))
        versao = renovacao.ler_estado()[0]["config"]["versao"]
        renovacao.salvar_suspensao({"suspensa": True, "versao": versao}, T0 - timedelta(minutes=1))
        eleg = self.corpo()["renovacao"]["elegibilidade"]
        self.assertEqual(eleg["financeiro"], {"elegivel": False, "motivo": "suspensa", "bloqueio_motivo": None})

    def test_modulo_elegivel_sem_motivo(self) -> None:
        self.ativar()
        self.expira("financeiro", em=T0 - timedelta(seconds=30))
        eleg = self.corpo()["renovacao"]["elegibilidade"]
        self.assertEqual(eleg["financeiro"], {"elegivel": True, "motivo": None, "bloqueio_motivo": None})

    def test_estado_ilegivel(self) -> None:
        renovacao.estado_path().write_text("{nao json", encoding="utf-8")
        eleg = self.corpo()["renovacao"]["elegibilidade"]
        self.assertTrue(all(v == {"elegivel": False, "motivo": "estado_ilegivel"} for v in eleg.values()))

    def test_coletor_remoto_sem_id(self) -> None:
        self.episodio_bloqueado()
        col = self.corpo()["renovacao"]["coletor_remoto"]
        self.assertEqual(col["visto_em"], iso(T0 - timedelta(minutes=7), ms=True))  # o concluir também atualiza
        self.assertEqual((col["visto_ha_s"], col["trava_livre"], col["execucao_em_andamento"]), (420, True, False))


class VersoesTest(_V2):
    def test_commit_so_hex_e_impressao_estavel(self) -> None:
        with patch.dict(os.environ, {"EDUIT_API_COMMIT": "E1BCE468", "EDUIT_COLETOR_COMMIT": "nao-e-hex;rm"}):
            v = self.corpo()["versoes"]
        self.assertEqual(v["api"]["commit"], "e1bce468")
        self.assertIsNone(v["coletor"]["commit"])
        self.assertRegex(v["api"]["impressao_codigo"], r"^[0-9a-f]{16}$")
        self.assertEqual(v["api"]["impressao_codigo"], diagnostico._impressao_api())

    def test_sem_variaveis_commit_nulo(self) -> None:
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("EDUIT_API_COMMIT", None)
            os.environ.pop("EDUIT_COLETOR_COMMIT", None)
            v = self.corpo()["versoes"]
        self.assertEqual((v["api"]["commit"], v["coletor"]["commit"]), (None, None))


class PublicacoesTest(_V2):
    def test_ultima_publicacao_valida_e_vinculo_sem_id(self) -> None:
        self.ativar()
        self.expira("financeiro", em=T0 - timedelta(minutes=10))
        r = self.sondar(T0 - timedelta(minutes=9))
        renovacao.progresso(r["execucao_id"], {"etapa": "publicacao"}, T0 - timedelta(minutes=8))
        self.concluir(r["execucao_id"], "concluida", T0 - timedelta(minutes=7))
        texto = self.get().get_data(as_text=True)
        pub = json.loads(texto)["publicacoes"]
        self.assertEqual(pub["financeiro"]["ultima_valida_em"], iso(T0 - timedelta(minutes=7), ms=True))
        self.assertEqual(pub["financeiro"]["ultima_valida_tipo"], "automatica")
        self.assertIsNone(pub["academico"]["ultima_valida_em"])  # não solicitado na execução
        self.assertEqual(pub["academico"]["vinculo_atual"], "publicacao")
        self.assertNotIn("e" * 32, texto)
        self.assertNotIn(r["execucao_id"], texto)

    def test_publicacao_sem_sessao_validada_nao_conta(self) -> None:
        ex = {"fim": iso(T0, ms=True), "tipo": "manual",
              "modulos": {"academico": {"publicacao": "ok", "sessao_validada": False}}}
        self.assertIsNone(diagnostico._publicacoes([ex])["academico"]["ultima_valida_em"])


class QuedasTest(_V2):
    def queda(self, em, **extra):
        return self.evento(em, classe="sessao_expirada", motivo="login_confirmado_get", etapa="get_inicial",
                           modo="get_fallback", status_http=302, origem="reabertura", **extra)

    def test_queda_com_diagnostico_e_retorno_espontaneo(self) -> None:
        self.eventos_brutos([
            self.evento(T0 - timedelta(hours=3)),
            self.queda(T0 - timedelta(hours=2), get_destino="siaa_outro", get_familia="acesso_negado",
                       get_jsessionid="alterado", get_afinidade="nao_recebido", get_marca="caminho",
                       get_caminho="mesmo_modulo", queda_sinal="acesso_negado"),
            self.evento(T0 - timedelta(hours=1), retorno="mesma_sessao", queda_s=3600),
        ])
        q = self.corpo()["quedas"]["academico"]
        self.assertFalse(q["aberta"])
        self.assertEqual(len(q["quedas"]), 1)
        ini, fim = q["quedas"][0]["inicio"], q["quedas"][0]["fim"]
        self.assertEqual((ini["get_destino"], ini["get_familia"], ini["queda_sinal"], ini["status_http"]),
                         ("siaa_outro", "acesso_negado", "acesso_negado", 302))
        self.assertEqual((fim["retorno"], fim["queda_s"], fim["duracao_observada_s"], fim["origem_recuperacao"]),
                         ("mesma_sessao", 3600, 3600, "espontanea"))

    def test_retorno_por_renovacao_manual(self) -> None:
        ex = {"fim": iso(T0 - timedelta(minutes=10), ms=True), "tipo": "manual",
              "modulos": {"academico": {"publicacao": "ok", "sessao_validada": True}}}
        self.assertEqual(diagnostico._origem_recuperacao("indeterminado", T0 - timedelta(minutes=5), [ex],
                                                         "academico"), "renovacao_manual")
        self.assertEqual(diagnostico._origem_recuperacao("indeterminado", T0 + timedelta(hours=1), [ex],
                                                         "academico"), "indeterminada")

    def test_eventos_antigos_sem_campos_novos(self) -> None:
        antigos = [{"em": iso(T0 - timedelta(hours=2), ms=True), "modulo": "financeiro", "classe": "sessao_expirada",
                    "motivo": "get_inicial", "etapa": "get", "modo": "get", "status_http": 302, "duracao_ms": 5,
                    "origem": "agendada"}]
        self.eventos_brutos(antigos)
        corpo = self.corpo()
        q = corpo["quedas"]["financeiro"]
        self.assertTrue(q["aberta"])
        self.assertIsNone(q["quedas"][0]["fim"])
        self.assertIsNone(q["quedas"][0]["inicio"]["get_destino"])
        self.assertEqual(corpo["sondas"][0]["status_http"], 302)

    def test_nada_de_identidade_da_queda_sai(self) -> None:
        sal, jsid, versao, pub = "1" * 32, "a" * 64, "b" * 64, "c" * 32
        (Path(session_store.COOKIES_DIR) / ".classificacao_quedas.json").write_text(json.dumps({
            "versao": 1, "sal": sal, "modulos": {"academico": {
                "ultimo": {"classe": "sessao_expirada", "em": iso(T0, ms=True)},
                "queda": {"em": iso(T0, ms=True), "identidade": {"jsid": jsid, "versao": versao,
                                                                 "publicacao_id": pub, "origem": "sonda"}}}}}),
            encoding="utf-8")
        ids = self.episodio_bloqueado()
        texto = self.get().get_data(as_text=True)
        for valor in (sal, jsid, versao, pub, EXECUTOR, *ids, "e" * 32):
            self.assertNotIn(valor, texto)


class ElegibilidadeReflete_A_DecisaoTest(_V2):
    """A elegibilidade exportada é a decisão que o ``sondar`` tomaria no mesmo instante (mesma cópia
    do estado, relógio injetado): nada de regra própria no diagnóstico."""

    NOITE = T0 + timedelta(hours=15)  # 03:00 em São Paulo: agenda fechada

    def exportada(self, agora) -> dict:
        corpo = diagnostico.exportar(agora - timedelta(hours=1), agora, agora)
        return corpo["renovacao"]["elegibilidade"]

    def decisao(self, agora) -> set:
        r = self.sondar(agora)
        if r.get("acao") != "renovar":
            return set()
        return set(renovacao.ler_estado()[0]["execucao_atual"]["modulos_solicitados"])

    def conferir(self, expirados, em, agora) -> dict:
        conexao.gravar_json_atomico(conexao.agenda_path(), {"ativa": True, "dias": [0, 1, 2, 3, 4, 5],
                                                            "inicio": "07:30", "fim": "23:51", "versao": 1})
        self.ativar()
        if expirados:
            self.expira(*expirados, em=em)
        eleg = self.exportada(agora)
        self.assertEqual({m for m, d in eleg.items() if d["elegivel"]}, self.decisao(agora))
        return eleg

    def test_antes_do_episodio_individual(self) -> None:
        for m in ("academico", "financeiro"):
            with self.subTest(m=m):
                self.setUp()
                eleg = self.conferir([m], T0 - timedelta(seconds=30), T0)
                self.assertEqual(eleg[m], {"elegivel": True, "motivo": None, "bloqueio_motivo": None})
                outro = "financeiro" if m == "academico" else "academico"
                self.assertEqual(eleg[outro]["motivo"], "sem_queda")
                self.tearDown()

    def test_antes_do_episodio_simultanea(self) -> None:
        eleg = self.conferir(["academico", "financeiro"], T0 - timedelta(seconds=30), T0)
        self.assertTrue(eleg["academico"]["elegivel"] and eleg["financeiro"]["elegivel"])

    def test_janela_fechada_mostra_a_queda_e_o_motivo(self) -> None:
        eleg = self.conferir(["academico", "financeiro"], self.NOITE - timedelta(seconds=30), self.NOITE)
        for m in ("academico", "financeiro"):
            self.assertEqual(eleg[m]["motivo"], "janela_fechada", eleg)

    def test_janela_fechada_modulo_saudavel_continua_sem_queda(self) -> None:
        eleg = self.conferir(["financeiro"], self.NOITE - timedelta(seconds=30), self.NOITE)
        self.assertEqual((eleg["financeiro"]["motivo"], eleg["academico"]["motivo"]), ("janela_fechada", "sem_queda"))

    def test_sem_expiracao_ninguem_elegivel(self) -> None:
        eleg = self.conferir([], None, T0)
        self.assertTrue(all(d["motivo"] == "sem_queda" for d in eleg.values()))

    def test_suspensa_ninguem_elegivel_e_motivo_suspensa(self) -> None:
        self.ativar()
        versao = renovacao.ler_estado()[0]["config"]["versao"]
        renovacao.salvar_suspensao({"suspensa": True, "versao": versao}, T0 - timedelta(minutes=1))
        self.expira("financeiro", em=T0 - timedelta(seconds=30))
        eleg = self.exportada(T0)
        self.assertEqual(eleg["financeiro"]["motivo"], "suspensa")
        self.assertEqual(self.decisao(T0), set())

    def test_bloqueado_depois_de_falha_coincide_com_o_sondar(self) -> None:
        self.episodio_bloqueado()
        agora = T0 + timedelta(minutes=5)
        self.expira("financeiro", em=agora - timedelta(seconds=30))
        eleg = self.exportada(agora)
        self.assertEqual(eleg["financeiro"]["motivo"], "bloqueado")
        self.assertEqual({m for m, d in eleg.items() if d["elegivel"]}, self.decisao(agora))
