"""Filtro da Rede com OCR real (#24): âncora da captura do clique, confirmação e parada segura.

Usa a captura real sanitizada `fixtures/rede_linux/rede_financeiro_com_rede_do_academico.png`
(Rede aberta, filtro `consultaAcademico.jsf` no campo) e o Tesseract real. `_read_filter` e
`filter_confirmed` são os reais. Só a tela depois da digitação é simulada: a mesma imagem
(o teclado não altera a fixture), com ou sem o rótulo "Rede" legível, ou redimensionada.
"""
from __future__ import annotations

import dataclasses
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import cv2

from canvas_remote import collect_flow as cf
from canvas_remote.canvas_actions import RunLog, View

_FIXTURE = (Path(__file__).resolve().parent / "canvas_remote" / "fixtures" / "rede_linux"
            / "rede_financeiro_com_rede_do_academico.png")
_ACADEMICO = cf._MODULES[0]["filtro"]   # consultaAcademico.jsf (o que a fixture mostra no campo)
_FINANCEIRO = cf._MODULES[1]["filtro"]  # consultaTesouraria.jsf (não está na fixture)


def _vista(escala: float = 1.0, capture_id: int = 9) -> View:
    bgr = cv2.imread(str(_FIXTURE))
    if bgr is None:
        raise FileNotFoundError(_FIXTURE)
    if escala != 1.0:
        bgr = cv2.resize(bgr, None, fx=escala, fy=escala, interpolation=cv2.INTER_AREA)
    h, w = bgr.shape[:2]
    return View(None, float(w), float(h), w, h, bgr, 0, 0, capture_id=capture_id)


class FiltroComOcrRealTest(unittest.TestCase):
    def setUp(self) -> None:
        self.primeira = _vista()
        self.rede = cf._rede(self.primeira)  # aba Rede real da captura do clique
        self.assertIsNotNone(self.rede, "a fixture precisa mostrar a aba Rede")

    def rodar(self, filtro: str, *, rotulo_depois: bool, depois: View | None = None):
        digitado: list[str] = []
        cliques: list[tuple[float, float]] = []
        page = SimpleNamespace(keyboard=SimpleNamespace(press=lambda _t: None,
                                                        type=lambda texto, delay=0: digitado.append(texto)))
        log = RunLog()
        tela = depois or _vista(capture_id=10)
        real_rede = cf._rede
        with patch.object(cf, "refresh", return_value=tela), patch.object(cf, "_pause"), \
                patch.object(cf, "click_shot", side_effect=lambda _v, x, y, **_k: cliques.append((x, y))), \
                patch.object(cf, "_rede", side_effect=lambda v: real_rede(v) if rotulo_depois else None):
            try:
                cf._apply_network_filter(page, self.primeira, self.rede, filtro, log, None)
                erro = ""
            except RuntimeError as exc:
                erro = str(exc)
        return erro, digitado, cliques, log

    def test_filtro_confirmado_com_rotulo_perdido_usa_a_ancora(self) -> None:
        erro, digitado, cliques, log = self.rodar(_ACADEMICO, rotulo_depois=False)
        self.assertEqual(erro, "")
        self.assertEqual(digitado, [_ACADEMICO])  # uma digitação, sem reescrita
        self.assertIn("rede ancorada na captura do clique", log.recoveries)
        self.assertNotIn("filtro reescrito uma vez", log.recoveries)
        evid = [d for d in log.diagnostics if "campo=" in d][-1]
        self.assertTrue(evid.startswith("ancora=anterior "), evid)
        self.assertIn("texto=consultaacademico", evid)
        x, y = cliques[0]
        self.assertTrue(1340 < x < 1700 and 165 < y < 192, cliques)  # o campo, não a aba nem a página

    def test_filtro_confirmado_com_rotulo_presente_segue_como_antes(self) -> None:
        erro, digitado, _c, log = self.rodar(_ACADEMICO, rotulo_depois=True)
        self.assertEqual(erro, "")
        self.assertEqual(digitado, [_ACADEMICO])
        self.assertNotIn("rede ancorada na captura do clique", log.recoveries)

    def test_texto_que_nao_confere_reescreve_uma_vez_e_para(self) -> None:
        # O campo continua mostrando consultaAcademico: o texto do financeiro não confere.
        for rotulo in (False, True):
            with self.subTest(rotulo_depois=rotulo):
                erro, digitado, cliques, log = self.rodar(_FINANCEIRO, rotulo_depois=rotulo)
                self.assertEqual(erro, "filtro da rede nao recebeu o texto")
                self.assertEqual(digitado, [_FINANCEIRO, _FINANCEIRO])  # uma reescrita, nunca mais
                self.assertEqual(len(cliques), 2)
                self.assertIn("filtro reescrito uma vez", log.recoveries)
                evid = [d for d in log.diagnostics if "campo=" in d][-1]
                self.assertIn("texto=consultaacademico", evid)  # registra o que leu, sem cookie

    def test_tela_redimensionada_nao_reaproveita_a_ancora_e_para(self) -> None:
        reduzida = _vista(escala=0.8, capture_id=11)
        erro, digitado, cliques, log = self.rodar(_ACADEMICO, rotulo_depois=False, depois=reduzida)
        self.assertEqual(erro, "filtro da rede nao recebeu o texto")
        self.assertEqual(digitado, [_ACADEMICO])  # sem campo confiável, não digita de novo
        self.assertEqual(len(cliques), 1)
        self.assertNotIn("rede ancorada na captura do clique", log.recoveries)

    def test_mesmo_tamanho_sem_devtools_para_sem_clicar_nem_digitar_de_novo(self) -> None:
        # Captura seguinte do mesmo tamanho com o DevTools coberto (painel fechado/outra janela).
        tela = _vista(capture_id=12)
        tela.bgr[:, 1300:] = 255
        erro, digitado, cliques, log = self.rodar(_ACADEMICO, rotulo_depois=False, depois=tela)
        self.assertEqual(erro, "filtro da rede nao recebeu o texto")
        self.assertEqual(digitado, [_ACADEMICO])  # só a digitação original
        self.assertEqual(len(cliques), 1)          # só o clique original no campo
        self.assertNotIn("filtro reescrito uma vez", log.recoveries)

    def test_ancora_nao_aceita_texto_fora_da_linha_do_campo(self) -> None:
        # A confirmação real exige a linha do campo acima da lista: um texto igual só na lista não vale.
        _painel, _linhas, list_top, campo = cf._read_filter(self.primeira, self.rede)
        self.assertIsNotNone(campo)
        self.assertTrue(cf.filter_confirmed(campo, cf._filter_stem(_ACADEMICO), list_top=list_top))
        abaixo = dataclasses.replace(campo, center_y=list_top + 10)
        self.assertFalse(cf.filter_confirmed(abaixo, cf._filter_stem(_ACADEMICO), list_top=list_top))


if __name__ == "__main__":
    unittest.main()
