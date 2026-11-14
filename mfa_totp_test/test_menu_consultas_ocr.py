"""Clique nos rótulos "Consultas" e "Consulta Acadêmica" com o Tesseract real.

As fixtures são recortes sanitizados do menu do canvas Linux, com a linha OCR
fundida ao painel central ("Consultas 1. Jurid"). O ponto de clique sai do OCR
da fixture; nenhum ponto pronto é injetado.

`menu_consultas_recolhido.png`: recorte do menu observado antes do clique, com a
faixa x 330-422 (texto do painel central, que não depende do menu) tomada da
captura posterior. `menu_consultas_expandido.png`: captura posterior, com
"Consultas" expandido e selecionado.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

from canvas_remote import collect_flow as cf
from canvas_remote.canvas_actions import RunLog, View, read_words
from canvas_remote.screen_nav import alvo_consultas, alvo_filho, consultas_in_group, rotulo_da_linha
from remoteapp_ocr import OcrLine

_FIXTURES = Path(__file__).resolve().parent / "canvas_remote" / "fixtures" / "menu_linux"
_LARGURA, _ALTURA = 1919, 838
_TOPO_RECORTE = 167  # linha da captura em que o recorte começa
_PADROES = {item["modulo"]: item["menu"] for item in cf._MODULES}
_ACADEMICO = cf._MODULES[0]


def _vista(nome: str) -> View:
    recorte = cv2.imread(str(_FIXTURES / nome))
    if recorte is None:
        raise FileNotFoundError(_FIXTURES / nome)
    bgr = np.zeros((_ALTURA, _LARGURA, 3), np.uint8)
    bgr[_TOPO_RECORTE:_TOPO_RECORTE + recorte.shape[0], 0:recorte.shape[1]] = recorte
    return View(None, float(_LARGURA), float(_ALTURA), _LARGURA, _ALTURA, bgr, 0, 0, capture_id=7)


def _menu(vista: View):
    box, linhas = cf._menu(vista)
    return box, linhas, read_words(vista, box, psm=6)


def _linha(texto: str, esquerda: float, direita: float, topo: float) -> OcrLine:
    base = topo + 14
    return OcrLine(texto, (esquerda + direita) / 2, (topo + base) / 2, _LARGURA, _ALTURA, esquerda, topo, direita, base)


def _palavras(linha: OcrLine, partes: list[tuple[str, float, float]]) -> list[OcrLine]:
    return [
        OcrLine(texto, (a + b) / 2, linha.center_y, _LARGURA, _ALTURA, a, linha.box_top, b, linha.box_bottom)
        for texto, a, b in partes
    ]


class ConsultasNoMenuLinuxTest(unittest.TestCase):
    def test_consultas_cai_no_rotulo_e_nao_no_centro_da_linha_fundida(self) -> None:
        vista = _vista("menu_consultas_recolhido.png")
        _box, linhas, palavras = _menu(vista)
        antigo = consultas_in_group(linhas, "academico", _PADROES, cf._CONSULTAS)
        self.assertIsNotNone(antigo)
        self.assertGreater(antigo.center_x, 200)  # o defeito: centro da linha fundida
        alvo = alvo_consultas(linhas, palavras, "academico", _PADROES, cf._CONSULTAS)
        self.assertEqual(alvo.motivo, "ok")
        x, y = alvo.ponto
        self.assertTrue(60 <= x <= 125, x)  # palavra "Consultas": x 66-117
        self.assertTrue(272 <= y <= 288, y)

    def test_filho_cai_no_rotulo_e_nao_no_centro_da_linha_fundida(self) -> None:
        vista = _vista("menu_consultas_expandido.png")
        _box, linhas, palavras = _menu(vista)
        antigo = [linha for linha in linhas if "consulta academica" in linha.normalized()]
        self.assertEqual(len(antigo), 1)
        self.assertGreater(antigo[0].center_x, 200)
        alvo = alvo_filho(linhas, palavras, "academico", _PADROES, _ACADEMICO["child"], cf._CONSULTAS)
        self.assertEqual(alvo.motivo, "ok")
        x, y = alvo.ponto
        self.assertTrue(80 <= x <= 192, x)  # "Consulta Academica": x 82-190
        self.assertTrue(318 <= y <= 336, y)

    def test_rotulo_exclui_o_texto_do_painel_central(self) -> None:
        vista = _vista("menu_consultas_recolhido.png")
        _box, linhas, palavras = _menu(vista)
        linha = next(item for item in linhas if "consultas" in item.normalized())
        self.assertTrue(any("jurid" in word.normalized() for word in palavras))
        rotulo = rotulo_da_linha(linha, palavras)
        self.assertTrue(rotulo)
        self.assertLess(max(word.box_right for word in rotulo), 200)

    def test_filho_ausente_com_consultas_recolhido(self) -> None:
        vista = _vista("menu_consultas_recolhido.png")
        _box, linhas, palavras = _menu(vista)
        alvo = alvo_filho(linhas, palavras, "academico", _PADROES, _ACADEMICO["child"], cf._CONSULTAS)
        self.assertEqual(alvo.motivo, "ausente")
        self.assertIsNone(alvo.ponto)

    def test_open_consulta_clica_no_rotulo_e_para_sem_novo_clique(self) -> None:
        vista = _vista("menu_consultas_recolhido.png")
        cliques: list[tuple[float, float]] = []
        with tempfile.TemporaryDirectory() as estado, patch.dict("os.environ", {"SIAA_STATE_DIR": estado}), patch.object(
            cf, "refresh", return_value=vista
        ), patch.object(cf, "_pause"), patch.object(cf, "_raise_if_expired"), patch.object(
            cf, "_form_matches", return_value=False
        ), patch.object(cf, "click_shot", side_effect=lambda _v, x, y: cliques.append((x, y))):
            log = RunLog()
            with self.assertRaisesRegex(RuntimeError, "item de consulta ausente"):
                cf.open_consulta(None, _ACADEMICO, log)
            gravados = sorted((Path(estado) / "diagnostics").glob("menu-captura-7-item-de-consulta-ausente.png"))
            self.assertEqual(len(gravados), 1)
            recorte = cv2.imread(str(gravados[0]))
            self.assertIsNotNone(recorte)
            self.assertEqual(recorte.shape[1], int(_LARGURA * 0.22))
        self.assertEqual(len(cliques), 1)  # só "Consultas", uma vez
        self.assertTrue(60 <= cliques[0][0] <= 125, cliques[0])
        self.assertTrue(any(nota.startswith("recorte gravado") for nota in log.diagnostics))

    def test_falha_ao_gravar_nao_troca_o_motivo_da_parada(self) -> None:
        vista = _vista("menu_consultas_recolhido.png")
        with tempfile.TemporaryDirectory() as estado:
            arquivo = Path(estado) / "ocupado"
            arquivo.write_text("x")  # diagnostics não pode ser criado sob um arquivo
            with patch.dict("os.environ", {"SIAA_STATE_DIR": str(arquivo)}):
                log = RunLog()
                with self.assertRaisesRegex(RuntimeError, "item de consulta ausente"):
                    cf._parar_menu(vista, log, _ACADEMICO, "item de consulta ausente")
        self.assertTrue(any(nota.startswith("recorte nao gravado") for nota in log.diagnostics))


class AusenciaEAmbiguidadeTest(unittest.TestCase):
    def _grupo(self, *consultas_y: float):
        cabecalho = _linha("Academico", 20, 108, 258)
        financeiro = _linha("Financeiro", 49, 104, 411)
        linhas = [cabecalho]
        palavras = _palavras(cabecalho, [("Academico", 20, 108)])
        for topo in consultas_y:
            linha = _linha("Consultas 1. Jurid", 37, 420, topo)
            linhas.append(linha)
            palavras += _palavras(linha, [("Consultas", 66, 118), ("1.", 378, 387), ("Jurid", 393, 420)])
        linhas.append(financeiro)
        palavras += _palavras(financeiro, [("Financeiro", 49, 104)])
        return linhas, palavras

    def test_uma_correspondencia_gera_ponto_no_rotulo(self) -> None:
        linhas, palavras = self._grupo(280)
        alvo = alvo_consultas(linhas, palavras, "academico", _PADROES, cf._CONSULTAS)
        self.assertEqual(alvo.motivo, "ok")
        self.assertAlmostEqual(alvo.x, 92, delta=1)

    def test_ausente_nao_gera_ponto(self) -> None:
        linhas, palavras = self._grupo()
        alvo = alvo_consultas(linhas, palavras, "academico", _PADROES, cf._CONSULTAS)
        self.assertEqual(alvo.motivo, "ausente")
        self.assertIsNone(alvo.ponto)

    def test_ambiguo_nao_gera_ponto(self) -> None:
        linhas, palavras = self._grupo(280, 310)
        alvo = alvo_consultas(linhas, palavras, "academico", _PADROES, cf._CONSULTAS)
        self.assertEqual(alvo.motivo, "ambiguo")
        self.assertIsNone(alvo.ponto)

    def test_texto_so_no_painel_central_nao_conta(self) -> None:
        cabecalho = _linha("Academico", 20, 108, 258)
        linha = _linha("Icone 1. Consultas", 37, 420, 280)
        palavras = _palavras(cabecalho, [("Academico", 20, 108)]) + _palavras(
            linha, [("Icone", 66, 100), ("1.", 378, 387), ("Consultas", 393, 420)]
        )
        alvo = alvo_consultas([cabecalho, linha], palavras, "academico", _PADROES, cf._CONSULTAS)
        self.assertEqual(alvo.motivo, "ausente")

    def _arvore(self, itens: list[tuple[str, float, float, float]]):
        """Linhas e palavras de um menu: (texto, esquerda, direita, topo)."""
        linhas = [_linha(texto, esq, dir_, topo) for texto, esq, dir_, topo in itens]
        palavras: list[OcrLine] = []
        for linha, (texto, esq, dir_, _topo) in zip(linhas, itens):
            palavras += _palavras(linha, [(texto, esq, dir_)])
        return linhas, palavras

    def test_filho_com_consultas_ilegivel_fica_no_grupo(self) -> None:
        linhas, palavras = self._arvore(
            [
                ("Academico", 49, 108, 258),
                ("Consulta Academica", 82, 190, 320),
                ("Administrativo", 49, 124, 377),
            ]
        )
        pai = alvo_consultas(linhas, palavras, "academico", _PADROES, cf._CONSULTAS)
        self.assertEqual(pai.motivo, "ausente")
        filho = alvo_filho(linhas, palavras, "academico", _PADROES, _ACADEMICO["child"], cf._CONSULTAS)
        self.assertEqual(filho.motivo, "ok")
        self.assertTrue(82 <= filho.x <= 190)

    def test_filho_fora_do_grupo_nao_conta_mesmo_sendo_unico(self) -> None:
        """Abaixo de "Administrativo" (mesmo nível de "Académico") já é outro grupo."""
        linhas, palavras = self._arvore(
            [
                ("Academico", 49, 108, 258),
                ("Administrativo", 49, 124, 312),
                ("Consulta Academica", 82, 190, 330),
                ("Financeiro", 49, 104, 411),
            ]
        )
        filho = alvo_filho(linhas, palavras, "academico", _PADROES, _ACADEMICO["child"], cf._CONSULTAS)
        self.assertEqual(filho.motivo, "ausente")
        self.assertIsNone(filho.ponto)

    def test_filho_sem_recuo_nao_conta(self) -> None:
        linhas, palavras = self._arvore(
            [
                ("Academico", 49, 108, 258),
                ("Consulta Academica", 49, 190, 320),
            ]
        )
        filho = alvo_filho(linhas, palavras, "academico", _PADROES, _ACADEMICO["child"], cf._CONSULTAS)
        self.assertEqual(filho.motivo, "ausente")

    def test_sem_cabecalho_do_modulo_nao_ha_grupo(self) -> None:
        linhas, palavras = self._arvore([("Consulta Academica", 82, 190, 320)])
        filho = alvo_filho(linhas, palavras, "academico", _PADROES, _ACADEMICO["child"], cf._CONSULTAS)
        self.assertEqual(filho.motivo, "ausente")

    def test_expandido_com_consultas_ilegivel_mantem_o_filho_no_grupo(self) -> None:
        """Fixture real: "Consultas" selecionado é lido como "consuttas"."""
        vista = _vista("menu_consultas_expandido.png")
        _box, linhas, palavras = _menu(vista)
        pai = alvo_consultas(linhas, palavras, "academico", _PADROES, cf._CONSULTAS)
        self.assertEqual(pai.motivo, "ausente")
        filho = alvo_filho(linhas, palavras, "academico", _PADROES, _ACADEMICO["child"], cf._CONSULTAS)
        self.assertEqual(filho.motivo, "ok")
        self.assertTrue(80 <= filho.x <= 192, filho.x)

    def test_open_consulta_nao_clica_quando_ambiguo(self) -> None:
        linhas, palavras = self._grupo(280, 310)
        vista = _vista("menu_consultas_recolhido.png")
        cliques: list[tuple[float, float]] = []
        with tempfile.TemporaryDirectory() as estado, patch.dict("os.environ", {"SIAA_STATE_DIR": estado}), patch.object(
            cf, "refresh", return_value=vista
        ), patch.object(cf, "_pause"), patch.object(cf, "_raise_if_expired"), patch.object(
            cf, "_form_matches", return_value=False
        ), patch.object(cf, "_menu", return_value=((0, 167, 422, 770), linhas)), patch.object(
            cf, "read_words", return_value=palavras
        ), patch.object(cf, "click_shot", side_effect=lambda _v, x, y: cliques.append((x, y))), patch.object(
            cf, "click_line", side_effect=lambda *_a, **_k: cliques.append((0, 0))
        ):
            log = RunLog()
            with self.assertRaisesRegex(RuntimeError, "item de consulta ambiguo"):
                cf.open_consulta(None, _ACADEMICO, log)
            self.assertTrue(list((Path(estado) / "diagnostics").glob("menu-captura-7-item-de-consulta-ambiguo.png")))
        self.assertEqual(cliques, [])


if __name__ == "__main__":
    unittest.main()
