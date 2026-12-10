"""Filtro do Financeiro recusado com o texto certo no campo (rn-6969fd81, 09/12/2026 00:37 UTC).

O recorte real gravado na recusa mostra ``consultaTesouraria.jsf`` no campo, mas a caixa da linha do
campo começava depois do "c" encostado no ícone: o painel leu ``onsultatesourariajsf`` e a releitura
sem margem também perdeu o "c". A terceira variante da releitura estende só a borda esquerda e
confirma o texto exato. Outro filtro continua sem confirmação. Tesseract real, sem navegador.
"""

from __future__ import annotations

import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

from canvas_remote import collect_flow as cf
from canvas_remote.canvas_actions import View
from remoteapp_ocr import OcrLine

_W, _H = 1919, 838
_RECORTE = (Path(__file__).resolve().parent / "canvas_remote" / "fixtures" / "rede_linux"
            / "filtro_consultatesouraria_lido_sem_c.png")
_ORIGEM = (1448, 168)              # recorte gravado: campo - 40 px à esquerda, topo - 6 px
_CAMPO = (1488, 174, 1595, 186)    # caixa do campo lida na recusa
_TESOURARIA = cf._filter_stem(cf._MODULES[1]["filtro"])
_ACADEMICO = cf._filter_stem(cf._MODULES[0]["filtro"])


def _tela() -> np.ndarray:
    recorte = cv2.imread(str(_RECORTE))
    assert recorte is not None, _RECORTE
    bgr = np.full((_H, _W, 3), 255, np.uint8)
    x, y = _ORIGEM
    bgr[y:y + recorte.shape[0], x:x + recorte.shape[1]] = recorte
    return bgr


def _campo(texto: str = "onsultatesourariajsf") -> OcrLine:
    x0, y0, x1, y1 = _CAMPO
    return OcrLine(texto, (x0 + x1) / 2, (y0 + y1) / 2, _W, _H, x0, y0, x1, y1)


class ReleituraComBordaTest(unittest.TestCase):
    def test_stem_do_financeiro(self) -> None:
        self.assertEqual(_TESOURARIA, "consultatesouraria")

    def test_variantes_antigas_reproduzem_a_recusa(self) -> None:
        with patch.object(cf, "_RELEITURA_FILTRO", tuple(v for v in cf._RELEITURA_FILTRO if v[2] == 0)):
            self.assertIsNone(cf.releitura_do_filtro(_tela(), _CAMPO, _W, _H, _TESOURARIA))

    def test_borda_esquerda_confirma_o_texto_exato(self) -> None:
        relido = cf.releitura_do_filtro(_tela(), _CAMPO, _W, _H, _TESOURARIA)
        self.assertIsNotNone(relido)
        self.assertIn("consultatesouraria", relido)

    def test_mesmo_recorte_nao_confirma_outro_filtro(self) -> None:
        for stem in (_ACADEMICO, "wsvcon01"):
            with self.subTest(stem=stem):
                self.assertIsNone(cf.releitura_do_filtro(_tela(), _CAMPO, _W, _H, stem))

    def test_extensao_so_para_a_esquerda(self) -> None:
        caixas = []

        def ocr(_bgr, x0, y0, x1, y1, *_a, **_k):
            caixas.append((x0, y0, x1, y1))
            return []

        with patch("remoteapp_ocr.ocr_lines_from_bgr_crop", side_effect=ocr):
            cf.releitura_do_filtro(_tela(), _CAMPO, _W, _H, _TESOURARIA)
        x0, y0, x1, y1 = _CAMPO
        self.assertEqual(caixas[-1], (x0 - 12, y0, x1, y1))
        self.assertEqual(caixas[:-1], [(x0, y0, x1, y1)] * (len(caixas) - 1))


class EvidenciaDaRecusaTest(unittest.TestCase):
    def _evidencia(self, stem: str):
        vista = View(None, float(_W), float(_H), _W, _H, _tela(), 0, 0, capture_id=44)
        with patch.object(cf, "_rede_ou_ancora", return_value=(object(), False)), \
                patch.object(cf, "_read_filter", return_value=((690, 107, 1917, 834), [], 400.0, _campo())):
            return cf._filter_evidence(vista, stem)

    def test_leitura_sem_c_passa_a_confirmar_pela_releitura(self) -> None:
        ok, evidencia = self._evidencia(_TESOURARIA)
        self.assertTrue(ok)
        self.assertIn("texto=onsultatesourariajsf", evidencia)
        self.assertIn("releitura=", evidencia)

    def test_academico_nao_aceita_o_campo_do_financeiro(self) -> None:
        ok, _ = self._evidencia(_ACADEMICO)
        self.assertFalse(ok)


if __name__ == "__main__":
    unittest.main()
