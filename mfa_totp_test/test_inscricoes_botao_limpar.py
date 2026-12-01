"""Botão Limpar da Rede só na barra identificada e com um único par gravação + Limpar (01/12/2026).

Na prova do #57 o link vermelho "(sair)" da página do SIAA, dentro da faixa antiga (x ≥ 729), virou
um segundo "botão de gravação" e a busca recusou. Capturas reais (só DevTools) com variações. Na dúvida,
nada é localizado (e nada é clicado).
"""

from __future__ import annotations

import unittest
from pathlib import Path

import cv2
import numpy as np

from canvas_remote import collect_flow as cf
from canvas_remote import rede_limpa as rl
from canvas_remote.canvas_actions import View

_FIX = Path(__file__).resolve().parent / "canvas_remote" / "fixtures" / "rede_linux"
_REAIS = ("rede_inscricoes_acumulada.png", "rede_inscricoes_vazia_indicador.png", "rede_inscricoes_vazia_apos_f5.png")
_LIMPAR = (1492, 124)


def _bgr(nome: str = _REAIS[0]):
    return cv2.imread(str(_FIX / nome))


def _vista(bgr) -> View:
    h, w = bgr.shape[:2]
    return View(None, float(w), float(h), w, h, bgr, 0, 0, capture_id=1)


def _botao(bgr):
    v = _vista(bgr)
    return rl.botao_limpar(v, cf._rede(v))


def _anel(bgr, x, y, r=10, cor=(40, 40, 220), espessura=2):
    cv2.circle(bgr, (x, y), r, cor, espessura, cv2.LINE_AA)


class BarraIdentificadaTest(unittest.TestCase):
    def test_capturas_reais(self) -> None:
        for nome in _REAIS:
            with self.subTest(nome=nome):
                ponto = _botao(_bgr(nome))
                self.assertIsNotNone(ponto)
                self.assertAlmostEqual(ponto[0], _LIMPAR[0], delta=4)
                self.assertAlmostEqual(ponto[1], _LIMPAR[1], delta=4)

    def test_vermelho_na_pagina_do_siaa_nao_atrapalha(self) -> None:
        # Como o "(sair)" de 01/12: anel vermelho na página, na altura da barra, e outro mais perto do DevTools.
        bgr = _bgr()
        bgr[100:160, 700:1440] = 245
        _anel(bgr, 1186, 138)
        _anel(bgr, 1300, 124, r=7)
        _anel(bgr, 1330, 124, r=7, cor=(120, 120, 120))  # até um "par" falso na página
        ponto = _botao(bgr)
        self.assertIsNotNone(ponto)
        self.assertAlmostEqual(ponto[0], _LIMPAR[0], delta=4)

    def test_devtools_em_outra_posicao(self) -> None:
        for dx in (-300, -120):
            with self.subTest(dx=dx):
                base = _bgr()
                bgr = np.full_like(base, 30)
                bgr[83:838, 1447 + dx:1919 + dx] = base[83:838, 1447:1919]
                ponto = _botao(bgr)
                self.assertIsNotNone(ponto)
                self.assertAlmostEqual(ponto[0], _LIMPAR[0] + dx, delta=4)

    def test_sem_o_botao_limpar_nao_localiza(self) -> None:
        bgr = _bgr()
        bgr[114:135, 1482:1503] = 255
        self.assertIsNone(_botao(bgr))

    def test_sem_manter_log_a_barra_nao_e_identificada(self) -> None:
        bgr = _bgr()
        bgr[115:136, 1583:1650] = 255
        self.assertIsNone(_botao(bgr))

    def test_segundo_par_dentro_da_barra_recusa(self) -> None:
        bgr = _bgr()
        bgr[113:137, 1424:1452] = 255
        _anel(bgr, 1430, 124, r=7)  # outro "gravação" vermelho dentro da faixa
        self.assertIsNone(_botao(bgr))


class ParPuroTest(unittest.TestCase):
    def test_um_par(self) -> None:
        self.assertEqual(rl.par_gravacao_limpar([(100, 50, 6, True), (128, 50, 6, False), (182, 48, 6, False)]),
                         (128, 50))

    def test_nenhum_par(self) -> None:
        self.assertIsNone(rl.par_gravacao_limpar([(100, 50, 6, True), (182, 48, 6, False)]))
        self.assertIsNone(rl.par_gravacao_limpar([(128, 50, 6, False)]))
        self.assertIsNone(rl.par_gravacao_limpar([]))

    def test_dois_pares_ou_ambiguidade(self) -> None:
        self.assertIsNone(rl.par_gravacao_limpar([(100, 50, 6, True), (128, 50, 6, False),
                                                   (200, 50, 6, True), (228, 50, 6, False)]))
        self.assertIsNone(rl.par_gravacao_limpar([(100, 50, 6, True), (118, 50, 6, False), (140, 50, 6, False)]))

    def test_limpar_fora_da_linha_nao_conta(self) -> None:
        self.assertIsNone(rl.par_gravacao_limpar([(100, 50, 6, True), (128, 62, 6, False)]))


if __name__ == "__main__":
    unittest.main()
