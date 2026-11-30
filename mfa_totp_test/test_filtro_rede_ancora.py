"""Verificação do filtro da Rede quando o OCR perde o rótulo "Rede" depois da digitação (19/11/2026).

Sem navegador nem OCR real: capturas, leitura do campo e teclado simulados. Confere que a
âncora da captura do clique é reaproveitada só com o mesmo tamanho de captura, que a
confirmação do texto continua obrigatória e que nada é digitado mais de duas vezes.
"""
from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from canvas_remote import collect_flow as cf
from canvas_remote.canvas_actions import RunLog

_REDE = object()


def _view(w=1919, h=838):
    return SimpleNamespace(shot_w=w, shot_h=h)


class _Teclado:
    def __init__(self) -> None:
        self.digitado: list[str] = []

    def press(self, _tecla) -> None:
        pass

    def type(self, texto, delay=0) -> None:
        self.digitado.append(texto)


class AncoraTest(unittest.TestCase):
    def rodar(self, *, rede_depois, confirma, tamanho_depois=(1919, 838), painel_visivel=True):
        """Primeira captura com a aba Rede; capturas seguintes conforme ``rede_depois``."""
        page = SimpleNamespace(keyboard=_Teclado())
        campo = SimpleNamespace(text="consultatesouraria.jsf", center_x=1420, center_y=179,
                                box_left=1349, box_top=170, box_right=1490, box_bottom=188)
        leituras: list[object] = []

        def ler_filtro(_view, rede):
            leituras.append(rede)
            return (690, 107, 1917, 834), [], 330, campo

        def rede(view):
            return _REDE if view is primeira else rede_depois

        primeira = _view()
        log = RunLog()
        with patch.object(cf, "_read_filter", side_effect=ler_filtro), patch.object(cf, "_rede", side_effect=rede), \
                patch.object(cf, "refresh", side_effect=lambda _p: _view(*tamanho_depois)), \
                patch.object(cf, "click_shot"), patch.object(cf, "_pause"), \
                patch.object(cf, "filter_confirmed", side_effect=lambda *_a, **_k: confirma), patch.object(cf, "releitura_do_filtro", return_value=None), \
                patch.object(cf, "read_region", return_value=[]), \
                patch.object(cf, "devtools_note", return_value="localizado mais_filtro=1 inverter=1"),                 patch.object(cf, "network_panel_open", return_value=painel_visivel):
            try:
                cf._apply_network_filter(page, primeira, _REDE, "consultaTesouraria.jsf", log, None)
                erro = ""
            except RuntimeError as exc:
                erro = str(exc)
        return erro, page.keyboard.digitado, leituras, log

    def test_rotulo_perdido_usa_a_ancora_do_clique_e_confirma(self) -> None:
        erro, digitado, leituras, log = self.rodar(rede_depois=None, confirma=True)
        # o fluxo segue depois da confirmação (a verificação do formulário vem em seguida)
        self.assertNotEqual(erro, "filtro da rede nao recebeu o texto")
        self.assertEqual(len(digitado), 1)
        self.assertEqual(leituras, [_REDE, _REDE])  # leitura do campo pela âncora anterior
        self.assertIn("rede ancorada na captura do clique", log.recoveries)

    def test_ancora_sem_o_texto_reescreve_uma_vez_e_para(self) -> None:
        erro, digitado, _leituras, log = self.rodar(rede_depois=None, confirma=False)
        self.assertEqual(erro, "filtro da rede nao recebeu o texto")
        self.assertEqual(len(digitado), 2)  # uma reescrita, nunca mais
        self.assertIn("filtro reescrito uma vez", log.recoveries)

    def test_ancora_sem_controles_da_rede_nao_reescreve(self) -> None:
        erro, digitado, _leituras, log = self.rodar(rede_depois=None, confirma=False, painel_visivel=False)
        self.assertEqual(erro, "filtro da rede nao recebeu o texto")
        self.assertEqual(len(digitado), 1)  # sem reescrita guiada pela âncora
        self.assertNotIn("filtro reescrito uma vez", log.recoveries)
        self.assertIn("ancora sem controles da rede: sem reescrita", log.diagnostics)

    def test_ancora_registrada_mesmo_se_so_a_primeira_leitura_usou(self) -> None:
        # 1ª leitura pela âncora (sem confirmação), reescrita com o rótulo de volta e confirmada.
        estados = iter([None, _REDE, _REDE, _REDE])
        erro, digitado, _l, log = self._rodar_seq(estados)
        self.assertEqual(len(digitado), 2)
        self.assertIn("rede ancorada na captura do clique", log.recoveries)

    def _rodar_seq(self, estados):
        page = SimpleNamespace(keyboard=_Teclado())
        campo = SimpleNamespace(text="x", center_x=1420, center_y=179, box_left=1349, box_top=170,
                                box_right=1490, box_bottom=188)
        primeira = _view()
        confirmacoes = iter([False, True])
        log = RunLog()
        with patch.object(cf, "_read_filter", return_value=((690, 107, 1917, 834), [], 330, campo)),                 patch.object(cf, "_rede", side_effect=lambda v: _REDE if v is primeira else next(estados)),                 patch.object(cf, "refresh", side_effect=lambda _p: _view()), patch.object(cf, "click_shot"),                 patch.object(cf, "_pause"), patch.object(cf, "read_region", return_value=[]),                 patch.object(cf, "filter_confirmed", side_effect=lambda *_a, **_k: next(confirmacoes)),                 patch.object(cf, "releitura_do_filtro", return_value=None),                 patch.object(cf, "network_panel_open", return_value=True),                 patch.object(cf, "devtools_note", return_value="localizado"):
            try:
                cf._apply_network_filter(page, primeira, _REDE, "consultaTesouraria.jsf", log, None)
                erro = ""
            except RuntimeError as exc:
                erro = str(exc)
        return erro, page.keyboard.digitado, None, log

    def test_captura_de_outro_tamanho_nao_reaproveita_a_ancora(self) -> None:
        erro, digitado, leituras, _log = self.rodar(rede_depois=None, confirma=True, tamanho_depois=(1600, 700))
        self.assertEqual(erro, "filtro da rede nao recebeu o texto")
        self.assertEqual(len(digitado), 1)
        self.assertEqual(leituras, [_REDE])  # só a leitura anterior ao clique

    def test_rotulo_presente_segue_como_antes(self) -> None:
        erro, digitado, _leituras, log = self.rodar(rede_depois=_REDE, confirma=True)
        self.assertNotEqual(erro, "filtro da rede nao recebeu o texto")
        self.assertEqual(len(digitado), 1)
        self.assertNotIn("rede ancorada na captura do clique", log.recoveries)


if __name__ == "__main__":
    unittest.main()
