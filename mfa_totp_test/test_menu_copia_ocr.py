"""Menu de contexto da requisição: "Cópia" lida como "cepia" e menu do cabeçalho.

O menu real vem do recorte `fixtures/menu_copia_linux/menu_requisicao.png`,
lido pelo OCR real e pelos localizadores reais (`_menu_lines`, `copy_step`,
`cluster_menu`, `identificar_menu`); nenhum ponto de clique é injetado. Não há
captura real do menu do cabeçalho: esse caso e a ambiguidade usam linhas OCR
sintéticas, e isso está dito em cada teste.
"""

from __future__ import annotations

import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

from canvas_remote import collect_flow as cf
from canvas_remote.canvas_actions import RunLog, ShotTarget, View
from canvas_remote.context_menu import arrow_point, cluster_menu, copia_line, copy_step, identificar_menu, menu_rect
from remoteapp_ocr import OcrLine, normalize_text

_FIXTURE = Path(__file__).resolve().parent / "canvas_remote" / "fixtures" / "menu_copia_linux" / "menu_requisicao.png"
_LARGURA, _ALTURA = 1919, 838
_ORIGEM = (1344, 280)
_CLIQUE_LINHA = (1426.0, 338.0)  # centro da linha consultaAcademico.jsf na captura de 14/11
_ACADEMICO = cf._MODULES[0]


def _vista() -> View:
    recorte = cv2.imread(str(_FIXTURE))
    if recorte is None:
        raise FileNotFoundError(_FIXTURE)
    bgr = np.full((_ALTURA, _LARGURA, 3), 255, np.uint8)
    x, y = _ORIGEM
    bgr[y:y + recorte.shape[0], x:x + recorte.shape[1]] = recorte
    return View(None, float(_LARGURA), float(_ALTURA), _LARGURA, _ALTURA, bgr, 0, 0, capture_id=5)


def _sintetica(texto: str, esquerda: float, topo: float, largura: float = 90) -> OcrLine:
    return OcrLine(texto, esquerda + largura / 2, topo + 8, _LARGURA, _ALTURA, esquerda, topo, esquerda + largura, topo + 16)


def _menu_cabecalho() -> list[OcrLine]:
    """SINTÉTICO. Rótulos reais das colunas e dos itens comuns aos dois menus."""
    rotulos = ["Nome", "Status", "Tipo", "Iniciador", "Tamanho", "Hora", "Cascata", "Classificar por", "Opções de cabeçalho"]
    return [_sintetica(texto, 1448, 300 + 30 * i) for i, texto in enumerate(rotulos)]


class MenuRealTest(unittest.TestCase):
    def test_ocr_real_le_copia_como_cepia_e_o_localizador_aceita(self) -> None:
        linhas = cf._menu_lines(_vista())
        textos = [normalize_text(linha.text) for linha in linhas]
        self.assertIn("cepia", textos)  # a variante observada
        tipo, escolhida = copy_step(linhas)
        self.assertEqual(tipo, "abrir_copia")
        self.assertEqual(normalize_text(escolhida.text), "cepia")

    def test_menu_real_e_identificado_como_o_da_requisicao(self) -> None:
        linhas = cf._menu_lines(_vista())
        self.assertEqual(identificar_menu(linhas, _CLIQUE_LINHA), "requisicao")
        cluster = cluster_menu(linhas)
        copia = copia_line(cluster)
        self.assertIsNotNone(copia)
        esquerda, _topo, direita, _base = menu_rect(cluster)
        x, y = arrow_point(cluster, copia)
        self.assertTrue(esquerda < x <= direita and abs(y - copia.center_y) < 1)

    def test_menu_real_longe_do_clique_e_ambiguo(self) -> None:
        linhas = cf._menu_lines(_vista())
        self.assertEqual(identificar_menu(linhas, (700.0, 600.0)), "ambiguo")

    def test_copia_ausente_nao_identifica_a_requisicao(self) -> None:
        linhas = [linha for linha in cf._menu_lines(_vista()) if normalize_text(linha.text) != "cepia"]
        self.assertEqual(copy_step(linhas)[0], "ausente")
        self.assertEqual(identificar_menu(linhas, _CLIQUE_LINHA), "insuficiente")

    def test_copia_ambigua_recusa(self) -> None:
        linhas = cf._menu_lines(_vista())
        copia = next(linha for linha in linhas if normalize_text(linha.text) == "cepia")
        outra = replace(copia, center_y=copia.center_y + 120, box_top=copia.box_top + 120, box_bottom=copia.box_bottom + 120)
        self.assertEqual(copy_step([*linhas, outra])[0], "ambigua")


