"""Abertura da Rede com o módulo explícito (30/11/2026, rn-133e0333).

O módulo era deduzido do filtro: ``wsvcon01.jsf`` virava "financeiro" e a tela de Inscrições
deixada pela execução anterior foi recusada como "tela academica" antes de qualquer clique.
Sem navegador nem cookie.
"""

from __future__ import annotations

import itertools
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from canvas_remote import collect_flow as cf
from canvas_remote import renovador as rv
from canvas_remote.screen_nav import ScreenFacts

_FILTROS = {"academico": "consultaAcademico.jsf", "financeiro": "consultaTesouraria.jsf", "inscricoes": "wsvcon01.jsf"}
_TELAS = (None, "academico", "financeiro", "inscricoes")


def _fatos(aba, destaque) -> ScreenFacts:
    return ScreenFacts(False, aba, destaque)


class TelaParaRedeTest(unittest.TestCase):
    def test_inscricoes_parte_de_qualquer_modulo_reconhecido(self) -> None:
        for aba, destaque in itertools.product(_TELAS, _TELAS):
            with self.subTest(aba=aba, destaque=destaque):
                self.assertIsNone(cf.tela_para_rede(_fatos(aba, destaque), "inscricoes", "wsvcon01.jsf"))

    def test_academico_e_financeiro_mantem_a_recusa_de_antes(self) -> None:
        for modulo, recusa in (("academico", "tela caf"), ("financeiro", "tela academica")):
            for aba, destaque in itertools.product(_TELAS, _TELAS):
                antes = aba not in (None, modulo) or destaque not in (None, modulo)
                with self.subTest(modulo=modulo, aba=aba, destaque=destaque):
                    self.assertEqual(
                        cf.tela_para_rede(_fatos(aba, destaque), modulo, _FILTROS[modulo]),
                        recusa if antes else None,
                    )

    def test_tela_nao_reconhecida_continua_recusada(self) -> None:
        for modulo, filtro in _FILTROS.items():
            with self.subTest(modulo=modulo):
                self.assertIsNotNone(cf.tela_para_rede(_fatos("outro_sistema", None), modulo, filtro))
                self.assertIsNotNone(cf.tela_para_rede(_fatos(None, "outro_sistema"), modulo, filtro))

    def test_filtro_desconhecido_ou_de_outro_modulo(self) -> None:
        casos = [
            ("inscricoes", "consultaTesouraria.jsf"),
            ("financeiro", "wsvcon01.jsf"),
            ("academico", "consultaTesouraria.jsf"),
            ("inscricoes", "svrel28.jsf"),
            ("inscricoes", ""),
            ("vestibular", "wsvcon01.jsf"),
        ]
        for modulo, filtro in casos:
            with self.subTest(modulo=modulo, filtro=filtro):
                self.assertEqual(cf.tela_para_rede(_fatos(None, None), modulo, filtro), "filtro desconhecido")

    def test_filtro_do_modulo_ignora_caixa_e_espacos(self) -> None:
        self.assertTrue(cf.filtro_do_modulo("inscricoes", " WSVCON01.jsf "))


