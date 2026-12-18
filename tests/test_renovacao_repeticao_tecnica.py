"""Falha técnica de coleta depois de login certo repete no mesmo dia, dentro do orçamento atual. Offline."""

from __future__ import annotations

import os
from datetime import timedelta

from src import renovacao
from tests.test_renovacao import T0
from tests.test_renovacao_repeticao import _C302, _OK, _Repeticao, _mods

MIN = timedelta(minutes=1)
AMBOS = ("academico", "financeiro")
FALHOU = {"coleta": "falhou"}


class _Tecnica(_Repeticao):
    LIGADA = "1"

    def setUp(self) -> None:
        super().setUp()
        self._tec = os.environ.get(renovacao.REPETICAO_TECNICA_ENV)
        os.environ[renovacao.REPETICAO_TECNICA_ENV] = self.LIGADA
        self.ligar()
        self.ativar()

    def tearDown(self) -> None:
        if self._tec is None:
            os.environ.pop(renovacao.REPETICAO_TECNICA_ENV, None)
        else:
            os.environ[renovacao.REPETICAO_TECNICA_ENV] = self._tec
        super().tearDown()

    def parar(self, agora, login="ok", erro="coleta_falhou", estado="falhou", pedir=AMBOS, **mods):
        ex = self.iniciar(agora, *pedir)
        sol = renovacao.ler_estado()[0]["execucao_atual"]["modulos_solicitados"]
        self.falhar(ex, agora + MIN, erro, login=login, estado=estado, mods=_mods(sol, **mods))
        return sol


class DesligadaTest(_Tecnica):
    LIGADA = "0"

    def test_desligada_bloqueia_como_hoje(self) -> None:
        self.parar(T0, academico=FALHOU)
        me = self.ep(T0 + MIN)["modulos_estado"]
        self.assertEqual([me[m]["bloqueio_motivo"] for m in AMBOS], ["falha_execucao", "nao_executado"])


class LigadaTest(_Tecnica):
    def test_repete_os_dois_depois_de_5_min(self) -> None:
        self.parar(T0, academico=FALHOU)
        self.assertFalse(self.ep(T0 + MIN)["bloqueado"])
        self.expira(*AMBOS, em=T0 + 5 * MIN)
        self.assertEqual(self.sondar(T0 + 5 * MIN)["acao"], "nenhuma")
        self.assertEqual(self.parar(T0 + 7 * MIN, academico=_OK, financeiro=_OK, erro=None, estado="concluida"),
                         list(AMBOS))
        self.assertIsNone(self.ep(T0 + 9 * MIN))

    def test_mesmo_modulo_duas_vezes_encerra(self) -> None:
        self.parar(T0, academico=FALHOU)
        self.parar(T0 + 7 * MIN, academico=FALHOU)
        ep = self.ep(T0 + 9 * MIN)
        self.assertEqual((ep["bloqueado"], ep["bloqueio_motivo"], ep["orcamento"]["execucoes"]),
                         (True, "falha_execucao", 2))
        self.expira(*AMBOS, em=T0 + 40 * MIN)
        self.assertEqual(self.sondar(T0 + 40 * MIN + timedelta(seconds=5))["acao"], "nenhuma")

    def test_com_progresso_usa_a_terceira_so_no_que_falta(self) -> None:
        self.parar(T0, academico=FALHOU)
        self.parar(T0 + 7 * MIN, academico=_OK, financeiro=FALHOU)
        self.assertEqual(self.parar(T0 + 24 * MIN, pedir=("financeiro",), financeiro=FALHOU), ["financeiro"])
        ep = self.ep(T0 + 26 * MIN)
        self.assertEqual(ep["orcamento"]["execucoes"], 3)
        self.assertTrue(ep["bloqueado"])
        self.assertTrue(ep["modulos_estado"]["academico"]["resolvido"])

    def test_publicado_nao_entra_de_novo(self) -> None:
        self.parar(T0, academico=_OK, financeiro=FALHOU)
        self.ka({"academico": "disponivel", "financeiro": "sessao_expirada"}, T0 + 7 * MIN)
        self.assertEqual(self.sondar(T0 + 7 * MIN + timedelta(seconds=5))["modulos"], ["financeiro"])

    def test_o_que_nao_e_falha_tecnica_de_coleta_continua_bloqueando(self) -> None:
        casos = {
            "login_falhou": dict(login="falhou", erro="login_falhou"),
            "prazo": dict(erro="prazo_excedido", academico=FALHOU),
            "saida": dict(erro="saida_inesperada", academico=FALHOU),
            "credencial": dict(login="falhou", erro="credencial_rejeitada"),
            "incerta": dict(erro="coleta_falhou", academico={"coleta": "ok", "http": 200, "publicacao": "incerto"}),
            "http": dict(academico={"coleta": "falhou", "http": 500}),
        }
        for nome, kw in casos.items():
            with self.subTest(caso=nome):
                self._novo_dir()
                self.ativar()
                self.parar(T0, **kw)
                self.assertTrue(self.ep(T0 + MIN)["modulos_estado"]["academico"]["bloqueado"])

    def test_500_nao_dispara_financeiro_nao_executado(self):
        self.parar(T0, academico={"coleta": "falhou", "http": 500})
        self.expira(*AMBOS, em=T0 + 7 * MIN)
        self.assertEqual(self.sondar(T0 + 8 * MIN)["acao"], "nenhuma")

    def test_302_conjunto_nao_gasta_repeticao_tecnica(self):
        self.parar(T0, academico=_C302)
        orc = self.ep(T0 + MIN)["orcamento"]
        self.assertEqual(orc["coleta_302"], 1)
        self.assertNotIn("falhas_tecnicas", orc)

    def test_302_segue_a_regra_propria(self) -> None:
        self.parar(T0, pedir=("financeiro",), financeiro=_C302)
        orc = self.ep(T0 + MIN)["orcamento"]
        self.assertEqual(orc["coleta_302"], 1)
        self.assertNotIn("falhas_tecnicas", orc)

    def test_nunca_passa_de_tres_execucoes_por_episodio(self) -> None:
        t, n = T0, 0
        for mods in (dict(academico=FALHOU), dict(academico=_C302), dict(academico=_OK, financeiro=FALHOU)):
            self.parar(t, **mods)
            n, t = n + 1, t + 24 * MIN
        self.expira(*AMBOS, em=t)
        self.assertEqual(self.sondar(t + timedelta(seconds=5))["acao"], "nenhuma")
        self.assertEqual((n, self.ep(t)["orcamento"]["execucoes"]), (3, 3))