class MenuDoCabecalhoTest(unittest.TestCase):
    def test_menu_do_cabecalho_sintetico(self) -> None:
        linhas = _menu_cabecalho()
        self.assertEqual(copy_step(linhas)[0], "ausente")
        self.assertEqual(identificar_menu(linhas, (1426.0, 312.0)), "cabecalho")

    def test_classificar_por_sozinho_nao_conclui_cabecalho(self) -> None:
        linhas = [_sintetica("Classificar por", 1448, 300), _sintetica("Opções de cabeçalho", 1448, 330)]
        self.assertEqual(identificar_menu(linhas, (1426.0, 312.0)), "insuficiente")

    def test_itens_dos_dois_menus_juntos_sao_ambiguos(self) -> None:
        reais = [linha for linha in cf._menu_lines(_vista()) if linha.box_left > 1400 and linha.center_y > 270]
        colunas = [_sintetica(texto, reais[0].box_left, 280 + 4 * i) for i, texto in enumerate(["Nome", "Status", "Tipo", "Iniciador"])]
        self.assertEqual(identificar_menu([*reais, *colunas], _CLIQUE_LINHA), "ambiguo")


class FluxoDaCopiaTest(unittest.TestCase):
    def _executar(self, linhas_menu, clique=_CLIQUE_LINHA):
        vista = _vista()
        cliques: list[tuple[str, float, float]] = []
        alvo = ShotTarget(5, (1344, 300, 1919, 775), clique[0], clique[1], "consultaAcademico.jsf")
        with patch.object(cf, "refresh", return_value=vista), patch.object(cf, "_locate_list", return_value=alvo), patch.object(
            cf, "click_target", side_effect=lambda _v, t, button="left": cliques.append((button, t.shot_x, t.shot_y))
        ), patch.object(cf, "click_shot", side_effect=lambda _v, x, y: cliques.append(("left", x, y))), patch.object(
            cf, "_pause"
        ), patch.object(cf, "_menu_lines", return_value=linhas_menu):
            erro = None
            try:
                cf.copy_request_bash(None, _ACADEMICO, RunLog(), None)
            except RuntimeError as exc:
                erro = str(exc)
        return cliques, erro

    def test_menu_real_abre_copia_e_so_para_no_submenu_ausente(self) -> None:
        cliques, erro = self._executar(cf._menu_lines(_vista()))
        self.assertEqual([item[0] for item in cliques], ["right", "left"])  # linha, depois a seta de Cópia
        self.assertEqual(erro, "submenu bash ausente")  # o submenu não existe na fixture

    def test_menu_do_cabecalho_nao_clica_em_copia(self) -> None:
        cliques, erro = self._executar(_menu_cabecalho(), clique=(1426.0, 312.0))
        self.assertEqual(erro, "clique no cabecalho nome")
        self.assertEqual([item[0] for item in cliques], ["right"])

    def test_copia_ausente_recusa_sem_clicar_de_novo(self) -> None:
        linhas = [linha for linha in cf._menu_lines(_vista()) if normalize_text(linha.text) != "cepia"]
        cliques, erro = self._executar(linhas)
        self.assertEqual(erro, "menu copia ausente")
        self.assertEqual([item[0] for item in cliques], ["right"])

    def test_copia_ambigua_recusa_sem_clicar_de_novo(self) -> None:
        linhas = cf._menu_lines(_vista())
        copia = next(linha for linha in linhas if normalize_text(linha.text) == "cepia")
        outra = replace(copia, center_y=copia.center_y + 120, box_top=copia.box_top + 120, box_bottom=copia.box_bottom + 120)
        cliques, erro = self._executar([*linhas, outra])
        self.assertEqual(erro, "menu copia ambigua")
        self.assertEqual([item[0] for item in cliques], ["right"])

    def test_menu_longe_do_clique_nao_abre_copia(self) -> None:
        cliques, erro = self._executar(cf._menu_lines(_vista()), clique=(700.0, 600.0))
        self.assertEqual(erro, "menu da requisicao ambiguo")
        self.assertEqual([item[0] for item in cliques], ["right"])


