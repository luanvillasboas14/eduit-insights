"""Rótulo selecionado lido duas vezes no menu (psm 6 normal e faixa azul invertida).

Falha real de 26/11/2026 10:32 UTC (renovação rn-1a5343b8): com "Financeiro" selecionado,
o psm 6 leu "OGD" e a faixa azul leu "Financeiro" na mesma posição. As duas linhas entravam
no menu; "OGD", 1 px abaixo e com o mesmo recuo, fechava o grupo do Financeiro e
"Consultas" ficava ausente ("item de consulta ausente", sem nenhum clique em Consultas).

A correção remove só a leitura do psm 6 que está sobre o rótulo invertido (sobreposição
espacial). Itens vizinhos, uma linha acima ou abaixo, continuam.
"""

from __future__ import annotations

import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

from canvas_remote import collect_flow as cf
from canvas_remote.canvas_actions import View, read_words
from canvas_remote.screen_nav import alvo_consultas, alvo_filho, consultas_recolhido, grupo_expandido
from remoteapp_ocr import OcrLine

_FIXTURES = Path(__file__).resolve().parent / "canvas_remote" / "fixtures" / "menu_linux"
_LARGURA, _ALTURA = 1919, 838
_TOPO_RECORTE = 167
_PADROES = {item["modulo"]: item["menu"] for item in cf._MODULES}
_FINANCEIRO = next(m for m in cf._MODULES if m["modulo"] == "financeiro")
_REAL = "menu_financeiro_selecionado_ocr_falso.png"


def _vista(nome: str) -> View:
    recorte = cv2.imread(str(_FIXTURES / nome))
    if recorte is None:
        raise FileNotFoundError(_FIXTURES / nome)
    bgr = np.zeros((_ALTURA, _LARGURA, 3), np.uint8)
    bgr[_TOPO_RECORTE:_TOPO_RECORTE + recorte.shape[0], 0:recorte.shape[1]] = recorte
    return View(None, float(_LARGURA), float(_ALTURA), _LARGURA, _ALTURA, bgr, 0, 0, capture_id=35)


def _linha(texto: str, esquerda: float, direita: float, centro_y: float, altura: float = 12) -> OcrLine:
    topo, base = centro_y - altura / 2, centro_y + altura / 2
    return OcrLine(texto, (esquerda + direita) / 2, centro_y, direita - esquerda, altura, esquerda, topo, direita, base)


def _menu_sem_correcao(vista: View):
    """O _menu de c1a0741: nenhuma leitura do psm 6 é removida."""
    with patch.object(cf, "_mesma_faixa", return_value=False):
        return cf._menu(vista)


class FalhaReal0732Test(unittest.TestCase):
    """Recorte real da parada de 26/11/2026 10:32 UTC, Tesseract real."""

    def test_reproducao_sem_correcao_grupo_fechado_e_consultas_ausente(self) -> None:
        vista = _vista(_REAL)
        _box, linhas = _menu_sem_correcao(vista)
        textos = [linha.normalized() for linha in linhas]
        self.assertIn("financeiro", textos)
        self.assertTrue(any(t and "financeiro" not in t and abs(l.center_y - 315) <= 3 and l.box_left < 60
                            for t, l in zip(textos, linhas)), textos)  # a leitura falsa na mesma faixa
        palavras = read_words(vista, cf._menu_box(vista), psm=6)
        self.assertFalse(grupo_expandido(linhas, "financeiro", _PADROES))
        self.assertEqual(alvo_consultas(linhas, palavras, "financeiro", _PADROES, cf._CONSULTAS).motivo, "ausente")

    def test_com_correcao_grupo_expandido_e_consultas_localizado(self) -> None:
        vista = _vista(_REAL)
        box, linhas = cf._menu(vista)
        palavras = read_words(vista, box, psm=6)
        na_faixa = [l for l in linhas if abs(l.center_y - 315) <= 3 and l.box_left < 60]
        self.assertEqual([l.normalized() for l in na_faixa], ["financeiro"])
        self.assertTrue(grupo_expandido(linhas, "financeiro", _PADROES))
        self.assertIs(consultas_recolhido(linhas, "financeiro", _PADROES, cf._CONSULTAS), True)
        alvo = alvo_consultas(linhas, palavras, "financeiro", _PADROES, cf._CONSULTAS)
        self.assertEqual(alvo.motivo, "ok")
        x, y = alvo.ponto
        self.assertTrue(60 <= x <= 125, x)
        self.assertTrue(325 <= y <= 340, y)
        filho = alvo_filho(linhas, palavras, "financeiro", _PADROES, _FINANCEIRO["child"], cf._CONSULTAS)
        self.assertEqual(filho.motivo, "ausente")  # Consultas recolhido: o próximo passo é clicá-lo

    def test_vizinhos_legitimos_continuam(self) -> None:
        vista = _vista(_REAL)
        _box, linhas = cf._menu(vista)
        _box, antes = _menu_sem_correcao(vista)
        removidas = [l for l in antes if not any(l.text == d.text and l.center_y == d.center_y for d in linhas)]
        self.assertEqual(len(removidas), 1)
        self.assertTrue(abs(removidas[0].center_y - 315) <= 3)
        for nome in ("consultas", "relatorios", "rotinas", "vestibular", "central atendimento"):
            self.assertTrue(any(nome in l.normalized() for l in linhas), nome)


