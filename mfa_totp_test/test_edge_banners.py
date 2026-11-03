"""Avisos do Edge e reconhecimento da Rede. Sem navegador."""

from __future__ import annotations

import unittest

import numpy as np
from remoteapp_ocr import OcrLine

from canvas_remote.network_panel import (
    banner_targets,
    compact_mark,
    network_panel_open,
    should_press_f12,
)


def _line(text: str, x0: float, y0: float, x1: float, y1: float) -> OcrLine:
    return OcrLine(text, (x0 + x1) / 2, (y0 + y1) / 2, 100, 16, x0, y0, x1, y1)


class EdgeBannerTest(unittest.TestCase):
    def test_fecha_pelo_x_e_nao_pelo_texto(self) -> None:
        lines = [
            _line("nao e possivel atualizar sua", 1527, 35, 1770, 54),
            _line("xx", 1871, 39, 1886, 55),
            _line("localizacao. verifique as permissoes de", 1558, 61, 1855, 79),
            _line("restaurar paginas", 1540, 124, 1706, 144),
            _line("x", 1864, 118, 1878, 134),
        ]
        found = banner_targets(lines)
        self.assertEqual([item[0] for item in found], ["localizacao", "restaurar"])
        self.assertEqual(found[0][2].normalized(), "xx")
        self.assertNotIn("restaurar", found[1][2].normalized())
        self.assertGreater(found[1][2].center_x, 1800)

    def test_ausente_segue_sem_alvo(self) -> None:
        self.assertEqual(banner_targets([_line("consulta academica", 40, 40, 200, 58)]), [])

    def test_fonte_sozinha_nao_e_a_rede(self) -> None:
        self.assertFalse(network_panel_open([_line("fonte", 1480, 250, 1514, 265)]))
        aberto = network_panel_open(
            [
                _line("consultatesouraria jsf", 1190, 213, 1384, 235),
                _line("tudo", 1214, 250, 1246, 265),
                _line("fetch xhr doc", 1273, 248, 1382, 266),
                _line("css", 1404, 250, 1426, 265),
                _line("js", 1446, 250, 1459, 265),
                _line("fonte", 1480, 250, 1514, 265),
            ]
        )
        self.assertTrue(aberto)
        self.assertFalse(should_press_f12(panel_open=True, tab_found=False))
        self.assertFalse(should_press_f12(panel_open=False, tab_found=True))
        self.assertTrue(should_press_f12(panel_open=False, tab_found=False))

    def test_marca_compacta_nao_e_uma_barra(self) -> None:
        gray = np.zeros((40, 80), dtype=np.uint8)
        gray[:, :] = 240
        gray[10:14, 62:66] = 20
        point = compact_mark(gray)
        self.assertIsNotNone(point)
        assert point is not None
        self.assertGreater(point[0], 50)
        barra = np.zeros((40, 80), dtype=np.uint8)
        self.assertIsNone(compact_mark(barra))


if __name__ == "__main__":
    unittest.main()
