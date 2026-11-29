"""Funções habilitadas no status, fora do episódio (valores efetivos das flags)."""

from __future__ import annotations

import os
from datetime import timedelta

from src import session_store, espacamento_pings, renovacao
from tests.test_renovacao import T0, _Base
from tests.test_renovacao_repeticao import EV_NAO, MIN, _Repeticao


class _Funcoes(_Repeticao):
    def setUp(self) -> None:
        super().setUp()
        self._esp = os.environ.get(espacamento_pings.ENV)
        # Renovação de Inscrições desligada, independente do ambiente.
        self._insc = os.environ.pop(session_store.INSCRICOES_RENOVACAO_ENV, None)

    def tearDown(self) -> None:
        if self._insc is not None:
            os.environ[session_store.INSCRICOES_RENOVACAO_ENV] = self._insc
        if self._esp is None:
            os.environ.pop(espacamento_pings.ENV, None)
        else:
            os.environ[espacamento_pings.ENV] = self._esp
        super().tearDown()

    def flags(self, repeticao: str | None, espacamento: str | None) -> None:
        for nome, valor in ((renovacao.REPETICAO_ENV, repeticao), (espacamento_pings.ENV, espacamento)):
            if valor is None:
                os.environ.pop(nome, None)
            else:
                os.environ[nome] = valor


class FuncoesTest(_Funcoes):
    def test_saudavel_sem_episodio_mostra_funcoes(self) -> None:
        for rep, esp, esperado in (("1", "1", (True, True)), ("0", "0", (False, False)),
                                   (None, None, (False, False)), ("1", "0", (True, False))):
            with self.subTest(rep=rep, esp=esp):
                self.flags(rep, esp)
                st = self.status(T0)
                self.assertIsNone(st["episodio"])
                self.assertEqual((st["funcoes"]["repeticao_automatica"], st["funcoes"]["espacamento_pings"]), esperado)

    def test_habilitada_nao_e_atividade(self) -> None:
        self.flags("1", "1")
        self.ativar()
        st = self.status(T0)
        self.assertTrue(st["funcoes"]["repeticao_automatica"])
        self.assertIsNone(st["episodio"])
        self.assertEqual(st["alvos"]["automatica"], [])

    def test_episodio_aberto_mantem_funcoes_e_visao(self) -> None:
        self.flags("1", "1")
        self.ativar()
        ex = self.iniciar(T0)
        self.falhar(ex, T0 + MIN, "tela_desconhecida", evidencia=EV_NAO)
        st = self.status(T0 + 2 * MIN)
        self.assertEqual(st["funcoes"], {"repeticao_automatica": True, "espacamento_pings": True, "renovacao_inscricoes": False})
        self.assertEqual(st["episodio"]["modulos_visao"]["financeiro"]["estado"], "aguardando_tentativa")

    def test_rota_http_inclui_funcoes(self) -> None:
        self.flags("1", "0")
        r = self.client.get("/renovacao/status", headers=self.h())
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json()["funcoes"], {"repeticao_automatica": True, "espacamento_pings": False, "renovacao_inscricoes": False})
