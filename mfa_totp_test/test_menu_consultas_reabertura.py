"""Leitura do menu acadêmico com "Consultas" selecionado (falha real de 21/11/2026, 22:22 UTC).

Tesseract real sobre recortes sanitizados do menu (x 0-422 da captura 1919x838):
- ``menu_consultas_selecionado_recolhido.png``: **captura real** da parada de 21/11
  (diagnóstico do executor). "Consultas" selecionado e recolhido; o psm 6 lê
  "Consuttas)" e a faixa azul lê "Consultas". Antes da correção: 0 cliques e parada
  "item de consulta ausente".
A abertura (cliques, limites, prazo) passou para ``test_menu_arvore.AberturaTest`` com a árvore
estrutural (16/12/2026); aqui ficam as leituras dos auxiliares de ``screen_nav``.
- ``menu_filho_destacado_composto.png``: **imagem composta** a partir da captura real
  ``menu_consultas_expandido.png``: "Consulta Acadêmica" destacado e "Consultas" sem
  destaque (linha tomada de ``menu_consultas_recolhido.png``).
"""

from __future__ import annotations

import unittest
from pathlib import Path

import cv2
import numpy as np

from canvas_remote import collect_flow as cf
from canvas_remote.canvas_actions import View, read_words
from canvas_remote.screen_nav import alvo_consultas, alvo_filho, consultas_recolhido

_FIXTURES = Path(__file__).resolve().parent / "canvas_remote" / "fixtures" / "menu_linux"
_LARGURA, _ALTURA = 1919, 838
_TOPO_RECORTE = 167
_PADROES = {item["modulo"]: item["menu"] for item in cf._MODULES}
_ACADEMICO = cf._MODULES[0]


def _vista(nome: str, capture_id: int = 8) -> View:
    recorte = cv2.imread(str(_FIXTURES / nome))
    if recorte is None:
        raise FileNotFoundError(_FIXTURES / nome)
    bgr = np.zeros((_ALTURA, _LARGURA, 3), np.uint8)
    bgr[_TOPO_RECORTE:_TOPO_RECORTE + recorte.shape[0], 0:recorte.shape[1]] = recorte
    return View(None, float(_LARGURA), float(_ALTURA), _LARGURA, _ALTURA, bgr, 0, 0, capture_id=capture_id)


def _ler(vista: View):
    box, linhas = cf._menu(vista)
    return linhas, read_words(vista, box, psm=6)


class LeituraTest(unittest.TestCase):
    def test_consultas_selecionado_vira_alvo_na_captura_real(self) -> None:
        linhas, palavras = _ler(_vista("menu_consultas_selecionado_recolhido.png"))
        alvo = alvo_consultas(linhas, palavras, "academico", _PADROES, cf._CONSULTAS)
        self.assertEqual(alvo.motivo, "ok")
        self.assertTrue(60 <= alvo.x <= 125 and 274 <= alvo.y <= 290, alvo)
        self.assertIs(consultas_recolhido(linhas, "academico", _PADROES, cf._CONSULTAS), True)
        filho = alvo_filho(linhas, palavras, "academico", _PADROES, _ACADEMICO["child"], cf._CONSULTAS)
        self.assertEqual(filho.motivo, "ausente")

    def test_filho_destacado_e_reconhecido(self) -> None:
        linhas, palavras = _ler(_vista("menu_filho_destacado_composto.png"))
        filho = alvo_filho(linhas, palavras, "academico", _PADROES, _ACADEMICO["child"], cf._CONSULTAS)
        self.assertEqual(filho.motivo, "ok")
        self.assertTrue(80 <= filho.x <= 200 and 318 <= filho.y <= 332, filho)
        self.assertIs(consultas_recolhido(linhas, "academico", _PADROES, cf._CONSULTAS), False)

    def test_linha_larga_sem_palavras_nao_vira_rotulo(self) -> None:
        from canvas_remote import screen_nav as sn
        from remoteapp_ocr import OcrLine

        larga = OcrLine("Consultas", 200, 282, _LARGURA, _ALTURA, 47, 275, 420, 289)
        justa = OcrLine("Consultas", 84, 282, _LARGURA, _ALTURA, 47, 275, 121, 289)
        self.assertEqual(sn._rotulo_isolado(larga, [], cf._CONSULTAS), [])
        self.assertEqual(sn._rotulo_isolado(justa, [], cf._CONSULTAS), [justa])

    def test_linha_fundida_com_o_painel_nao_vira_alvo_pela_faixa(self) -> None:
        linhas, palavras = _ler(_vista("menu_consultas_recolhido.png"))
        alvo = alvo_consultas(linhas, palavras, "academico", _PADROES, cf._CONSULTAS)
        self.assertEqual(alvo.motivo, "ok")
        self.assertTrue(60 <= alvo.x <= 125, alvo)  # rótulo, nunca o centro de "Consultas 1. Jurid"


if __name__ == "__main__":
    unittest.main()
