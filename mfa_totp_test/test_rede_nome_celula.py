"""Releitura da célula Nome na mesma captura (14/12/2026, ``rn-200c5277``, captura 78).

O Financeiro parou em ``financeiro_busca`` com ``nome_nao_exato``: uma única linha
``consultaTesouraria.jsf`` 200 xhr, bem visível no recorte gravado pela parada
(``rede_linux/rede_financeiro_nome_celula_c78.png``: x 1447–1917, y 110–834 da captura 1919x838, só o
DevTools a partir da coluna Nome). A página do SIAA à esquerda (x 690–1447 do painel lido) não foi
preservada; aqui ela vem da captura real ``rede_financeiro_com_rede_do_academico.png`` (Consulta Alunos
- Caf, sanitizada). Com essa página o painel inteiro lê ``consultaTesouraria,jjsf``; com fundo liso, os
mesmos pixels do DevTools leem o nome exato. A releitura usa só a célula Nome. Tesseract real.
"""

from __future__ import annotations

import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

from canvas_remote import collect_flow as cf
from canvas_remote import rede_limpa as rl
from canvas_remote.canvas_actions import View, read_ocr
from canvas_remote.network_panel import layout_of
from remoteapp_ocr import OcrLine

_FIX = Path(__file__).resolve().parent / "canvas_remote" / "fixtures" / "rede_linux"
ACAD = next(m for m in cf._MODULES if m["modulo"] == "academico")
FIN = next(m for m in cf._MODULES if m["modulo"] == "financeiro")
INSC = cf._inscricoes.SPEC
_SW, _SH, _X0, _Y0 = 1919, 838, 1447, 110
_PAINEL = (690, _Y0, 1917, _SH - 4)
_CACHE: dict[str, np.ndarray] = {}


def _img(nome: str) -> np.ndarray:
    if nome not in _CACHE:
        _CACHE[nome] = cv2.imread(str(_FIX / nome))
    return _CACHE[nome].copy()


def _view(bgr: np.ndarray, capture_id: int = 78) -> View:
    h, w = bgr.shape[:2]
    return View(None, float(w), float(h), w, h, bgr, 0, 0, capture_id=capture_id)


def _c78(pagina: bool = True) -> View:
    """Captura 78 recomposta: DevTools gravado pela parada + página (real ou fundo liso) à esquerda."""
    recorte = _img("rede_financeiro_nome_celula_c78.png")
    h, w = recorte.shape[:2]
    bgr = (_img("rede_financeiro_com_rede_do_academico.png")[:_SH, :_SW] if pagina
           else np.full((_SH, _SW, 3), 40, np.uint8))
    bgr[_Y0:_Y0 + h, _X0:_X0 + w] = recorte
    return _view(bgr)


def _ler(view: View, spec: dict) -> rl.LeituraLista:
    with patch.object(cf, "_rede", return_value=object()), \
            patch.object(cf, "_panel_box", return_value=_PAINEL), \
            patch.object(cf, "_filter_evidence", return_value=(True, "")):
        return rl.ler_lista(view, spec)


