"""Executor que some no meio da execução (queda do servidor), com a API real em aberturas seguidas."""

from __future__ import annotations

import unittest
from datetime import timedelta
from unittest.mock import patch

from src import renovacao, renovacao_abertura as ra, session_store
from tests import test_autonomia_abertura as ab
from tests.test_autonomia_abertura import AC, AMBOS

LOGIN = ("login_local", "credenciais_enviadas", "login_remoto", "autenticado")


def _falha(sol):
    return 60, {"estado": "falhou", "login": "falhou", "erro": "login_falhou", "credenciais_enviadas": False,
                "modulos": ab._mods(sol)}


class QuedaDuranteLoginTest(ab.AberturaTest):
    etapas: tuple = ()
    publica = False
    informa = True

    def rodar(self, ex_id, t, dur, corpo):
        for i, etapa in enumerate(self.etapas):
            renovacao.progresso(ex_id, {"etapa": etapa}, t + timedelta(seconds=5 * i))
        if self.publica:
            self.serie += 1
            session_store.save_module_cookies(AC, f"JSESSIONID=ficticio{self.serie}", publicacao_id=f"{self.serie:032x}")
            self.vivo[AC] = True
        if self.informa:
            renovacao.interrompida(ex_id, {"motivo": "reinicio_executor"}, t + timedelta(seconds=60))
            return t + timedelta(seconds=60)
        return t + timedelta(seconds=200)  # nunca volta: a API encerra pelo lease

    def dias(self, etapas, publica=False, informa=True, quantos=3):
        self.etapas, self.publica, self.informa = etapas, publica, informa
        total = []
        with patch.dict(ab.CENARIOS, {"x": (AMBOS, None, [_falha] * 9, None)}):
            for i, dia in enumerate((17, 18, 19, 20)[:quantos]):
                self.vivo = dict.fromkeys(AMBOS, False)
                total.append(self.manha("x", dict(ab.PROPOSTA), dia=dia, ate=(8, 31), novo=i == 0)["execs"])
        return total

    def test_antes_do_login_reavalia_uma_vez_por_dia(self):
        self.assertEqual(self.dias(("preparacao", "navegador")), [1, 1, 1])

    def test_no_login_sem_aviso_de_credencial_espera_pessoa(self):
        for etapas in (("login_local",), ("login_local", "login_remoto")):
            for informa in (True, False):
                with self.subTest(etapas=etapas, informa=informa):
                    self.assertEqual(self.dias(etapas, informa=informa), [1, 0, 0])

    def test_credencial_avisada_espera_pessoa(self):
        self.assertEqual(self.dias(LOGIN[:2]), [1, 0, 0])

    def test_depois_do_login_aceito_reavalia_uma_vez_por_dia(self):
        self.assertEqual(self.dias((*LOGIN, "coleta_academico")), [1, 1, 1])

    def test_publicacao_parcial_nunca_repete_no_mesmo_dia(self):
        self.assertTrue(all(n <= 1 for n in self.dias((*LOGIN, "coleta_academico", "publicacao"), publica=True)))


for _nome in [n for n in dir(ab.AberturaTest) if n.startswith("test_")]:
    setattr(QuedaDuranteLoginTest, _nome, None)  # só o simulador é herdado, não os cenários


class OrdemTest(unittest.TestCase):
    @staticmethod
    def _ex(n, **k):
        return {"criada_em": f"2026-12-{n}T10:30:00Z", "estado": "interrompida", "credenciais_enviadas": True, **k}

    def test_finalizando_nao_prova_login(self):
        """O executor informa ``finalizando`` antes de todo relato final, inclusive sem ter entrado."""
        for estado in ("incerta", "interrompida"):
            for vistas in (["login_local", "credenciais_enviadas", "finalizando"],
                           ["login_remoto", "credenciais_enviadas", "finalizando"], None):
                with self.subTest(estado=estado, vistas=vistas):
                    ex = self._ex(17, estado=estado, ultimo_progresso={"etapa": "finalizando"})
                    if vistas:
                        ex["etapas_vistas"] = vistas
                    self.assertTrue(ra.autenticacao_em_aberto([ex]))
        aceito = self._ex(17, etapas_vistas=["autenticado", "finalizando"], ultimo_progresso={"etapa": "finalizando"})
        self.assertFalse(ra.autenticacao_em_aberto([aceito]))

    def test_queda_autenticada_nao_apaga_recusa_posterior(self):
        ok = self._ex(17, ultimo_progresso={"etapa": "coleta_academico"})
        recusa = self._ex(18, estado="falhou", login="falhou", erro="credencial_rejeitada")
        self.assertFalse(ra.autenticacao_em_aberto([ok]))
        self.assertTrue(ra.autenticacao_em_aberto([ok, recusa]))

    def test_etapa_desconhecida_com_credencial_fica_pendente(self):
        self.assertTrue(ra.autenticacao_em_aberto([self._ex(17, ultimo_progresso={"etapa": "nova"})]))
