"""Espera pelo formulário depois do clique no menu e captura sanitizada da recusa (30/11/2026).

Na execução rn-b9190142 a recusa aconteceu com só a aba "Início" aberta, 8 s depois do clique em
"Consulta De Candidatos Por Cpf". Inscrições passa a esperar até 20 s (lendo a tela), sem novo
clique, e a recusa grava a captura sanitizada no estado persistente. Sem navegador nem cookie;
todos os textos são fictícios.
"""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import cv2
import numpy as np

from canvas_remote import collect_flow as cf
from canvas_remote import menu_arvore as _menu_arvore
from canvas_remote.canvas_actions import View
from remoteapp_ocr import OcrLine

_ARVORE_VAZIA = _menu_arvore.Arvore(())  # decisão injetada: a árvore não é lida
_LARGURA, _ALTURA = 1919, 838
_FIXTURES = Path(__file__).resolve().parent / "canvas_remote" / "fixtures" / "menu_linux"


class _Relogio:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t

    def pausa(self, segundos: float, _deadline=None) -> None:
        self.t += max(segundos, 0.0) or 0.01


def _vista_branca() -> View:
    bgr = np.full((_ALTURA, _LARGURA, 3), 255, np.uint8)
    return View(None, float(_LARGURA), float(_ALTURA), _LARGURA, _ALTURA, bgr, 0, 0, capture_id=73)


class EsperaFormularioTest(unittest.TestCase):
    def _rodar(self, modulo: str, aparece_em: float | None):
        relogio = _Relogio()
        inicio = relogio.t
        leituras = []

        def ler(_page):
            leituras.append(relogio.t)
            return _vista_branca()

        def reconhecido(_view, _modulo):
            return aparece_em is not None and relogio.t - inicio >= aparece_em

        with patch.object(cf.time, "perf_counter", relogio), patch.object(cf, "_pause", relogio.pausa), \
                patch.object(cf, "refresh", side_effect=ler), patch.object(cf, "_form_matches", side_effect=reconhecido), \
                patch.object(cf, "click_shot") as clique:
            vista = cf._aguardar_formulario(None, modulo, None)
            casou = reconhecido(vista, modulo)
        return casou, relogio.t - inicio, leituras, clique

    def test_inscricoes_lenta_e_reconhecida_sem_novo_clique(self) -> None:
        casou, decorrido, leituras, clique = self._rodar("inscricoes", aparece_em=15.0)
        self.assertTrue(casou)
        self.assertLess(decorrido, 16.0)  # sai logo depois de reconhecer
        self.assertGreater(len(leituras), 10)  # leu a tela durante a espera
        clique.assert_not_called()

    def test_inscricoes_ausente_desiste_em_20_s(self) -> None:
        casou, decorrido, _leituras, clique = self._rodar("inscricoes", aparece_em=None)
        self.assertFalse(casou)
        self.assertGreaterEqual(decorrido, 20.0)
        self.assertLess(decorrido, 21.5)
        clique.assert_not_called()

    def test_academico_e_financeiro_tambem_esperam_20_s(self) -> None:
        # 02/12/2026 (rn-643e1b9e): o Acadêmico abriu depois dos 8 s antigos.
        for modulo in ("academico", "financeiro"):
            with self.subTest(modulo=modulo):
                casou, decorrido, _leituras, clique = self._rodar(modulo, aparece_em=15.0)
                self.assertTrue(casou)
                self.assertLess(decorrido, 16.0)
                clique.assert_not_called()

    def test_formulario_imediato_sai_na_primeira_leitura(self) -> None:
        casou, decorrido, leituras, _clique = self._rodar("inscricoes", aparece_em=0.0)
        self.assertTrue(casou)
        self.assertEqual((decorrido, len(leituras)), (0.0, 1))


