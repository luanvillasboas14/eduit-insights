"""Indicadores pós-implantação: só o período depois do ``desde``, sem misturar versões. Offline."""

from __future__ import annotations

import json
from datetime import timedelta

from ops import indicadores_pos_deploy as ind
from src import conexao, renovacao, session_store
from tests.test_renovacao import PEDIDO, T0, _Base

iso = conexao.iso
DESDE = T0 + timedelta(minutes=10)
AGENDA = {"ativa": True, "dias": [0, 1, 2, 3, 4, 5], "inicio": "07:30", "fim": "23:51", "versao": 1}


class IndicadoresTest(_Base):
    def ev(self, em, modulo, classe, **extra):
        linha = {"em": iso(em, ms=True), "modulo": modulo, "classe": classe, "motivo": "teste", "etapa": "get",
                 "modo": "get", "status_http": 200 if classe == "disponivel" else 302, "duracao_ms": 5,
                 "origem": "agendada", **extra}
        with conexao.eventos_path().open("a", encoding="utf-8") as f:
            f.write(json.dumps(linha) + "\n")

    def montar(self):
        conexao.gravar_json_atomico(conexao.agenda_path(), AGENDA)
        self.ativar()
        # Versão antiga: Financeiro caiu e uma automática falhou ANTES do desde (não entra).
        self.ev(T0, "academico", "disponivel")
        self.ev(T0, "financeiro", "sessao_expirada")
        self.expira("financeiro", em=T0)
        r = self.sondar(T0 + timedelta(minutes=1))
        renovacao.progresso(r["execucao_id"], {"etapa": "credenciais_enviadas"}, T0 + timedelta(minutes=2))
        self.concluir(r["execucao_id"], "falhou", T0 + timedelta(minutes=3), pub="nao_executada", login="falhou",
                      erro="login_falhou")
        # Depois do desde: manual que recupera o Financeiro herdado.
        renovacao.solicitar({"pedido_id": PEDIDO, "modulos": ["financeiro"], "confirmacao": "substituir_sessoes"},
                            DESDE + timedelta(minutes=1))
        r = self.sondar(DESDE + timedelta(minutes=2))
        renovacao.progresso(r["execucao_id"], {"etapa": "publicacao"}, DESDE + timedelta(minutes=3))
        self.concluir(r["execucao_id"], "concluida", DESDE + timedelta(minutes=5))
        self.ev(DESDE + timedelta(minutes=6), "financeiro", "disponivel")
        # Acadêmico: expira 60 min depois e volta sozinho (mesma sessão) 10 min depois.
        self.ev(DESDE + timedelta(minutes=60), "academico", "sessao_expirada", queda_sinal="redirect_login")
        self.ev(DESDE + timedelta(minutes=70), "academico", "disponivel", retorno="mesma_sessao", queda_s=600)
        self.ev(DESDE + timedelta(minutes=120), "academico", "disponivel")

    def test_periodo_separado_e_indicadores_por_modulo(self) -> None:
        self.montar()
        r = ind.gerar(session_store.COOKIES_DIR, DESDE, DESDE + timedelta(minutes=120))
        a, f = r["modulos"]["academico"], r["modulos"]["financeiro"]
        # Financeiro: queda herdada, recuperada pela manual; nada da automática antiga.
        self.assertEqual(f["estado_no_inicio"], "sessao_expirada")
        self.assertEqual(f["queda_herdada"]["origem"], "renovacao_manual")
        self.assertEqual((f["expiracoes"], f["quedas_encerradas"]), (0, []))
        self.assertEqual(f["renovacoes"], {"automaticas": 0, "manuais": 1, "finalizadas": 1, "com_sucesso": 1,
                                           "taxa_sucesso_pct": 100.0, "em_andamento": 0})
        self.assertEqual(f["autenticacoes_realizadas"], 1)
        self.assertEqual(f["falhas_por_etapa"], {})
        # Acadêmico: uma expiração, recuperação espontânea de 10 min, sessão de 60 min (início censurado).
        self.assertEqual(a["expiracoes"], 1)
        self.assertEqual(a["recuperacoes_espontaneas"], 1)
        self.assertEqual(a["tempo_recuperacao_s"], {"medio": 600, "maximo": 600, "n": 1})
        self.assertEqual(a["duracao_sessao_s"]["n_completas"], 0)
        self.assertTrue(a["sessoes_encerradas"][0]["inicio_censurado"])
        self.assertEqual(a["disponibilidade_em_agenda"]["minutos_agenda"], 120)
        self.assertEqual(a["disponibilidade_em_agenda"]["minutos_disponivel"], 110)
        self.assertEqual(r["execucoes_no_periodo"]["total"], 1)
        self.assertEqual(r["intervencoes_humanas"]["renovacoes_manuais"], 1)

    def test_sem_ids_nem_segredos_no_relatorio(self) -> None:
        self.montar()
        r = ind.gerar(session_store.COOKIES_DIR, DESDE, DESDE + timedelta(minutes=120))
        texto = json.dumps(r) + ind.markdown(r)
        for proibido in ("rn-", "ep-", "JSESSIONID", "cookie", "token", "executor_id"):
            self.assertNotIn(proibido, texto)

    def test_markdown_tem_os_indicadores(self) -> None:
        self.montar()
        md = ind.markdown(ind.gerar(session_store.COOKIES_DIR, DESDE, DESDE + timedelta(minutes=120)))
        for item in ("Disponibilidade em agenda", "Expirações", "Recuperações espontâneas", "Taxa de sucesso",
                     "Tempo de recuperação", "Autenticações realizadas", "Intervenções humanas", "Falhas por etapa",
                     "Duração de sessão", "Queda herdada"):
            self.assertIn(item, md)
