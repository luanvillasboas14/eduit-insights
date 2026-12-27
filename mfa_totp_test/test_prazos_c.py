"""Configuração C no executor (desligada por padrão). Sem rede, navegador ou subprocesso real.

C só vale com ``SIAA_RENOVACAO_PRAZOS_C=1`` E ``prazo_s=660`` concedido pela API na atribuição.
Qualquer outra combinação mantém exatamente os prazos atuais (A: prova 480, renovador 510, login 180).
"""

from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from canvas_remote import prova_sessao as ps
from canvas_remote import renovador as rv
from test_renovador import _EXEC, _P10_OK, ApiFalsa, Base, ProcessoFalso

_LIGADA = {rv.PRAZOS_C_ENV: "1"}


class _Relogio:
    """Avança ``passo`` segundos a cada leitura: o laço do renovador chega ao prazo em poucas voltas."""

    def __init__(self, passo: float = 25.0) -> None:
        self.t, self.passo = 0.0, passo

    def __call__(self) -> float:
        self.t += self.passo
        return self.t


class _Processo(ProcessoFalso):
    def __init__(self, relogio, *a, **k) -> None:
        super().__init__(*a, **k)
        self.relogio, self.sinal_em = relogio, None

    def send_signal(self, sinal):
        self.sinal_em = self.relogio.t
        super().send_signal(sinal)

    def terminate(self):
        if self.sinal_em is None:
            self.sinal_em = self.relogio.t
        super().terminate()


class PerfilTest(unittest.TestCase):
    def test_desligada_ignora_o_prazo_da_api(self) -> None:
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop(rv.PRAZOS_C_ENV, None)
            for prazo in (480, 660, 780, None, "660"):
                self.assertIs(rv.perfil_da_resposta({"acao": "renovar", "prazo_s": prazo}), rv.PERFIL_A)

    def test_ligada_so_com_660_inteiro_da_api(self) -> None:
        with patch.dict(os.environ, _LIGADA):
            self.assertIs(rv.perfil_da_resposta({"prazo_s": 660}), rv.PERFIL_C)
            for prazo in (480, 600, 720, "660", 660.0, True, None):
                with self.subTest(prazo=prazo):
                    self.assertIs(rv.perfil_da_resposta({"prazo_s": prazo}), rv.PERFIL_A)
            self.assertIs(rv.perfil_da_resposta({}), rv.PERFIL_A)  # API anterior

    def test_valores_da_opcao_diferentes_de_1_nao_ligam(self) -> None:
        for valor in ("", "0", "sim", "true", " 2 "):
            with patch.dict(os.environ, {rv.PRAZOS_C_ENV: valor}):
                self.assertIs(rv.perfil_da_resposta({"prazo_s": 660}), rv.PERFIL_A)

    def test_orcamento_de_login_da_prova(self) -> None:
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop(ps.LOGIN_ENV, None)
            self.assertEqual(ps.orcamento_login(), 180.0)
        for valor, esperado in (("300", 300.0), (" 300 ", 300.0), ("420", 180.0), ("", 180.0), ("abc", 180.0)):
            with patch.dict(os.environ, {ps.LOGIN_ENV: valor}):
                self.assertEqual(ps.orcamento_login(), esperado, valor)

    def test_ambiente_do_filho_nao_herda_orcamento_do_servico(self) -> None:
        base = {"PATH": "/usr/bin", "SIAA_PROVA_LOGIN_S": "300"}
        self.assertNotIn("SIAA_PROVA_LOGIN_S", rv.ambiente_filho(base))
        self.assertNotIn("SIAA_PROVA_LOGIN_S", rv.ambiente_filho(base, rv.PERFIL_A))
        self.assertEqual(rv.ambiente_filho(base, rv.PERFIL_C)["SIAA_PROVA_LOGIN_S"], "300")

    def test_comando_padrao_identico(self) -> None:
        self.assertEqual(rv.comando_prova()[-1], "480")
        self.assertEqual(rv.comando_prova(("academico",))[-2:], ["--modulos", "academico"])
        self.assertEqual(rv.comando_prova(None, 660)[-1], "660")


class ExecucaoTest(Base):
    def _executar(self, env: dict, prazo_api, *, travar: bool, execucao: str = _EXEC) -> tuple:
        relogio = _Relogio()
        proc = _Processo(relogio, _P10_OK[:12], 0, travar=travar)
        resposta = {"acao": "renovar", "execucao_id": execucao}
        if prazo_api is not None:
            resposta["prazo_s"] = prazo_api
        api = ApiFalsa(sondar=resposta)
        ren = self.renovador(api, proc, agora=relogio, espera_sigint_s=0.05, espera_sigterm_s=0.05,
                             espera_sigkill_s=0.05)
        with patch.dict(os.environ, env):
            if not env:
                os.environ.pop(rv.PRAZOS_C_ENV, None)
            ren.ciclo()
        argv, filho = self.iniciados[-1]
        return argv, filho, proc, api

    def test_desligada_com_api_c_roda_a(self) -> None:
        argv, filho, proc, _api = self._executar({}, 660, travar=True)
        self.assertEqual(argv[3], "480")
        self.assertNotIn("SIAA_PROVA_LOGIN_S", filho)
        self.assertTrue(510 <= proc.sinal_em < 510 + 3 * 25)

    def test_ligada_com_api_antiga_roda_a(self) -> None:
        for n, prazo in enumerate((480, None)):
            with self.subTest(prazo=prazo):
                argv, filho, proc, _api = self._executar(_LIGADA, prazo, travar=True, execucao=f"rn-0a1b2c3d4e{n:02d}")
                self.assertEqual(argv[3], "480")
                self.assertNotIn("SIAA_PROVA_LOGIN_S", filho)
                self.assertTrue(510 <= proc.sinal_em < 510 + 3 * 25)

    def test_ligada_com_api_c_roda_c_e_corta_em_720(self) -> None:
        argv, filho, proc, api = self._executar(_LIGADA, 660, travar=True)
        self.assertEqual(argv[3], "660")
        self.assertEqual(filho["SIAA_PROVA_LOGIN_S"], "300")
        self.assertTrue(720 <= proc.sinal_em < 720 + 3 * 25, proc.sinal_em)
        corpo = api.conclusao()
        self.assertEqual((corpo["estado"], corpo["erro"]), ("incerta", "prazo_excedido"))
        self.assertEqual(sum(1 for c in api.chamadas if c[0] == "concluir"), 1)
        self.assertEqual(len(self.iniciados), 1)

    def test_c_sem_travar_conclui_normalmente(self) -> None:
        argv, _f, proc, api = self._executar(_LIGADA, 660, travar=False)
        self.assertEqual(argv[3], "660")
        self.assertIsNone(proc.sinal_em)
        self.assertIn(api.conclusao()["estado"], ("concluida", "incerta", "falhou"))


if __name__ == "__main__":
    unittest.main()
