"""R3 sobre uma tela real: as duas consultas abertas, OCR de verdade e a tela reagindo a cada clique.

Base: ``rede_linux/rede_financeiro_aba_rede_nao_lida.png`` (captura real, sanitizada). O simulador só
recompõe a faixa de abas e a página com pedaços dela mesma: clicar no "×" fecha aquela aba, a seguinte
desliza para a esquerda e, sem abas, sobra o Início. Qualquer clique fora de um "×" é registrado como erro.
"""

from __future__ import annotations

import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

from canvas_remote import collect_flow as cf
from canvas_remote import recuperacao as rec
from canvas_remote.canvas_actions import RunLog, View

_F = Path(__file__).resolve().parent / "canvas_remote" / "fixtures" / "rede_linux"
_BASE = cv2.imread(str(_F / "rede_financeiro_aba_rede_nao_lida.png"))
_ACAD = next(s for s in cf._MODULES if s["modulo"] == "academico")
_FIN = next(s for s in cf._MODULES if s["modulo"] == "financeiro")
_Y0, _Y1 = 176, 203                                   # faixa de abas
_ABAS = {"academico": (417, 594, 160), "financeiro": (596, 779, 166)}  # x0, x1, "×" relativo a x0
_PAGINA = (slice(204, 815), slice(333, 1446))


class Tela:
    """Estado do portal: abas abertas na ordem. ``teimosa``: o "×" não fecha (aba que não responde)."""

    def __init__(self, *abertas: str, teimosa: str | None = None, expira: bool = False):
        self.abertas, self.teimosa, self.expira = list(abertas), teimosa, expira
        self.fechadas: list[str] = []
        self.fora: list[tuple[float, float]] = []

    def _caixas(self):
        x = 417
        for m in self.abertas:
            a, b, fecho = _ABAS[m]
            yield m, x, x + (b - a), x + fecho
            x += b - a + 2

    def captura(self, _page=None) -> View:
        img = _BASE.copy()
        img[_Y0:_Y1, 417:1440] = img[_Y0 + 4, 1000]
        for m, x0, x1, _f in self._caixas():
            a, b, _ = _ABAS[m]
            img[_Y0:_Y1, x0:x1] = _BASE[_Y0:_Y1, a:b]
        if not self.abertas or self.abertas[-1] != "financeiro":
            img[_PAGINA] = 255  # a página do Financeiro só existe com a aba dele na frente
        h, w = img.shape[:2]
        return View(None, float(w), float(h), w, h, img, 0, 0, capture_id=1)

    def clique(self, _view, x: float, y: float) -> None:
        for m, _a, _b, fecho in list(self._caixas()):
            if _Y0 <= y <= _Y1 and abs(x - fecho) <= 7:
                if m != self.teimosa:
                    self.abertas.remove(m)
                self.fechadas.append(m)
                return
        self.fora.append((x, y))


class R3RealTest(unittest.TestCase):
    def _reconstruir(self, tela: Tela, proximo=_ACAD):
        log = RunLog()
        with patch.object(cf, "refresh", side_effect=tela.captura), patch.object(cf, "click_shot", side_effect=tela.clique), \
                patch.object(cf, "_pause"):
            estado = rec.reconstruir(None, proximo, log, None)
        self.assertEqual(tela.fora, [], "clique fora do × de uma aba")
        return estado, log

    def test_duas_abertas_fecham_e_o_estado_e_conhecido(self) -> None:
        tela = Tela("academico", "financeiro")
        estado, _log = self._reconstruir(tela)
        self.assertEqual((estado.conhecido, estado.motivo), (True, "ok"))
        self.assertEqual((tela.abertas, sorted(tela.fechadas)), ([], ["academico", "financeiro"]))

    def test_so_o_academico_aberto(self) -> None:
        tela = Tela("academico")
        for proximo in (_FIN,):
            estado, _log = self._reconstruir(tela, proximo)
            self.assertEqual((estado.conhecido, tela.abertas, tela.fechadas), (True, [], ["academico"]))

    def test_so_o_financeiro_aberto(self) -> None:
        tela = Tela("financeiro")
        estado, _log = self._reconstruir(tela)
        self.assertEqual((estado.conhecido, tela.abertas, tela.fechadas), (True, [], ["financeiro"]))

    def test_aba_que_nao_fecha_para_com_um_clique(self) -> None:
        tela = Tela("academico", teimosa="academico")
        estado, _log = self._reconstruir(tela)
        self.assertFalse(estado.conhecido)
        self.assertEqual(tela.fechadas, ["academico"])


if __name__ == "__main__":
    unittest.main()
