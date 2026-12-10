"""Confirmação do filtro da Rede com o recorte real da prova do #54 (30/11/2026).

O campo tinha ``wsvcon01.jsf`` e a leitura do painel deu ``c_wsveon01jsf``. A releitura do
próprio campo (psm 7, sem margem, 4x e 2x) confirma o texto exato; outro filtro, texto de outro
módulo ou leitura ambígua não confirmam. Sem navegador.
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
_RECORTE = Path(__file__).resolve().parent / "canvas_remote" / "fixtures" / "rede_linux" / "filtro_wsvcon01_lido_wsveon01.png"
_CAMPO = (1454, 170, 1549, 186)


def _tela() -> np.ndarray:
    recorte = cv2.imread(str(_RECORTE))
    bgr = np.full((_H, _W, 3), 255, np.uint8)
    bgr[164:164 + recorte.shape[0], 1430:1430 + recorte.shape[1]] = recorte
    return bgr


def _campo(texto: str = "c_wsveon01jsf") -> OcrLine:
    x0, y0, x1, y1 = _CAMPO
    return OcrLine(texto, (x0 + x1) / 2, (y0 + y1) / 2, _W, _H, x0, y0, x1, y1)


class ReleituraRecorteRealTest(unittest.TestCase):
    def test_recorte_real_confirma_wsvcon01(self) -> None:
        relido = cf.releitura_do_filtro(_tela(), _CAMPO, _W, _H, "wsvcon01")
        self.assertIsNotNone(relido)
        self.assertIn("wsvcon01", relido)

    def test_recorte_real_nao_confirma_filtro_de_outro_modulo(self) -> None:
        for stem in ("consultatesouraria", "consultaacademico"):
            with self.subTest(stem=stem):
                self.assertIsNone(cf.releitura_do_filtro(_tela(), _CAMPO, _W, _H, stem))

    def test_sem_stem_nao_confirma(self) -> None:
        self.assertIsNone(cf.releitura_do_filtro(_tela(), _CAMPO, _W, _H, ""))

    def test_campo_vazio_nao_confirma(self) -> None:
        vazio = np.full((_H, _W, 3), 255, np.uint8)
        self.assertIsNone(cf.releitura_do_filtro(vazio, _CAMPO, _W, _H, "wsvcon01"))


class ReleituraAmbiguaTest(unittest.TestCase):
    def _com_leituras(self, textos: list[str], stem: str = "wsvcon01"):
        leituras = iter(textos + [""] * (len(cf._RELEITURA_FILTRO) - len(textos)))  # demais: vazias

        def ocr(*_a, **_k):
            return [_campo(next(leituras))]

        with patch("remoteapp_ocr.ocr_lines_from_bgr_crop", side_effect=ocr):
            return cf.releitura_do_filtro(_tela(), _CAMPO, _W, _H, stem)

    def test_letra_parecida_nao_confirma(self) -> None:
        self.assertIsNone(self._com_leituras(["wsveon01.jsf", "wsvcond1.jsf"]))

    def test_outro_filtro_em_qualquer_leitura_anula(self) -> None:
        self.assertIsNone(self._com_leituras(["wsvcon01.jsf", "consultaTesouraria.jsf"]))
        self.assertIsNone(self._com_leituras(["consultaAcademico.jsf", "wsvcon01.jsf"]))

    def test_mesmo_campo_com_dois_nomes_anula(self) -> None:
        self.assertIsNone(self._com_leituras(["wsvcon01.jsfconsultatesouraria", "wsvcon01.jsf"]))

    def test_mais_filtros_nao_confirma(self) -> None:
        self.assertIsNone(self._com_leituras(["mais filtros wsvcon01", "wsvcon01.jsf"]))

    def test_uma_leitura_exata_sem_conflito_confirma(self) -> None:
        self.assertIsNotNone(self._com_leituras(["wsveon01.jsf", "wsvcon01.jsf"]))


class EvidenciaDoFiltroTest(unittest.TestCase):
    def _evidencia(self, campo: OcrLine, list_top=400.0, stem="wsvcon01"):
        vista = View(None, float(_W), float(_H), _W, _H, _tela(), 0, 0, capture_id=91)
        with patch.object(cf, "_rede_ou_ancora", return_value=(object(), False)), \
                patch.object(cf, "_read_filter", return_value=((690, 107, 1917, 834), [], list_top, campo)):
            return cf._filter_evidence(vista, stem)

    def test_prova_do_54_passa_a_confirmar(self) -> None:
        ok, evidencia = self._evidencia(_campo())
        self.assertTrue(ok)
        self.assertIn("texto=c_wsveon01jsf", evidencia)
        self.assertIn("releitura=", evidencia)

    def test_leitura_direta_continua_sem_releitura(self) -> None:
        ok, evidencia = self._evidencia(_campo("wsvcon01.jsf"))
        self.assertTrue(ok)
        self.assertNotIn("releitura=", evidencia)

    def test_campo_abaixo_do_topo_da_lista_nao_e_relido(self) -> None:
        with patch.object(cf, "releitura_do_filtro", side_effect=AssertionError("releu")):
            ok, _ = self._evidencia(_campo(), list_top=150.0)
        self.assertFalse(ok)

    def test_financeiro_nao_aceita_o_campo_de_inscricoes(self) -> None:
        ok, _ = self._evidencia(_campo(), stem="consultatesouraria")
        self.assertFalse(ok)


if __name__ == "__main__":
    unittest.main()
