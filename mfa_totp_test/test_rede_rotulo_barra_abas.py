"""Financeiro parado em "lista ilegivel" sem o rótulo "Rede" lido (rn-b9a8346a, 10/12/2026).

Captura real sanitizada (texto da URL e login cobertos com a cor do fundo; cobrir de branco ou
pixelar já muda a leitura da aba, o que mostra a instabilidade), feita 36 s depois da parada sem nenhuma ação
entre elas: ``fixtures/rede_linux/rede_financeiro_aba_rede_nao_lida.png``. O painel da Rede está
aberto, com uma única ``consultaTesouraria.jsf`` 200 xhr. As leituras normais (escala 2) leram a aba
como "x +", então ``_rede`` devolvia None, ``ler_lista`` devolvia None e a decisão era
``lista_ilegivel`` (a parada registrou ``recorte da lista indisponivel rede_ausente``). A releitura da
barra de abas, ancorada em "Manter log", acha a palavra "rede"; a lista volta a ser lida e passa
pelas mesmas verificações da requisição. Tesseract real, sem navegador.
"""

from __future__ import annotations

import unittest
from pathlib import Path
from unittest.mock import patch

import cv2

from canvas_remote import collect_flow as cf
from canvas_remote import rede_limpa as rl
from canvas_remote.canvas_actions import View

_CAPTURA = (Path(__file__).resolve().parent / "canvas_remote" / "fixtures" / "rede_linux"
            / "rede_financeiro_aba_rede_nao_lida.png")
_ACAD, _FIN = cf._MODULES[0], cf._MODULES[1]


def _view(bgr=None) -> View:
    if bgr is None:
        bgr = cv2.imread(str(_CAPTURA))
        assert bgr is not None, _CAPTURA
    h, w = bgr.shape[:2]
    return View(None, float(w), float(h), w, h, bgr, 0, 0, capture_id=1)


class ReproducaoDaParadaTest(unittest.TestCase):
    def test_sem_releitura_da_barra_a_decisao_e_lista_ilegivel(self) -> None:
        with patch.object(cf, "_rede_na_barra", lambda view, todas: None):
            v = _view()
            self.assertIsNone(cf._rede(v))
            leitura = rl.ler_lista(v, _FIN)
            self.assertIsNone(leitura)
            self.assertEqual(rl.avaliar_requisicoes_buscar(leitura, _FIN), ((), "lista_ilegivel"))

    def test_leituras_normais_nao_acham_o_rotulo(self) -> None:
        v = _view()
        self.assertIsNone(cf._rede_no_recorte(v))
        todas = cf.read_region(v, cf._full_box(v), psm=11)
        self.assertTrue(cf.network_panel_open(todas))
        self.assertIsNone(cf._rede_no_topo(v, todas))


class ReleituraDaBarraTest(unittest.TestCase):
    def test_rotulo_rede_na_aba_selecionada(self) -> None:
        v = _view()
        rede = cf._rede(v)
        self.assertIsNotNone(rede)
        self.assertEqual(rede.normalized(), "rede")
        # Aba "Rede" da captura: x 1622-1652, y 89-103 (barra de abas do DevTools, à direita).
        self.assertTrue(1600 < rede.center_x < 1670, rede)
        self.assertTrue(84 < rede.center_y < 108, rede)
        self.assertLess(rede.box_bottom, 117)  # acima de "Manter log": o painel começa abaixo

    def test_lista_lida_e_requisicao_unica_do_financeiro(self) -> None:
        v = _view()
        leitura = rl.ler_lista(v, _FIN)
        self.assertIsNotNone(leitura)
        ys, motivo = rl.avaliar_requisicoes_buscar(leitura, _FIN)
        self.assertEqual(motivo, "ok")
        self.assertEqual(len(ys), 1)
        self.assertTrue(350 < ys[0] < 370, ys)

    def test_mesma_lista_nao_vale_para_o_academico(self) -> None:
        v = _view()
        _ys, motivo = rl.avaliar_requisicoes_buscar(rl.ler_lista(v, _ACAD), _ACAD)
        self.assertNotEqual(motivo, "ok")

    def test_sem_controles_da_rede_nao_ha_releitura(self) -> None:
        bgr = cv2.imread(str(_CAPTURA))
        cv2.rectangle(bgr, (1560, 116), (1770, 135), (255, 255, 255), -1)  # "Manter log" e cache
        v = _view(bgr)
        todas = cf.read_region(v, cf._full_box(v), psm=11)
        self.assertIsNone(cf._rede_na_barra(v, todas))

    def test_sem_devtools_nao_ha_rede(self) -> None:
        bgr = cv2.imread(str(_CAPTURA))
        bgr[:, 1448:] = 255
        self.assertIsNone(cf._rede(_view(bgr)))

    def test_dois_rotulos_rede_na_barra_recusa(self) -> None:
        bgr = cv2.imread(str(_CAPTURA))
        aba = bgr[86:106, 1598:1660].copy()
        bgr[86:106, 1460:1522] = aba  # segunda aba "Rede" na mesma barra
        v = _view(bgr)
        todas = cf.read_region(v, cf._full_box(v), psm=11)
        self.assertIsNone(cf._rede_na_barra(v, todas))


if __name__ == "__main__":
    unittest.main()