class FixturesExistentesTest(unittest.TestCase):
    """Menus expandido, recolhido e com filho destacado: a correção só remove leitura sobre faixa azul."""

    def test_so_sai_leitura_sobre_o_rotulo_invertido(self) -> None:
        for caminho in sorted(_FIXTURES.glob("menu_*.png")):
            with self.subTest(caminho.name):
                vista = _vista(caminho.name)
                box = cf._menu_box(vista)
                extras = cf.rotulos_selecionados(vista.bgr, box, vista.shot_w, vista.shot_h)
                _box, depois = cf._menu(vista)
                _box, antes = _menu_sem_correcao(vista)
                chave = lambda l: (l.text, round(l.center_y, 1), round(l.box_left, 1))  # noqa: E731
                removidas = {chave(l) for l in antes} - {chave(l) for l in depois}
                # Só sai a leitura do psm 6 sobre um rótulo invertido (ex.: "Consuttas" sob a faixa
                # azul de "Consultas"), no máximo uma por faixa; todo o resto continua.
                for texto, y, _x in removidas:
                    self.assertTrue(any(e.box_top <= y <= e.box_bottom for e in extras), (texto, y))
                self.assertLessEqual(len(removidas), len(extras))
                for e in extras:
                    self.assertTrue(any(e.normalized() in l.normalized() and abs(l.center_y - e.center_y) <= 3
                                        for l in depois), e.text)  # o rótulo continua no menu


class MesmaFaixaTest(unittest.TestCase):
    extra = _linha("Financeiro", 49, 108, 315)

    def test_leitura_falsa_na_mesma_faixa(self) -> None:
        self.assertTrue(cf._mesma_faixa(_linha("OGD", 31, 70, 316), self.extra))

    def test_vizinhos_acima_e_abaixo_nao_entram(self) -> None:
        self.assertFalse(cf._mesma_faixa(_linha("Central Atendimento Ao Aluno", 31, 220, 298), self.extra))
        self.assertFalse(cf._mesma_faixa(_linha("Consultas", 47, 118, 332), self.extra))

    def test_vizinho_colado_de_altura_maior_nao_entra(self) -> None:
        # Linha seguinte lida com caixa alta (topo encostando no rótulo): o centro fica fora.
        self.assertFalse(cf._mesma_faixa(_linha("Consultas", 47, 118, 327, altura=16), self.extra))

    def test_sem_sobreposicao_horizontal_nao_entra(self) -> None:
        self.assertFalse(cf._mesma_faixa(_linha("4. Jurid", 377, 417, 315), self.extra))


class MenuSinteticoTest(unittest.TestCase):
    """_menu com OCR simulado: expandido, recolhido e vizinhos."""

    def rodar(self, psm6: list[OcrLine], invertidas: list[OcrLine]) -> list[OcrLine]:
        vista = View(None, float(_LARGURA), float(_ALTURA), _LARGURA, _ALTURA,
                     np.zeros((_ALTURA, _LARGURA, 3), np.uint8), 0, 0, capture_id=1)
        with patch.object(cf, "read_region", return_value=psm6), \
                patch.object(cf, "rotulos_selecionados", return_value=invertidas), \
                patch.object(cf, "recuo_do_no", side_effect=lambda _b, l, _a, _c: l.box_left):
            _box, linhas = cf._menu(vista)
        return linhas

    def test_expandido_rotulo_falso_sai_e_filhos_ficam(self) -> None:
        linhas = self.rodar(
            [_linha("Central Atendimento Ao Aluno", 31, 220, 298), _linha("OGD", 31, 70, 316),
             _linha("Consultas", 47, 118, 332), _linha("Relatorios", 47, 118, 349), _linha("Vestibular", 31, 100, 417)],
            [_linha("Financeiro", 31, 108, 315)],
        )
        textos = [l.text for l in linhas]
        self.assertNotIn("OGD", textos)
        for t in ("Central Atendimento Ao Aluno", "Consultas", "Relatorios", "Vestibular", "Financeiro"):
            self.assertIn(t, textos)
        self.assertTrue(grupo_expandido(linhas, "financeiro", _PADROES))

    def test_recolhido_proximo_modulo_vizinho_fica(self) -> None:
        linhas = self.rodar(
            [_linha("Central Atendimento Ao Aluno", 31, 220, 298), _linha("Fnanceir0", 31, 110, 315),
             _linha("Vestibular", 31, 100, 332)],
            [_linha("Financeiro", 31, 108, 315)],
        )
        self.assertEqual([l.text for l in linhas], ["Central Atendimento Ao Aluno", "Vestibular", "Financeiro"])
        self.assertFalse(grupo_expandido(linhas, "financeiro", _PADROES))

    def test_psm6_ja_leu_o_rotulo_nada_muda(self) -> None:
        psm6 = [_linha("Financeiro 4. Jurid", 31, 417, 315), _linha("Consultas", 47, 118, 332)]
        linhas = self.rodar(psm6, [_linha("Financeiro", 31, 108, 315)])
        self.assertEqual([l.text for l in linhas], ["Financeiro 4. Jurid", "Consultas"])


if __name__ == "__main__":
    unittest.main()
