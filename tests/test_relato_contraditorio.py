"""Revisão adversarial de 27/12/2026, lado da API: relato contraditório nunca gera repetição e
autenticação remota sem confirmação fica pendente também na abertura seguinte."""

from __future__ import annotations

import copy
import unittest
from datetime import timedelta
from unittest.mock import patch

from src import renovacao, renovacao_abertura
from tests import test_autonomia_abertura as ab
from tests import test_classificacao_tecnica as tc
from tests.test_autonomia_abertura import AC, AMBOS, FI, L

TEC = {"credencial_na_etapa": "sim", "etapa": "login_local", "autenticacao_local": "concluida",
       "falha_tecnica": "desconectado"}
BASE = {"estado": "falhou", "login": "falhou", "erro": "canvas_indisponivel", "credenciais_enviadas": True,
        "evidencia": TEC}


class RelatoContraditorioTest(tc.ClassificacaoTecnicaTest):
    def _repetir(self, etapas=(), **muda) -> bool:
        with patch.dict(ab.CENARIOS, {"x": (AMBOS, None, [], None)}):
            self.manha("x", tc.NOVA, ate=(7, 30))
        t = L(17, 7, 31)
        self.sondas(t, L(17, 7, 30))
        r = self.sondar(t + timedelta(seconds=5))
        self.assertEqual(r["acao"], "renovar")
        for etapa in etapas:
            renovacao.progresso(r["execucao_id"], {"etapa": etapa}, t + timedelta(seconds=20))
        corpo = {**copy.deepcopy(BASE), "modulos": ab._mods(r["modulos"]), **muda}
        renovacao.concluir(r["execucao_id"], corpo, t + timedelta(seconds=60))
        me = renovacao.ler_estado()[0]["episodio"]["modulos_estado"]
        return any(d["repetir"] for d in me.values())

    def test_relato_coerente_repete(self):
        """``finalizando`` antecede todo relato final do executor real: não é sinal de login aceito."""
        self.assertTrue(self._repetir(("login_local", "credenciais_enviadas", "finalizando")))

    def test_progresso_remoto_com_evidencia_local_nao(self):
        """Em qualquer ordem, e mesmo sobrescrito por outra etapa."""
        for etapas in (("credenciais_enviadas", "login_remoto"), ("login_remoto", "credenciais_enviadas"),
                       ("login_remoto", "credenciais_enviadas", "login_local"),
                       ("credenciais_enviadas", "login_remoto", "finalizando")):
            with self.subTest(etapas):
                self.assertFalse(self._repetir(etapas))
                execs = list(renovacao._ler_execucoes_registradas().values())
                self.assertIn("login_remoto", execs[-1]["etapas_vistas"])
                self.assertTrue(renovacao_abertura.autenticacao_em_aberto(execs))
                self.tearDown()
                self.setUp()

    def test_login_ok_nao(self):
        self.assertFalse(self._repetir(login="ok"))

    def test_sem_credencial_enviada_nao(self):
        self.assertFalse(self._repetir(credenciais_enviadas=False))

    def test_credencial_na_etapa_desconhecida_ou_nao(self):
        for valor in ("desconhecido", "nao"):
            with self.subTest(valor):
                self.assertFalse(self._repetir(evidencia={**TEC, "credencial_na_etapa": valor}))
                self.tearDown()
                self.setUp()

    def test_progresso_ja_autenticado_nao(self):
        self.assertFalse(self._repetir(("autenticado",)))

    def test_coleta_executada_nao(self):
        self.assertFalse(self._repetir(modulos={m: {
            "coleta": "ok", "http": 200, "publicacao": "nao_publicada", "vinculo": None, "sessao_validada": True}
            for m in (AC, FI)}))

    def test_desafio_expirado_com_credencial_enviada_nao(self):
        """O executor em produção relata assim uma recusa depois do reinício da transação."""
        self.assertFalse(self._repetir(erro="desafio_expirado",
                                       evidencia={"credencial_na_etapa": "nao", "etapa": "login_local"}))

    def test_desafio_expirado_sem_credencial_continua_repetindo(self):
        self.assertTrue(self._repetir(erro="desafio_expirado", credenciais_enviadas=False,
                                      evidencia={"credencial_na_etapa": "nao", "etapa": "login_local"}))


# Só os testes deste arquivo: os herdados já rodam no módulo de origem.
for _nome in dir(tc.ClassificacaoTecnicaTest):
    if _nome.startswith("test_") and _nome not in RelatoContraditorioTest.__dict__:
        setattr(RelatoContraditorioTest, _nome, None)


class AutenticacaoRemotaSemConfirmacaoTest(unittest.TestCase):
    def _pendente(self, erro, cred, etapa, ultimo=None, login="falhou", enviadas=True) -> bool:
        return renovacao_abertura.autenticacao_em_aberto([{
            "criada_em": "2026-11-17T10:31:00.000Z", "estado": "falhou", "erro": erro, "login": login,
            "credenciais_enviadas": enviadas, "evidencia": {"credencial_na_etapa": cred, "etapa": etapa},
            "ultimo_progresso": {"etapa": ultimo, "em": "x"} if ultimo else None}])

    def test_remota_enviada_sem_confirmacao_fica_pendente(self):
        for erro in ("prazo_excedido", "saida_inesperada", "canvas_indisponivel"):
            for cred in ("sim", "desconhecido"):
                self.assertTrue(self._pendente(erro, cred, "login_remoto"), (erro, cred))

    def test_executor_atual_sem_etapa_mas_com_progresso_remoto(self):
        self.assertTrue(self._pendente("saida_inesperada", "desconhecido", "desconhecida", "login_remoto"))

    def test_sem_credencial_no_remoto_nao_fica(self):
        self.assertFalse(self._pendente("prazo_excedido", "nao", "login_remoto", "login_remoto"))
        self.assertFalse(self._pendente("saida_inesperada", "desconhecido", "login_remoto", enviadas=False))

    def test_incidentes_de_22_23_e_25_continuam_reavaliados(self):
        self.assertFalse(self._pendente("saida_inesperada", "desconhecido", "desconhecida", "credenciais_enviadas"))
        self.assertFalse(self._pendente("canvas_indisponivel", "sim", "login_local", "credenciais_enviadas"))

    def test_desafio_expirado_contraditorio_fica_pendente(self):
        self.assertTrue(self._pendente("desafio_expirado", "nao", "login_local"))
        self.assertFalse(self._pendente("desafio_expirado", "nao", "login_local", enviadas=False))


if __name__ == "__main__":
    unittest.main()