class Captura78Test(unittest.TestCase):
    def test_tokens_e_caixas_da_leitura_recusada(self) -> None:
        view = _c78()
        lines, words = read_ocr(view, _PAINEL, psm=6)
        layout = layout_of(_PAINEL, [*lines, *words])
        self.assertEqual(round(layout.columns["nome"][0]), 1455)   # Nome delimitado pelos cabeçalhos
        self.assertEqual(round(layout.columns["status"][0]), 1597)
        (linha,) = rl.linhas_da_lista(words, layout, tipo_sem_coluna=True)
        icone = [w for w in words if abs(w.center_y - linha.y) <= 8 and w.box_right <= 1455 + rl.FRONTEIRA_ICONE]
        self.assertEqual(len(icone), 1)                            # ícone separado pela geometria
        self.assertFalse(linha.nome_ambiguo)
        self.assertGreaterEqual(linha.caixa_nome[0], 1455 + rl.FRONTEIRA_ICONE - rl.FOLGA_NOME)
        self.assertLess(linha.caixa_nome[2], 1597)                 # nome inteiro dentro da coluna
        self.assertEqual(linha.nome, "consultatesourariajjsf")     # ".jsf" lido ",jjsf"
        self.assertFalse(rl._nome_exato(linha, FIN))
        self.assertTrue(linha.ok_200)
        self.assertEqual(linha.tipo, "xhr")

    def test_mesmos_pixels_do_devtools_com_fundo_liso_leem_o_nome(self) -> None:
        leitura = _ler(_c78(pagina=False), FIN)
        self.assertEqual(rl.avaliar_requisicoes_buscar(leitura, FIN)[1], "ok")
        self.assertEqual(leitura.releitura, "")                     # sem releitura

    def test_celula_relida_confirma_o_nome_exato(self) -> None:
        leitura = _ler(_c78(), FIN)
        ys, motivo = rl.avaliar_requisicoes_buscar(leitura, FIN)
        self.assertEqual(motivo, "ok")
        self.assertEqual(len(ys), 1)
        self.assertEqual(leitura.releitura, "1/1")
        self.assertEqual(rl._nota_releitura(leitura), " releitura_nome=1/1")

    def test_codigo_anterior_parava_nesta_captura(self) -> None:
        with patch.object(rl, "reler_celula_nome", return_value=None):
            leitura = _ler(_c78(), FIN)
        self.assertEqual(rl.avaliar_requisicoes_buscar(leitura, FIN)[1], "nome_nao_exato")
        self.assertEqual(leitura.releitura, "0/1")

    def test_releitura_com_outro_nome_continua_recusada(self) -> None:
        for lido in ("consultatesouraria.jsfx", "xconsultatesouraria.jsf", "consultalesouraria.jsf",
                     "consultatesourariajjsf", "consultaacademico.jsf", "consultatesouraria", ""):
            with self.subTest(lido=lido), patch.object(rl, "reler_celula_nome", return_value=lido):
                leitura = _ler(_c78(), FIN)
                self.assertEqual(rl.avaliar_requisicoes_buscar(leitura, FIN)[1], "nome_nao_exato")

    def test_status_e_tipo_continuam_exigidos(self) -> None:
        leitura = _ler(_c78(), FIN)
        sem_200 = rl.LeituraLista(leitura.textos, leitura.modulo, (), leitura.exato, leitura.documento, ())
        self.assertEqual(rl.avaliar_requisicoes_buscar(sem_200, FIN)[1], "sem_200")
        sem_tipo = rl.LeituraLista(leitura.textos, leitura.modulo, leitura.ok_200, leitura.exato, (), ())
        self.assertEqual(rl.avaliar_requisicoes_buscar(sem_tipo, FIN)[1], "tipo_nao_xhr")


class CelulaTest(unittest.TestCase):
    _LINHA = rl.LinhaLida(361.0, "consultatesourariajjsf", True, False, 1461.0, False, "xhr",
                          (1473.0, 355.0, 1585.0, 367.0))

    def test_linha_ambigua_nao_e_relida(self) -> None:
        ambigua = rl.LinhaLida(361.0, "x", True, False, 1461.0, True, "xhr", (1473.0, 355.0, 1585.0, 367.0))
        with patch("remoteapp_ocr.ocr_region_from_bgr_crop") as ocr:
            self.assertIsNone(rl.reler_celula_nome(_c78(), ambigua, (1455.0, 1597.0)))
        ocr.assert_not_called()

    def test_recorte_e_so_a_celula_sem_o_icone(self) -> None:
        with patch("remoteapp_ocr.ocr_region_from_bgr_crop", return_value=([], [])) as ocr:
            self.assertIsNone(rl.reler_celula_nome(_c78(), self._LINHA, (1455.0, 1597.0)))
        args, kw = ocr.call_args
        self.assertEqual(args[1:5], (1469, 352, 1597, 371))  # da fronteira do ícone ao Status
        self.assertEqual((kw["scale"], kw["psm"]), (rl.ESCALA_CELULA, 7))

    def test_palavra_fora_da_celula_e_recusada(self) -> None:
        fora = OcrLine("consultaTesouraria.jsf", 1530, 361, 130, 12, 1460, 355, 1590, 367)
        with patch("remoteapp_ocr.ocr_region_from_bgr_crop", return_value=([], [fora])):
            self.assertIsNone(rl.reler_celula_nome(_c78(), self._LINHA, (1455.0, 1597.0)))


class OutrosModulosTest(unittest.TestCase):
    """As demais capturas reais da lista continuam com o mesmo resultado."""

    def test_academico_duas_xhr(self) -> None:
        leitura = rl.ler_lista(_view(_img("rede_academico_duas_xhr_buscar.png"), 1), ACAD)
        ys, motivo = rl.avaliar_requisicoes_buscar(leitura, ACAD)
        self.assertEqual((motivo, len(ys)), ("ok", 2))

    def test_linhas_do_academico_nao_viram_financeiro_na_releitura(self) -> None:
        bgr = _img("rede_academico_duas_xhr_buscar.png")
        bgr[381 - 9:381 + 10, 1450:1915] = 255  # só a primeira linha (variante de uma linha)
        leitura = rl.ler_lista(_view(bgr, 2), FIN)
        self.assertEqual(rl.avaliar_requisicoes_buscar(leitura, FIN)[1], "nome_nao_exato")
        self.assertEqual(leitura.releitura, "0/1")

    def test_inscricoes_icone_qo(self) -> None:
        leitura = rl.ler_lista(_view(_img("rede_inscricoes_icone_qo.png"), 1), INSC)
        self.assertEqual(rl.avaliar_requisicao_unica(leitura)[1], "ok")


if __name__ == "__main__":
    unittest.main()