class OpenRedeTest(unittest.TestCase):
    def _abrir(self, modulo: str, filtro: str, fatos: ScreenFacts) -> tuple[str | None, list]:
        cliques = []
        with patch.object(cf, "dismiss_edge_banners"), patch.object(cf, "refresh", return_value=SimpleNamespace(shot_w=1919, shot_h=838)), \
                patch.object(cf, "_facts", return_value=fatos), \
                patch.object(cf, "read_region", side_effect=AssertionError("passou da recusa")), \
                patch.object(cf, "click_shot", side_effect=lambda *a, **k: cliques.append(a)):
            try:
                cf.open_rede(None, filtro, cf.RunLog(), None, modulo=modulo)
            except AssertionError:
                return None, cliques  # aceitou a tela e seguiu para a leitura da Rede
            except RuntimeError as exc:
                return str(exc), cliques
        return None, cliques

    def test_aba_de_inscricoes_aberta_segue_para_a_rede(self) -> None:
        motivo, cliques = self._abrir("inscricoes", "wsvcon01.jsf", _fatos("inscricoes", "inscricoes"))
        self.assertIsNone(motivo)
        self.assertEqual(cliques, [])

    def test_tres_estados_iniciais_para_inscricoes(self) -> None:
        for tela in ("academico", "financeiro", "inscricoes"):
            with self.subTest(tela=tela):
                self.assertIsNone(self._abrir("inscricoes", "wsvcon01.jsf", _fatos(tela, tela))[0])

    def test_financeiro_continua_recusando_a_tela_de_inscricoes(self) -> None:
        motivo, cliques = self._abrir("financeiro", "consultaTesouraria.jsf", _fatos("inscricoes", "inscricoes"))
        self.assertEqual(motivo, "tela academica")
        self.assertEqual(cliques, [])

    def test_filtro_desconhecido_para_antes_de_ler_a_tela(self) -> None:
        with patch.object(cf, "refresh", side_effect=AssertionError("leu a tela")):
            with self.assertRaisesRegex(RuntimeError, "filtro desconhecido"):
                cf.open_rede(None, "consultaTesouraria.jsf", cf.RunLog(), None, modulo="inscricoes")

    def test_modulo_e_obrigatorio(self) -> None:
        with self.assertRaises(TypeError):
            cf.open_rede(None, "wsvcon01.jsf", cf.RunLog(), None)  # type: ignore[call-arg]


_SAIDA_133E = """t=0.1s chrome ja_ativo
t=0.1s login remoto
inicio_execucao 2026-11-30T16:20:54
instrumentacao credencial ativa
2026-11-30T16:20:59 t=5.0s observado remoto estado=siaa_autenticado ambiguo=nao canvas=sim
2026-11-30T16:20:59 t=5.0s concluido siaa autenticado acoes 0
termino_execucao 2026-11-30T16:20:59
t=5.2s login concluido
t=5.2s coleta e consultas
modulos solicitados inscricoes
etapa inicio 10.0s ok
etapa inscricoes_rede 8.4s RuntimeError
etapa_interrompida inscricoes_rede RuntimeError tela academica
validacao
  inscricoes | cookie=nao | http=- | falha_coleta | autenticado=nao
t=24.7s parado coleta nao concluida
""".splitlines()


class EtapaDaFalhaTest(unittest.TestCase):
    def test_coleta_depois_do_login_nao_e_login_remoto(self) -> None:
        res = rv.resultado_da_prova(_SAIDA_133E, 1, modulos=["inscricoes"])
        self.assertEqual((res.estado, res.erro, res.login), ("falhou", "coleta_falhou", "ok"))
        self.assertEqual(res.etapa_afetada, "coleta:inscricoes_rede")
        self.assertEqual(res.evidencia["etapa"], "desconhecida")
        self.assertIn(res.evidencia["etapa"], rv.ETAPAS_EVIDENCIA)  # o contrato atual aceita

    def test_falha_no_login_continua_como_antes(self) -> None:
        saida = [l for l in _SAIDA_133E if "login concluido" not in l and "etapa" not in l]
        res = rv.resultado_da_prova(saida, 1, modulos=["inscricoes"])
        self.assertNotEqual(res.erro, "coleta_falhou")
        self.assertEqual(res.evidencia["etapa"], "login_remoto")
        self.assertEqual(res.etapa_afetada, "login_remoto")

    def test_sem_linha_de_etapa(self) -> None:
        saida = [l for l in _SAIDA_133E if not l.startswith("etapa_interrompida")]
        res = rv.resultado_da_prova(saida, 1, modulos=["inscricoes"])
        self.assertEqual(res.etapa_afetada, "coleta:desconhecida")


if __name__ == "__main__":
    unittest.main()
