"""Formulário ausente depois do menu com o aviso "Funcionalidade indisponível" (rn-58fdeaab, rn-9beb54ba).

Os recortes reais de recusa são recolocados na posição original da captura 1919×838. O Tesseract real
lê o aviso. Sem aviso (rn-643e1b9e, aba Início), a recusa continua a mesma.
"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

from canvas_remote import collect_flow as cf
from canvas_remote.canvas_actions import RunLog, View
from test_menu_arvore import _AMBOS_ABERTOS, _SPEC, _vista

_PARADAS = Path(__file__).resolve().parent / "canvas_remote" / "fixtures" / "paradas_linux"
_LARGURA, _ALTURA = 1919, 838
_ACAD = "recusa_rn_58fdeaab_academico_indisponivel.png"
_FIN = "recusa_rn_9beb54ba_financeiro_indisponivel.png"
_INICIO = "recusa_rn_643e1b9e_academico_aba_inicio.png"


def _pagina(nome: str, capture_id: int = 12) -> View:
    recorte = cv2.imread(str(_PARADAS / nome))
    if recorte is None:
        raise FileNotFoundError(_PARADAS / nome)
    bgr = np.full((_ALTURA, _LARGURA, 3), 255, np.uint8)
    x0, y0 = int(_LARGURA * 0.14), int(_ALTURA * 0.16)  # caixa de _refuse_screen
    bgr[y0:y0 + recorte.shape[0], x0:x0 + recorte.shape[1]] = recorte
    return View(None, float(_LARGURA), float(_ALTURA), _LARGURA, _ALTURA, bgr, 0, 0, capture_id=capture_id)


class AvisoNasCapturasTest(unittest.TestCase):
    def test_aviso_lido_nas_duas_recusas(self) -> None:
        for nome in (_ACAD, _FIN):
            with self.subTest(nome=nome):
                self.assertEqual(cf.aviso_da_pagina(_pagina(nome)), cf.AVISO_MODULO_INDISPONIVEL)

    def test_aba_inicio_sem_aviso(self) -> None:
        self.assertEqual(cf.aviso_da_pagina(_pagina(_INICIO)), cf.AVISO_NENHUM)


class AberturaComAvisoTest(unittest.TestCase):
    """open_consulta: menu real (filho visível), clique no item e a página seguinte é a recusa."""

    def _abrir(self, pagina: View, modulo: str):
        menu = _vista(_AMBOS_ABERTOS)
        cliques = []
        recusas = []

        def refresh(_page):
            return pagina if cliques else menu

        with tempfile.TemporaryDirectory() as estado, patch.dict("os.environ", {"SIAA_STATE_DIR": estado}), \
                patch.object(cf, "refresh", side_effect=refresh), patch.object(cf, "_pause"), \
                patch.object(cf, "_raise_if_expired"), patch.object(cf, "ensure_deadline"), \
                patch.object(cf, "_form_matches", return_value=False), \
                patch.object(cf, "_aguardar_formulario", side_effect=lambda page, _m, _d: refresh(page)), \
                patch.object(cf, "_module_tab", return_value=None), \
                patch.object(cf, "_refuse_screen", side_effect=lambda *_a: recusas.append(1) or (_ for _ in ()).throw(
                    RuntimeError("formulario ausente"))), \
                patch.object(cf, "click_shot", side_effect=lambda _v, x, y, **_k: cliques.append((x, y))):
            try:
                cf.open_consulta(None, _SPEC[modulo], RunLog())
            except cf.ModuloIndisponivel:
                return "modulo_indisponivel", cliques, recusas
            except RuntimeError as exc:
                return str(exc), cliques, recusas
        return None, cliques, recusas

    def test_aviso_vira_modulo_indisponivel(self) -> None:
        for nome, modulo in ((_ACAD, "academico"), (_FIN, "financeiro")):
            with self.subTest(modulo=modulo):
                erro, cliques, recusas = self._abrir(_pagina(nome), modulo)
                self.assertEqual(erro, "modulo_indisponivel")
                self.assertEqual(len(cliques), 1)  # só o item; nenhum clique a mais por causa do aviso
                self.assertEqual(recusas, [])

    def test_sem_aviso_recusa_igual_a_antes(self) -> None:
        erro, cliques, recusas = self._abrir(_pagina(_INICIO), "academico")
        self.assertEqual(erro, "formulario ausente")
        self.assertEqual(recusas, [1])

    def test_ocr_indisponivel_mantem_a_recusa(self) -> None:
        with patch.object(cf, "aviso_da_pagina", side_effect=OSError("tesseract")):
            erro, _c, recusas = self._abrir(_pagina(_ACAD), "academico")
        self.assertEqual((erro, recusas), ("formulario ausente", [1]))


if __name__ == "__main__":
    unittest.main()
