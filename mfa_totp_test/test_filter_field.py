"""Campo de filtro da Rede. Não usa navegador nem cookie."""

from __future__ import annotations

import inspect
import unittest

from canvas_remote.collect_flow import _apply_network_filter
from canvas_remote.network_panel import (
    devtools_note,
    filter_confirmed,
    filter_field_line,
    sanitize_filter_text,
)
from remoteapp_ocr import OcrLine


def _line(text: str, x0: float, y0: float, x1: float, y1: float) -> OcrLine:
    return OcrLine(text, (x0 + x1) / 2, (y0 + y1) / 2, 100, 16, x0, y0, x1, y1)


class FilterFieldTest(unittest.TestCase):
    def _captura(self) -> list[OcrLine]:
        return [
            _line("consultatesouraria jsf", 1244, 217, 1384, 231),
            _line("o o inverter", 1651, 212, 1770, 232),
            _line("mais filtros", 1809, 217, 1898, 229),
            _line("tudo fetch xhr", 1214, 250, 1382, 266),
            _line("consultatesouraria jsf", 1244, 420, 1500, 436),
        ]

    def test_campo_fica_na_barra_e_nao_na_lista(self) -> None:
        lines = self._captura()
        field = filter_field_line(lines, list_top=382)
        self.assertIsNotNone(field)
        assert field is not None
        self.assertLess(field.center_y, 240)
        self.assertLess(field.center_x, 1600)
        self.assertTrue(filter_confirmed(field, "consultatesouraria", list_top=382))
        lista = lines[-1]
        self.assertFalse(filter_confirmed(lista, "consultatesouraria", list_top=382))

    def test_mais_filtros_nao_e_o_campo(self) -> None:
        field = filter_field_line(self._captura(), list_top=382)
        assert field is not None
        self.assertNotIn("mais filtro", field.normalized())

    def test_sem_barra_nao_escolhe_a_lista(self) -> None:
        lista = [_line("consultatesouraria jsf", 1244, 420, 1500, 436)]
        self.assertIsNone(filter_field_line(lista, list_top=None))

    def test_painel_ausente_so_registra_o_que_apareceu(self) -> None:
        note = devtools_note([_line("Console", 40, 40, 120, 58)])
        self.assertIn("console=1", note)
        self.assertNotIn("f12", note.lower())
        self.assertNotIn("@", note)
        self.assertEqual(sanitize_filter_text("consultaTesouraria.jsf"), "consultatesouraria.jsf")
        self.assertEqual(sanitize_filter_text("jsessionid=abc"), "omitido")

    def test_preenchimento_nao_reabre_o_devtools(self) -> None:
        fonte = inspect.getsource(_apply_network_filter)
        self.assertNotIn("F12", fonte)
        self.assertNotIn("Buscar", fonte)
        self.assertNotIn("buscar", fonte)


if __name__ == "__main__":
    unittest.main()
