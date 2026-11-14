"""Texto selecionado na lista da Rede: o nome e o 200 só valem na mesma linha.

Usa os recortes reais de `fixtures/rede_linux` e o Tesseract real. O caminho de
desseleção só olha a cor da seleção (sem OCR novo) e clica uma vez numa área
vazia da lista.
"""

from __future__ import annotations

import re
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import cv2
import numpy as np

from canvas_remote import collect_flow as cf
from canvas_remote.canvas_actions import RunLog, View, read_ocr
from canvas_remote.network_panel import layout_of, request_word

_FIXTURES = Path(__file__).resolve().parent / "canvas_remote" / "fixtures" / "rede_linux"
_LARGURA, _ALTURA = 1919, 838
_ORIGEM = (1344, 300)  # onde o recorte vai na captura
_PAINEL = (1344, 300, 1919, 775)
_ACADEMICO = cf._MODULES[0]


def _bgr(nome: str) -> np.ndarray:
    recorte = cv2.imread(str(_FIXTURES / nome))
    if recorte is None:
        raise FileNotFoundError(_FIXTURES / nome)
    bgr = np.full((_ALTURA, _LARGURA, 3), 255, np.uint8)  # lista vazia é branca
    x, y = _ORIGEM
    bgr[y:y + recorte.shape[0], x:x + recorte.shape[1]] = recorte
    return bgr


def _vista(bgr: np.ndarray, captura: int = 3) -> View:
    return View(None, float(_LARGURA), float(_ALTURA), _LARGURA, _ALTURA, bgr, 0, 0, capture_id=captura)


def _leitura(vista: View):
    linhas, palavras = read_ocr(vista, _PAINEL, psm=6)
    return palavras, layout_of(_PAINEL, [*linhas, *palavras])


def _apagar(bgr: np.ndarray, x0: int, y0: int, x1: int, y1: int) -> None:
    bgr[y0:y1, x0:x1] = 255


class AssociacaoNomeEStatusTest(unittest.TestCase):
    def test_selecionado_nao_le_nome_nem_200(self) -> None:
        vista = _vista(_bgr("rede_lista_selecionada.png"))
        palavras, layout = _leitura(vista)
        self.assertIsNotNone(layout)  # o cabeçalho continua legível
        self.assertIsNone(request_word(palavras, layout, _ACADEMICO["nome"]))
        self.assertGreaterEqual(cf._regioes_selecionadas(vista.bgr, cf._caixa_dados(layout)), 3)

    def test_normal_acha_a_primeira_linha_com_nome_e_200(self) -> None:
        vista = _vista(_bgr("rede_lista_normal.png"))
        palavras, layout = _leitura(vista)
        achada = request_word(palavras, layout, _ACADEMICO["nome"])
        self.assertIsNotNone(achada)
        self.assertTrue(330 <= achada.center_y <= 346, achada.center_y)  # a primeira das duas linhas
        self.assertEqual(cf._regioes_selecionadas(vista.bgr, cf._caixa_dados(layout)), 0)

    def test_sem_200_na_coluna_status_nao_conta(self) -> None:
        bgr = _bgr("rede_lista_normal.png")
        _apagar(bgr, 1522, 326, 1590, 368)
        palavras, layout = _leitura(_vista(bgr))
        self.assertIsNone(request_word(palavras, layout, _ACADEMICO["nome"]))

    def test_200_de_outra_linha_nao_associa(self) -> None:
        """Linha 1 com nome e sem 200; linha 2 com 200 e sem nome."""
        bgr = _bgr("rede_lista_normal.png")
        _apagar(bgr, 1522, 326, 1590, 348)
        _apagar(bgr, 1346, 348, 1522, 368)
        palavras, layout = _leitura(_vista(bgr))
        self.assertIsNone(request_word(palavras, layout, _ACADEMICO["nome"]))

    def test_200_com_outro_nome_nao_conta(self) -> None:
        palavras, layout = _leitura(_vista(_bgr("rede_lista_normal.png")))
        self.assertIsNone(request_word(palavras, layout, re.compile(r"consultatesouraria")))


class AreaVaziaTest(unittest.TestCase):
    def test_ponto_fica_numa_area_branca_abaixo_das_linhas(self) -> None:
        vista = _vista(_bgr("rede_lista_selecionada.png"))
        _palavras, layout = _leitura(vista)
        ponto = cf._ponto_vazio(vista, layout)
        self.assertIsNotNone(ponto)
        x, y = ponto
        self.assertTrue(_PAINEL[0] < x < _PAINEL[2] and 411 < y < _PAINEL[3], ponto)
        bloco = vista.bgr[int(y) - 12:int(y) + 12, int(x) - 30:int(x) + 30]
        self.assertGreaterEqual(int(bloco.min()), 235)

    def test_sem_area_vazia_nao_ha_ponto(self) -> None:
        bgr = _bgr("rede_lista_selecionada.png")
        bgr[330:775, 1344:1919] = 120  # lista cheia
        vista = _vista(bgr)
        _palavras, layout = _leitura(_vista(_bgr("rede_lista_selecionada.png")))
        self.assertIsNone(cf._ponto_vazio(vista, layout))