class EsperaDoSubmenuTest(unittest.TestCase):
    """O submenu de "Cópia" pode aparecer depois da primeira leitura (visto em 14/11/2026)."""

    def _copiar(self, leituras):
        from unittest.mock import patch

        from canvas_remote import collect_flow as cf
        from canvas_remote.canvas_actions import RunLog, ShotTarget
        from remoteapp_ocr import OcrLine

        def linha(texto, x0, y0, x1):
            return OcrLine(texto, (x0 + x1) / 2, y0 + 6, x1 - x0, 13, x0, y0, x1, y0 + 13)

        menu = [
            linha("Limpar cache do navegador", 1462, 381, 1632),
            linha("Limpar cookies do navegador", 1462, 413, 1646),
            linha("Cepia", 1462, 461, 1496),
            linha("Bloquear solicitacoes", 1462, 509, 1590),
            linha("Classificar por", 1462, 621, 1547),
        ]
        submenu = [linha("Copiar como", 1088, 301, 1166), linha("cURL", 1186, 301, 1216), linha("bash", 1260, 301, 1288)]
        telas = [menu] + [menu + submenu if aberto else menu for aberto in leituras]
        lidas = {"n": 0}

        def ler(_view):
            atual = telas[min(lidas["n"], len(telas) - 1)]
            lidas["n"] += 1
            return atual

        setas: list[tuple[float, float]] = []
        bash: list[str] = []
        area = iter(["limpo", "curl 'https://exemplo.invalid/x'"])
        spec = {"modulo": "financeiro", "needles": ()}
        with patch.object(cf, "refresh", return_value=object()), patch.object(cf, "_pause"), patch.object(
            cf, "_locate_list", return_value=ShotTarget(1, (0, 0, 10, 10), 1439.0, 338.0, "x")
        ), patch.object(cf, "click_target"), patch.object(cf, "_menu_lines", side_effect=ler), patch.object(
            cf, "_exigir_menu_da_requisicao"
        ), patch.object(cf, "click_shot", side_effect=lambda _v, x, y: setas.append((x, y))), patch.object(
            cf, "_click_bash", side_effect=lambda _v, alvo: bash.append(alvo.text)
        ), patch.object(cf, "clear_clipboard"), patch.object(
            cf, "read_clipboard", side_effect=lambda: next(area)
        ), patch.object(cf, "validate_curl", return_value={"modulo": "financeiro", "autenticado": "sim"}):
            try:
                item = cf.copy_request_bash(None, spec, RunLog(), None)
                motivo = ""
            except RuntimeError as exc:
                item, motivo = None, str(exc)
        return item, motivo, setas, bash, lidas["n"]

    def test_submenu_atrasado_e_esperado_sem_novo_clique_em_copia(self) -> None:
        item, motivo, setas, bash, _lidas = self._copiar([False, False, True])
        self.assertEqual(motivo, "")
        self.assertEqual(item["autenticado"], "sim")
        self.assertEqual(len(setas), 1)  # "Cópia" aberta uma vez
        self.assertEqual(bash, ["bash"])

    def test_submenu_imediato_le_uma_vez(self) -> None:
        _item, motivo, setas, bash, lidas = self._copiar([True])
        self.assertEqual((motivo, len(setas), bash), ("", 1, ["bash"]))
        self.assertEqual(lidas, 2)  # menu + uma leitura do submenu

    def test_submenu_que_nunca_aparece_para_sem_novo_clique(self) -> None:
        from canvas_remote import collect_flow as cf

        item, motivo, setas, bash, lidas = self._copiar([False] * 20)
        self.assertIsNone(item)
        self.assertEqual(motivo, "submenu bash ausente")
        self.assertEqual(len(setas), 1)
        self.assertEqual(bash, [])
        self.assertEqual(lidas, 1 + cf._LEITURAS_SUBMENU)

if __name__ == "__main__":
    unittest.main()
