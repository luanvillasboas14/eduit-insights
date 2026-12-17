"""Acadêmico recusado 8 s depois de um clique que funcionou (02/12/2026, ``rn-643e1b9e``).

Renovação automática só do Acadêmico, com o SIAA ainda autenticado e a aba "Consulta De
Candidatos Por Cpf" deixada pela renovação anterior. O executor clicou em "Consulta Acadêmica",
esperou 8 s e recusou com ``formulario=nao aba=inscricoes destaque=ausente``. Uma captura feita
depois, sem nenhum clique, mostrou a aba "Consulta Acadêmica" aberta e o formulário pronto.

Fixtures (``fixtures/formulario_linux``), capturas reais e sanitizadas:

- ``recusa_academico_aba_inscricoes.png``: o recorte que a própria recusa gravou (faixa das abas,
  x 14–78 %, y 16–36 % da captura de 1919×838), com a barra do usuário coberta.
- ``academico_aberta_depois_da_recusa.png``: o canvas (1919×838) lido depois da recusa, com o
  usuário coberto. Formulário vazio, sem dado de aluno.

Tesseract real; relógio, ``refresh`` e clique simulados. Sem navegador e sem cookie.
"""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import cv2
import numpy as np

from canvas_remote import collect_flow as cf
from canvas_remote import menu_arvore as _menu_arvore
from canvas_remote.canvas_actions import View

_ARVORE_VAZIA = _menu_arvore.Arvore(())  # decisão injetada: a árvore não é lida
_FIX = Path(__file__).resolve().parent / "canvas_remote" / "fixtures" / "formulario_linux"
_LARGURA, _ALTURA = 1919, 838
_ACADEMICO = next(spec for spec in cf._MODULES if spec["modulo"] == "academico")
_PONTO_ITEM = (136.0, 324.0)  # "Consulta Acadêmica" no menu expandido


def _vista(bgr, capture_id: int) -> View:
    h, w = bgr.shape[:2]
    return View(None, float(w), float(h), w, h, bgr, 0, 0, capture_id=capture_id)


def _antes() -> View:
    """Tela da recusa: o recorte gravado, na mesma posição, sobre um canvas branco."""
    recorte = cv2.imread(str(_FIX / "recusa_academico_aba_inscricoes.png"))
    bgr = np.full((_ALTURA, _LARGURA, 3), 255, np.uint8)
    x0, y0 = int(_LARGURA * 0.14), int(_ALTURA * 0.16)
    bgr[y0:y0 + recorte.shape[0], x0:x0 + recorte.shape[1]] = recorte
    return _vista(bgr, 9)


def _depois() -> View:
    return _vista(cv2.imread(str(_FIX / "academico_aberta_depois_da_recusa.png")), 10)


class _Relogio:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t

    def pausa(self, segundos: float, _deadline=None) -> None:
        self.t += max(segundos, 0.0) or 0.01


class CapturasReaisTest(unittest.TestCase):
    def test_recusa_reproduz_os_fatos_gravados(self) -> None:
        fatos = cf._facts(_antes())
        self.assertEqual((fatos.form_present, fatos.identified, fatos.highlight), (False, "inscricoes", None))
        self.assertFalse(cf._form_matches(_antes(), "academico"))

    def test_tela_posterior_tem_o_academico_aberto(self) -> None:
        fatos = cf._facts(_depois())
        self.assertEqual((fatos.form_present, fatos.identified, fatos.highlight),
                         (True, "academico", "academico"))
        self.assertTrue(cf._form_matches(_depois(), "academico"))


class AberturaLentaTest(unittest.TestCase):
    """O formulário aparece ``abre_em`` segundos depois do único clique no item do menu."""

    def _rodar(self, abre_em: float):
        antes, depois = _antes(), _depois()
        relogio = _Relogio()
        cliques: list[tuple[float, float, float]] = []
        cache: dict[int, bool] = {}
        reconhecer = cf._form_matches

        def ler(_page):
            if cliques and relogio.t - cliques[0][2] >= abre_em:
                return depois
            return antes

        def casou(view, modulo):  # OCR real, uma vez por imagem
            chave = view.capture_id
            if chave not in cache:
                cache[chave] = reconhecer(view, modulo)
            return cache[chave]

        with tempfile.TemporaryDirectory() as estado, patch.dict(os.environ, {"SIAA_STATE_DIR": estado}), \
                patch.object(cf.time, "perf_counter", relogio), patch.object(cf, "_pause", relogio.pausa), \
                patch.object(cf, "refresh", side_effect=ler), patch.object(cf, "_raise_if_expired"), \
                patch.object(cf, "_form_matches", side_effect=casou), \
                patch.object(cf, "_observar_menu"), \
                patch.object(cf, "_decisao_do_menu", return_value=(_ARVORE_VAZIA, _menu_arvore.Decisao("clicar_filho", "item de consulta visivel", _PONTO_ITEM))), \
                patch.object(cf, "click_shot",
                             side_effect=lambda _v, x, y, **_k: cliques.append((x, y, relogio.t))):
            erro = None
            try:
                cf.open_consulta(None, _ACADEMICO, cf.RunLog())
            except RuntimeError as exc:
                erro = str(exc)
        return erro, [(x, y) for x, y, _t in cliques]

    def test_rn_643e1b9e_com_a_espera_antiga_recusa(self) -> None:
        # Reproduz a falha: com 8 s, a aba que abre aos 12 s chega depois da recusa.
        with patch.object(cf, "_ESPERA_FORMULARIO_S", 8.0):
            erro, cliques = self._rodar(abre_em=12.0)
        self.assertEqual(erro, "formulario ausente")
        self.assertEqual(cliques, [_PONTO_ITEM])

    def test_abertura_em_12_s_e_aceita_sem_novo_clique(self) -> None:
        erro, cliques = self._rodar(abre_em=12.0)
        self.assertIsNone(erro)
        self.assertEqual(cliques, [_PONTO_ITEM])

    def test_ausente_depois_de_20_s_ainda_recusa(self) -> None:
        erro, cliques = self._rodar(abre_em=25.0)
        self.assertEqual(erro, "formulario ausente")
        self.assertEqual(cliques, [_PONTO_ITEM])


if __name__ == "__main__":
    unittest.main()
