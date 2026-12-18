"""Reavaliação na abertura: episódio técnico herdado não impede a tentativa do dia. Offline."""

from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone

from src import alertas, conexao, renovacao, renovacao_abertura as ab
from tests.test_renovacao import PEDIDO
from tests.test_renovacao_repeticao import _OK, _Repeticao, _mods

MIN = timedelta(minutes=1)
S5 = timedelta(seconds=5)


def L(dia: int, h: int, m: int = 0) -> datetime:
    """Horário de São Paulo em novembro de 2026 -> UTC. 16/11 é segunda-feira."""
    return datetime(2026, 11, dia, h, m, tzinfo=timezone.utc) + timedelta(hours=3)


AMBOS = ("academico", "financeiro")
FALHOU = {"coleta": "falhou"}


class _Abertura(_Repeticao):
    LIGADA = True

    def setUp(self) -> None:
        super().setUp()
        self.ligar()
        self._ab = os.environ.get(ab.ATIVA_ENV)
        os.environ[ab.ATIVA_ENV] = "1" if self.LIGADA else "0"
        self.preparar()

    def tearDown(self) -> None:
        if self._ab is None:
            os.environ.pop(ab.ATIVA_ENV, None)
        else:
            os.environ[ab.ATIVA_ENV] = self._ab
        super().tearDown()

    def preparar(self) -> None:
        conexao.salvar_agenda({"ativa": True, "dias": [0, 1, 2, 3, 4, 5], "inicio": "07:30", "fim": "23:51",
                               "intervalo_s": 300, "versao": conexao.ler_agenda()[0]["versao"]}, L(16, 7))
        self.ativar()

    def abre(self, dia: int, *modulos, h=7, m=30):
        """Worker ativo desde a abertura e primeira sonda do dia."""
        self.expira(*(modulos or AMBOS), em=L(dia, h, m) + S5, ativo_desde=L(dia, 7, 30))

    def vespera(self, erro="coleta_falhou", login="ok", dia=16, mods=None, cred=True, **kw):
        """Execução automática das 20:00 que termina em bloqueio."""
        self.expira(*AMBOS, em=L(dia, 20), ativo_desde=L(dia, 7, 30))
        r = self.sondar(L(dia, 20) + S5)
        self.assertEqual(r["acao"], "renovar")
        self.falhar(r["execucao_id"], L(dia, 20, 1), erro, login=login, cred=cred,
                    mods=mods or _mods(AMBOS, academico=FALHOU), **kw)
        return renovacao.ler_estado()[0]["episodio"]["id"]


class DesligadaTest(_Abertura):
    LIGADA = False

    def test_desligada_o_bloqueio_da_vespera_impede_a_abertura(self) -> None:
        antigo = self.vespera()
        self.abre(17)
        self.assertEqual(self.sondar(L(17, 7, 31))["acao"], "nenhuma")
        self.assertEqual(renovacao.ler_estado()[0]["episodio"]["id"], antigo)