class RecusaComCapturaTest(unittest.TestCase):
    def _vista_fixture(self) -> View:
        recorte = cv2.imread(str(_FIXTURES / "menu_vestibular_expandido_selecionado.png"))
        bgr = np.full((_ALTURA, _LARGURA, 3), 255, np.uint8)
        bgr[167:167 + recorte.shape[0], 0:recorte.shape[1]] = recorte
        return View(None, float(_LARGURA), float(_ALTURA), _LARGURA, _ALTURA, bgr, 0, 0, capture_id=73)

    def test_menu_clicado_uma_vez_formulario_ausente_recusa_e_preserva(self) -> None:
        vista = self._vista_fixture()
        relogio = _Relogio()
        cliques = []
        with tempfile.TemporaryDirectory() as estado, patch.dict(os.environ, {"SIAA_STATE_DIR": estado}), \
                patch.object(cf.time, "perf_counter", relogio), patch.object(cf, "_pause", relogio.pausa), \
                patch.object(cf, "refresh", return_value=vista), patch.object(cf, "_raise_if_expired"), \
                patch.object(cf, "_form_matches", return_value=False), \
                patch.object(cf, "_decisao_do_menu", return_value=(_ARVORE_VAZIA, _menu_arvore.Decisao("clicar_filho", "item de consulta visivel", (160.0, 389.0)))), \
                patch.object(cf, "click_shot", side_effect=lambda _v, x, y, **k: cliques.append((x, y))):
            with self.assertRaisesRegex(RuntimeError, "formulario ausente"):
                cf.open_consulta(None, cf._inscricoes.SPEC, cf.RunLog())
            paradas = sorted((Path(estado) / "diagnostics" / "paradas").glob("*-recusa-inscricoes.txt"))
            self.assertEqual(len(paradas), 1)
            texto = paradas[0].read_text(encoding="utf-8")
            self.assertIn("fatos captura 73", texto)
            self.assertIn("formulario=nao", texto)
        # Um único clique, no item de Inscrições (alvo visível); a espera de 20 s acontece antes
        # da recusa e nada é clicado de novo.
        self.assertEqual(cliques, [(160.0, 389.0)])
        self.assertGreaterEqual(relogio.t - 1000.0, 20.0)


class GravacaoSeguraTest(unittest.TestCase):
    _CAIXA = (268, 134, 1496, 301)  # mesma faixa de _refuse_screen em 1919x838

    def _linhas(self):
        def linha(texto, x0, y0, x1, y1):
            return OcrLine(texto, (x0 + x1) / 2, (y0 + y1) / 2, _LARGURA, _ALTURA, x0, y0, x1, y1)

        return [
            linha("usuario.ficticio (sair)", 1100, 150, 1200, 166),
            linha("000.000.000-00", 300, 250, 420, 266),
            linha("Inicio", 600, 200, 650, 216),
        ]

    def _vista(self) -> View:
        bgr = np.full((_ALTURA, _LARGURA, 3), 200, np.uint8)
        return View(None, float(_LARGURA), float(_ALTURA), _LARGURA, _ALTURA, bgr, 0, 0, capture_id=73)

    def test_cobre_usuario_e_documento_e_mantem_o_resto(self) -> None:
        with tempfile.TemporaryDirectory() as estado, patch.dict(os.environ, {"SIAA_STATE_DIR": estado}), \
                patch.object(cf, "read_region", return_value=self._linhas()), \
                patch("canvas_remote.login_actions._ocultar_captura", side_effect=lambda png: png):
            nome = cf._preservar_recusa(self._vista(), self._CAIXA, "fatos captura 73", "inscricoes")
            self.assertIsNotNone(nome)
            png = Path(estado) / "diagnostics" / "paradas" / f"{nome}.png"
            imagem = cv2.imread(str(png))
        x0, y0 = self._CAIXA[0], self._CAIXA[1]
        self.assertEqual(int(imagem[158 - y0, 1150 - x0].max()), 0)   # barra do usuário coberta
        self.assertEqual(int(imagem[258 - y0, 360 - x0].max()), 0)    # número coberto
        self.assertEqual(int(imagem[208 - y0, 625 - x0].max()), 200)  # "Início" preservado

    def test_sem_sanitizacao_garantida_grava_so_o_texto(self) -> None:
        from canvas_remote.login_actions import CapturaInsegura

        with tempfile.TemporaryDirectory() as estado, patch.dict(os.environ, {"SIAA_STATE_DIR": estado}), \
                patch.object(cf, "read_region", return_value=self._linhas()), \
                patch("canvas_remote.login_actions._ocultar_captura", side_effect=CapturaInsegura("x")):
            nome = cf._preservar_recusa(self._vista(), self._CAIXA, "fatos captura 73", "inscricoes")
            pasta = Path(estado) / "diagnostics" / "paradas"
            self.assertTrue((pasta / f"{nome}.txt").exists())
            self.assertFalse((pasta / f"{nome}.png").exists())

    def test_falha_de_gravacao_nao_troca_a_recusa(self) -> None:
        with tempfile.TemporaryDirectory() as estado:
            arquivo = Path(estado) / "ocupado"
            arquivo.write_text("x")
            with patch.dict(os.environ, {"SIAA_STATE_DIR": str(arquivo)}), \
                    patch.object(cf, "read_region", return_value=[]):
                with self.assertRaisesRegex(RuntimeError, "formulario ausente"):
                    cf._refuse_screen(self._vista(), cf.ScreenFacts(False, None, "inscricoes", None), "inscricoes")


if __name__ == "__main__":
    unittest.main()