class DesselecaoTest(unittest.TestCase):
    def _contexto(self, vistas: list[View]):
        cliques: list[tuple[float, float]] = []
        proxima = iter(vistas)
        patches = [
            patch.object(cf, "_rede", return_value=SimpleNamespace(box_bottom=96, center_x=1700)),
            patch.object(cf, "_panel_box", return_value=_PAINEL),
            patch.object(cf, "refresh", side_effect=lambda _page: next(proxima)),
            patch.object(cf, "click_shot", side_effect=lambda _v, x, y: cliques.append((x, y))),
            patch.object(cf, "_pause"),
        ]
        return cliques, patches

    def test_um_clique_na_area_vazia_remove_a_selecao(self) -> None:
        selecionada = _vista(_bgr("rede_lista_selecionada.png"))
        normal = _vista(_bgr("rede_lista_normal.png"), captura=4)
        cliques, patches = self._contexto([normal])
        log = RunLog()
        for item in patches:
            item.start()
        try:
            nova = cf._remover_selecao(None, selecionada, _ACADEMICO, log, None)
        finally:
            patch.stopall()
        self.assertIs(nova, normal)
        self.assertEqual(len(cliques), 1)
        self.assertTrue(411 < cliques[0][1] < _PAINEL[3])
        self.assertTrue(any("selecao do texto da lista removida" in nota and "->0" in nota for nota in log.recoveries))

    def test_sem_selecao_nao_clica(self) -> None:
        normal = _vista(_bgr("rede_lista_normal.png"))
        cliques, patches = self._contexto([])
        for item in patches:
            item.start()
        try:
            self.assertIsNone(cf._remover_selecao(None, normal, _ACADEMICO, RunLog(), None))
        finally:
            patch.stopall()
        self.assertEqual(cliques, [])

    def test_selecao_sem_area_vazia_nao_clica(self) -> None:
        bgr = _bgr("rede_lista_selecionada.png")
        bgr[411:775, 1344:1919] = 120
        cliques, patches = self._contexto([])
        log = RunLog()
        for item in patches:
            item.start()
        try:
            self.assertIsNone(cf._remover_selecao(None, _vista(bgr), _ACADEMICO, log, None))
        finally:
            patch.stopall()
        self.assertEqual(cliques, [])
        self.assertTrue(any("sem area vazia" in nota for nota in log.diagnostics))


class PollingEDiagnosticoTest(unittest.TestCase):
    def test_polling_tenta_a_desselecao_uma_vez_e_grava_o_diagnostico(self) -> None:
        selecionada = _bgr("rede_lista_selecionada.png")
        cliques: list[tuple[float, float]] = []
        with tempfile.TemporaryDirectory() as estado, patch.dict("os.environ", {"SIAA_STATE_DIR": estado}), patch.object(
            cf, "_rede", return_value=SimpleNamespace(box_bottom=96, center_x=1700)
        ), patch.object(cf, "_panel_box", return_value=_PAINEL), patch.object(
            cf, "refresh", side_effect=lambda _page: _vista(selecionada.copy())
        ), patch.object(cf, "_button", return_value=object()), patch.object(cf, "_click_button"), patch.object(
            cf, "click_shot", side_effect=lambda _v, x, y: cliques.append((x, y))
        ), patch.object(cf, "_pause", side_effect=lambda *_a, **_k: __import__("time").sleep(0.3)):
            log = RunLog()
            prazo = __import__("time").perf_counter() + 7
            with self.assertRaisesRegex(RuntimeError, "requisicao 200 ausente"):
                cf._gerar_consulta_200(None, _ACADEMICO, log, deadline=prazo)
            gravados = list((Path(estado) / "diagnostics").glob("rede-captura-*-requisicao-200-ausente.png"))
            self.assertEqual(len(gravados), 1)
            recorte = cv2.imread(str(gravados[0]))
            self.assertIsNotNone(recorte)
            self.assertLessEqual(recorte.shape[0], 140)  # só as primeiras linhas, sem painel de detalhes
        self.assertEqual(len(cliques), 1)  # uma desseleção, não um laço de cliques
        nota = next(item for item in log.diagnostics if item.startswith("requisicao_200 "))
        self.assertRegex(nota, r"tentativas=\d+")
        self.assertIn("desselecao_tentada=sim", nota)
        self.assertIn("encerramento=prazo", nota)
        self.assertRegex(nota, r"selecoes_azuis=[1-9]")
        self.assertIn("nome_lido=0", nota)


if __name__ == "__main__":
    unittest.main()