class ReavaliacaoTest(_Abertura):
    def test_bloqueio_tecnico_da_vespera_renova_na_abertura(self) -> None:
        antigo = self.vespera()
        self.abre(17)
        r = self.sondar(L(17, 7, 31))
        self.assertEqual((r["acao"], r["modulos"]), ("renovar", list(AMBOS)))
        estado = renovacao.ler_estado()[0]
        ep = estado["episodio"]
        self.assertNotEqual(ep["id"], antigo)
        self.assertEqual((ep["orcamento"]["limite"], ep["orcamento"]["execucoes"]), (2, 1))
        self.assertEqual(estado["episodio_encerrado"]["id"], antigo)
        self.assertEqual(estado["episodio_encerrado"]["motivo"], "reavaliado_na_abertura")

    def test_no_mesmo_dia_o_bloqueio_continua(self) -> None:
        self.vespera()
        self.expira(*AMBOS, em=L(16, 22), ativo_desde=L(16, 7, 30))
        self.assertEqual(self.sondar(L(16, 22) + S5)["acao"], "nenhuma")

    def test_uma_vez_por_abertura_e_falha_volta_a_bloquear(self) -> None:
        self.vespera()
        self.abre(17)
        r = self.sondar(L(17, 7, 31))
        self.falhar(r["execucao_id"], L(17, 7, 32), "coleta_falhou", login="ok",
                    mods=_mods(AMBOS, academico=FALHOU))
        for h in (8, 12, 20):
            self.abre(17, h=h)
            self.assertEqual(self.sondar(L(17, h, 31))["acao"], "nenhuma")

    def test_repeticao_pendente_da_vespera_e_trocada_antes_da_tentativa(self) -> None:
        """A véspera deixou repetição liberada: a abertura troca o episódio antes de tentar, e a falha de
        hoje não vira outra reavaliação no mesmo dia."""
        ev = {"credencial_na_etapa": "nao", "etapa": "login_local"}
        antigo = self.vespera("tela_desconhecida", "falhou", cred=False, evidencia=ev, mods=_mods(AMBOS))
        self.assertFalse(renovacao.ler_estado()[0]["episodio"]["bloqueado"])
        self.abre(17)
        ids = []
        for h, m in ((7, 31), (7, 45), (8, 10), (8, 40), (12, 0)):
            self.abre(17, h=h, m=m)
            r = self.sondar(L(17, h, m) + 2 * S5)
            if r["acao"] == "renovar":
                ids.append(renovacao.ler_estado()[0]["episodio"]["id"])
                self.falhar(r["execucao_id"], L(17, h, m) + MIN, "tela_desconhecida", login="falhou", cred=False,
                            evidencia=ev, mods=_mods(AMBOS))
        self.assertEqual(len(ids), 2)
        self.assertNotIn(antigo, ids)

    def test_falha_do_proprio_dia_nao_e_reavaliada(self) -> None:
        """Execução de hoje ainda no episódio da véspera (manual, antes da sonda): o bloqueio dela vale hoje."""
        self.vespera()
        self.expira(*AMBOS, em=L(16, 23), ativo_desde=L(17, 7, 30))
        renovacao.solicitar({"pedido_id": PEDIDO, "confirmacao": "substituir_sessoes", "modulos": list(AMBOS)}, L(17, 7, 30) + S5)
        r = self.sondar(L(17, 7, 30) + 2 * S5)
        self.assertEqual(r["acao"], "renovar")
        self.falhar(r["execucao_id"], L(17, 7, 31), "coleta_falhou", login="ok", mods=_mods(AMBOS, academico=FALHOU))
        self.abre(17, h=7, m=40)
        self.assertEqual(self.sondar(L(17, 7, 41))["acao"], "nenhuma")

    def test_reinicio_com_envio_sem_confirmacao_nao_reabre(self):
        self.expira(*AMBOS, em=L(16, 20), ativo_desde=L(16, 7, 30))
        ex = self.sondar(L(16, 20) + S5)["execucao_id"]
        renovacao.progresso(ex, {"etapa": "credenciais_enviadas"}, L(16, 20) + 2 * S5)
        renovacao.interrompida(ex, {"motivo": "reinicio_executor"}, L(16, 20, 1))
        self.abre(17)
        self.assertEqual(self.sondar(L(17, 7, 31))["acao"], "nenhuma")

    def test_orcamento_esgotado_e_resultado_incerto_entram(self) -> None:
        for caso in ("orcamento", "incerto", "interrompida"):
            with self.subTest(caso=caso):
                self._novo_dir()
                self.preparar()
                if caso == "orcamento":
                    self.vespera("tela_desconhecida", "falhou", cred=False,
                                 evidencia={"credencial_na_etapa": "nao", "etapa": "login_local"}, mods=_mods(AMBOS))
                    caminho = renovacao.estado_path()
                    d = json.loads(caminho.read_text(encoding="utf-8"))
                    d["episodio"]["orcamento"]["execucoes"] = 3
                    caminho.write_text(json.dumps(d), encoding="utf-8")
                elif caso == "incerto":
                    self.vespera("publicacao_incerta", estado="incerta",
                                 mods=_mods(AMBOS, academico={"coleta": "ok", "http": 200, "publicacao": "incerto"}))
                else:
                    self.expira(*AMBOS, em=L(16, 20), ativo_desde=L(16, 7, 30))
                    ex = self.sondar(L(16, 20) + S5)["execucao_id"]
                    renovacao.interrompida(ex, {"motivo": "reinicio_executor"}, L(16, 20, 1))
                self.abre(17)
                self.assertEqual(self.sondar(L(17, 7, 31))["acao"], "renovar")

    def test_falha_de_autenticacao_espera_uma_pessoa(self) -> None:
        sim = {"credencial_na_etapa": "sim", "etapa": "login_remoto"}
        for erro, ev, cred in (("credencial_rejeitada", sim, True), ("conta_bloqueada", sim, True),
                               ("codigo_rejeitado", sim, True), ("solicitacao_negada", sim, True),
                               ("politica_inesperada", None, False), ("mfa_herdado_ou_ambiguo", None, False),
                               ("conta_divergente", None, False), ("login_falhou", None, True),
                               ("tela_desconhecida", sim, True)):
            with self.subTest(erro=erro):
                self._novo_dir()
                self.preparar()
                antigo = self.vespera(erro, "falhou", cred=cred, evidencia=ev, mods=_mods(AMBOS))
                for dia in (17, 18):
                    self.abre(dia)
                    self.assertEqual(self.sondar(L(dia, 7, 31))["acao"], "nenhuma")
                self.assertEqual(renovacao.ler_estado()[0]["episodio"]["id"], antigo)

    def test_sem_sonda_de_hoje_nao_reavalia(self) -> None:
        antigo = self.vespera()
        self.expira(*AMBOS, em=L(16, 23), ativo_desde=L(17, 7, 30))
        self.assertEqual(self.sondar(L(17, 7, 45))["acao"], "nenhuma")
        self.assertEqual(renovacao.ler_estado()[0]["episodio"]["id"], antigo)

    def test_pausa_suspensao_e_agenda_fechada_continuam_valendo(self) -> None:
        antigo = self.vespera()
        versao = renovacao.ler_estado()[0]["config"]["versao"]
        renovacao.salvar_suspensao({"suspensa": True, "versao": versao}, L(16, 22))
        self.abre(17)
        self.assertEqual(self.sondar(L(17, 7, 31))["acao"], "nenhuma")
        renovacao.salvar_suspensao({"suspensa": False, "versao": versao + 1}, L(17, 7, 32))
        self.abre(22)  # domingo: sem janela
        self.assertEqual(self.sondar(L(22, 7, 31))["acao"], "nenhuma")
        self.assertEqual(renovacao.ler_estado()[0]["episodio"]["id"], antigo)

    def test_historico_perdido_nao_reavalia(self) -> None:
        self.vespera()
        caminho = renovacao.estado_path()
        d = json.loads(caminho.read_text(encoding="utf-8"))
        d["ultima_execucao"] = None
        caminho.write_text(json.dumps(d), encoding="utf-8")
        renovacao.execucoes_path().unlink(missing_ok=True)
        self.abre(17)
        self.assertEqual(self.sondar(L(17, 7, 31))["acao"], "nenhuma")

    def test_limite_de_aberturas_sem_sucesso(self) -> None:
        self.vespera()
        acoes = []
        for dia in (17, 18, 19, 20, 21, 23, 24):  # 22/11 é domingo
            self.abre(dia)
            r = self.sondar(L(dia, 7, 31))
            acoes.append(r["acao"])
            if r["acao"] == "renovar":
                self.falhar(r["execucao_id"], L(dia, 7, 32), "coleta_falhou", login="ok",
                            mods=_mods(AMBOS, academico=FALHOU))
        self.assertEqual(acoes, ["renovar"] * ab.MAX_SEM_SUCESSO + ["nenhuma"] * 2)

    def test_sucesso_encerra_e_o_proximo_episodio_e_comum(self) -> None:
        self.vespera()
        self.abre(17)
        r = self.sondar(L(17, 7, 31))
        renovacao.concluir(r["execucao_id"], {"estado": "concluida", "login": "ok", "credenciais_enviadas": True,
                                              "modulos": _mods(AMBOS, academico=_OK, financeiro=_OK)}, L(17, 7, 32))
        self.assertIsNone(renovacao.ler_estado()[0]["episodio"])
        self.abre(18)
        self.assertEqual(self.sondar(L(18, 7, 31))["acao"], "renovar")
        ep = renovacao.ler_estado()[0]["episodio"]
        self.assertEqual(ep["orcamento"]["limite"], 3)
        self.assertNotIn("reavaliado", ep)

    def test_so_financeiro_bloqueado_com_academico_expirado_hoje(self) -> None:
        self.vespera(mods=_mods(AMBOS, academico=_OK, financeiro=FALHOU))
        self.abre(17)
        self.assertEqual(self.sondar(L(17, 7, 31))["modulos"], list(AMBOS))

    def test_versao_anterior_le_o_estado_e_o_alerta_nao_normaliza(self) -> None:
        self.vespera()
        self.abre(17)
        self.sondar(L(17, 7, 31))
        estado, ilegivel = renovacao.ler_estado()
        self.assertFalse(ilegivel)
        original = estado["episodio"]["reavaliado"]["desde"]
        ativas, _ = alertas.condicoes({"renovacao": estado, "execucoes": [], "status": None, "agenda": None},
                                      L(17, 7, 32), alertas.Config())
        c = next(c for c in ativas.values() if c.tipo == "renovacao")
        self.assertEqual(c.referencia, original)
