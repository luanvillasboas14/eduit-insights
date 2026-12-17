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
from canvas_remote.screen_nav import (  # noqa: E501
    alvo_consultas,
    alvo_filho,
    consultas_in_group,
    grupo_expandido,
    recuo_do_no,
    rotulo_da_linha,
    rotulo_do_cabecalho,
)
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
        """Fixture real: "Consultas" selecionado é lido como "consuttas" pelo psm 6.

        Desde 22/11/2026 a linha da faixa azul ("Consultas", justa às palavras) vale como
        rótulo; o filho continua restrito ao grupo."""
        vista = _vista("menu_consultas_expandido.png")
        _box, linhas, palavras = _menu(vista)
        pai = alvo_consultas(linhas, palavras, "academico", _PADROES, cf._CONSULTAS)
        self.assertEqual(pai.motivo, "ok")
        self.assertTrue(60 <= pai.x <= 125, pai.x)
        filho = alvo_filho(linhas, palavras, "academico", _PADROES, _ACADEMICO["child"], cf._CONSULTAS)
        self.assertEqual(filho.motivo, "ok")
        self.assertTrue(80 <= filho.x <= 192, filho.x)

class ModuloSelecionadoTest(unittest.TestCase):
    """Captura real de 14/11/2026: "Financeiro" expandido e selecionado (texto claro em azul)."""

    _FINANCEIRO = cf._MODULES[1]

    def test_cabecalho_selecionado_e_lido_pela_faixa_azul(self) -> None:
        vista = _vista("menu_financeiro_selecionado.png")
        box = cf._menu_box(vista)
        achados = cf.rotulos_selecionados(vista.bgr, box, vista.shot_w, vista.shot_h)
        self.assertEqual([linha.normalized() for linha in achados], ["financeiro"])
        self.assertTrue(400 < achados[0].center_y < 420)
        self.assertTrue(achados[0].box_left < 60 < achados[0].box_right)

    def test_grupo_do_financeiro_existe_e_consultas_cai_no_proprio_grupo(self) -> None:
        vista = _vista("menu_financeiro_selecionado.png")
        _box, linhas, palavras = _menu(vista)
        self.assertIsNotNone(cf._closest(linhas, self._FINANCEIRO["menu"], 0, vista.shot_h))
        alvo = alvo_consultas(linhas, palavras, "financeiro", _PADROES, cf._CONSULTAS)
        self.assertEqual(alvo.motivo, "ok")
        self.assertTrue(425 < alvo.y < 440)
        self.assertTrue(60 < alvo.x < 120)
        filho = alvo_filho(linhas, palavras, "financeiro", _PADROES, self._FINANCEIRO["child"], cf._CONSULTAS)
        self.assertEqual(filho.motivo, "ausente")

    def test_vestibular_selecionado_antes_e_depois_do_clique(self) -> None:
        """Prova de 29/11/2026 (Inscrições): "Vestibular" selecionado ficou ilegível depois do
        clique que expandiu o grupo; a leitura invertida na faixa exata devolvia só "|"."""
        insc = cf._inscricoes.SPEC
        padroes = {item["modulo"]: item["menu"] for item in cf._MODULES}
        for nome in ("menu_vestibular_selecionado.png", "menu_vestibular_expandido_selecionado.png"):
            with self.subTest(nome=nome):
                vista = _vista(nome)
                box = cf._menu_box(vista)
                achados = cf.rotulos_selecionados(vista.bgr, box, vista.shot_w, vista.shot_h)
                self.assertEqual(len(achados), 1)
                self.assertIn("vestibular", achados[0].normalized())
                self.assertTrue(320 < achados[0].center_y < 345)
                _box, linhas, palavras = _menu(vista)
                self.assertIsNotNone(cf._closest(linhas, insc["menu"], 0, vista.shot_h))
        vista = _vista("menu_vestibular_expandido_selecionado.png")
        _box, linhas, palavras = _menu(vista)
        alvo = alvo_consultas(linhas, palavras, "inscricoes", padroes, cf._CONSULTAS)
        self.assertEqual(alvo.motivo, "ok")
        self.assertTrue(355 < alvo.y < 375)

    def test_academico_continua_com_o_proprio_grupo(self) -> None:
        vista = _vista("menu_financeiro_selecionado.png")
        _box, linhas, palavras = _menu(vista)
        alvo = alvo_consultas(linhas, palavras, "academico", _PADROES, cf._CONSULTAS)
        self.assertEqual(alvo.motivo, "ok")
        self.assertTrue(270 < alvo.y < 295)

    def test_fixtures_antigas_nao_ganham_linha_duplicada(self) -> None:
        for nome in ("menu_consultas_recolhido.png", "menu_consultas_expandido.png"):
            vista = _vista(nome)
            _box, linhas, _palavras_lidas = _menu(vista)
            centros = sorted(round(linha.center_y) for linha in linhas)
            self.assertEqual(len(centros), len(set(centros)), nome)

    def test_texto_e_no_do_item_selecionado_tem_coordenadas_proprias(self) -> None:
        """Centro no texto "Financeiro" (x 50-105); borda esquerda na seta do nó, não na faixa (x 46)."""
        vista = _vista("menu_financeiro_selecionado.png")
        _box, linhas, _palavras_lidas = _menu(vista)
        financeiro = cf._closest(linhas, self._FINANCEIRO["menu"], 0, vista.shot_h)
        self.assertTrue(70 <= financeiro.center_x <= 85, financeiro.center_x)
        self.assertTrue(409 <= financeiro.center_y <= 422, financeiro.center_y)
        self.assertTrue(29 <= financeiro.box_left <= 33, financeiro.box_left)  # início do ícone
        administrativo = next(linha for linha in linhas if linha.normalized() == "administrativo")
        self.assertLessEqual(abs(financeiro.box_left - administrativo.box_left), 2)

    def test_limites_dos_dois_grupos_na_captura_real(self) -> None:
        from canvas_remote.screen_nav import _grupo_confirmado

        vista = _vista("menu_financeiro_selecionado.png")
        _box, linhas, _palavras_lidas = _menu(vista)
        topo_a, fim_a, _recuo_a = _grupo_confirmado(linhas, "academico", _PADROES)
        topo_f, fim_f, _recuo_f = _grupo_confirmado(linhas, "financeiro", _PADROES)
        self.assertTrue(255 < topo_a < 275 and 372 < fim_a < 390, (topo_a, fim_a))  # ate "Administrativo"
        self.assertTrue(405 < topo_f < 425 and 510 < fim_f < 527, (topo_f, fim_f))  # ate "Vestibular"
        self.assertTrue(grupo_expandido(linhas, "financeiro", _PADROES))
        self.assertTrue(grupo_expandido(linhas, "academico", _PADROES))

    def test_filho_do_academico_nao_serve_ao_financeiro(self) -> None:
        """"Consulta Academica" existe na captura, mas no grupo do Academico."""
        vista = _vista("menu_financeiro_selecionado.png")
        _box, linhas, palavras = _menu(vista)
        alvo = alvo_filho(linhas, palavras, "financeiro", _PADROES, _ACADEMICO["child"], cf._CONSULTAS)
        self.assertEqual(alvo.motivo, "ausente")
        proprio = alvo_filho(linhas, palavras, "academico", _PADROES, _ACADEMICO["child"], cf._CONSULTAS)
        self.assertEqual(proprio.motivo, "ok")
        self.assertTrue(310 < proprio.y < 340)

class CabecalhoEHierarquiaTest(unittest.TestCase):
    _FINANCEIRO = cf._MODULES[1]

    def _arvore(self, itens):
        linhas = [_linha(texto, esq, dir_, topo) for texto, esq, dir_, topo in itens]
        palavras: list[OcrLine] = []
        for linha, (texto, esq, dir_, _topo) in zip(linhas, itens):
            palavras += _palavras(linha, [(texto, esq, dir_)])
        return linhas, palavras

    _RECOLHIDO = [
        ("Academico", 21, 108, 258),
        ("Consultas", 37, 118, 278),
        ("Administrativo", 21, 124, 377),
        ("Financeiro", 21, 104, 411),
        ("Vestibular", 21, 102, 429),
    ]
    _EXPANDIDO = [
        ("Academico", 21, 108, 258),
        ("Consultas", 37, 118, 278),
        ("Administrativo", 21, 124, 377),
        ("Financeiro", 21, 104, 411),
        ("Consultas", 37, 118, 428),
        ("Relatorios", 37, 118, 445),
        ("Vestibular", 21, 102, 513),
    ]
    _ABERTO = _EXPANDIDO[:5] + [("Consulta Alunos - Caf", 63, 190, 445), ("Relatorios", 37, 118, 462), ("Vestibular", 21, 102, 513)]

    def test_grupo_recolhido_e_expandido(self) -> None:
        recolhido, _p = self._arvore(self._RECOLHIDO)
        expandido, _p = self._arvore(self._EXPANDIDO)
        self.assertFalse(grupo_expandido(recolhido, "financeiro", _PADROES))
        self.assertTrue(grupo_expandido(expandido, "financeiro", _PADROES))
        self.assertTrue(grupo_expandido(recolhido, "academico", _PADROES))

    def test_rotulo_depois_da_seta_e_do_icone(self) -> None:
        """Linha baixa (9 px): a seta e uma palavra vazia e o icone abre a lacuna antes do rotulo."""
        linha = OcrLine("Consultas", 77.5, 432.5, 81, 9, 37, 428, 118, 437)
        palavras = [
            OcrLine("", 39, 433.5, 4, 7, 37, 430, 41, 437),
            OcrLine("Consultas", 92, 432.5, 52, 9, 66, 428, 118, 437),
        ]
        self.assertEqual([word.text for word in rotulo_da_linha(linha, palavras)], ["Consultas"])

    def test_texto_distante_depois_da_seta_nao_vira_rotulo(self) -> None:
        linha = OcrLine("Consultas", 200, 432.5, 380, 9, 37, 428, 420, 437)
        palavras = [
            OcrLine("", 39, 433.5, 4, 7, 37, 430, 41, 437),
            OcrLine("Consultas", 395, 432.5, 50, 9, 370, 428, 420, 437),
        ]
        self.assertEqual(rotulo_da_linha(linha, palavras), [])

class CabecalhoSelecionadoLidoPeloPsm6Test(unittest.TestCase):
    """Recorte real da parada de 15/11/2026: "Academico" recem-clicado, expandido e selecionado.

    O psm 6 leu o cabecalho com a caixa so do texto (x=36); o no comeca na seta (x=19).
    """

    _NOME = "menu_academico_selecionado.png"

    def test_cabecalho_fica_com_a_borda_do_no_e_o_centro_do_texto(self) -> None:
        vista = _vista(self._NOME)
        _box, linhas, _palavras_lidas = _menu(vista)
        cabecalhos = [linha for linha in linhas if linha.normalized() == "academico"]
        self.assertEqual(len(cabecalhos), 1)  # sem linha duplicada
        self.assertTrue(29 <= cabecalhos[0].box_left <= 33, cabecalhos[0].box_left)  # início do ícone
        self.assertTrue(60 <= cabecalhos[0].center_x <= 85, cabecalhos[0].center_x)
        administrativo = next(linha for linha in linhas if linha.normalized() == "administrativo")
        self.assertLessEqual(abs(cabecalhos[0].box_left - administrativo.box_left), 2)

    def test_grupo_vai_ate_administrativo_e_esta_expandido(self) -> None:
        from canvas_remote.screen_nav import _grupo_confirmado

        vista = _vista(self._NOME)
        _box, linhas, _palavras_lidas = _menu(vista)
        topo, fim, _recuo = _grupo_confirmado(linhas, "academico", _PADROES)
        self.assertTrue(255 < topo < 275 and 308 < fim < 325, (topo, fim))
        self.assertTrue(grupo_expandido(linhas, "academico", _PADROES))
        self.assertFalse(grupo_expandido(linhas, "financeiro", _PADROES))  # recolhido nesta captura

    def test_consultas_do_academico_e_o_alvo_e_o_filho_ainda_nao_existe(self) -> None:
        vista = _vista(self._NOME)
        _box, linhas, palavras = _menu(vista)
        alvo = alvo_consultas(linhas, palavras, "academico", _PADROES, cf._CONSULTAS)
        self.assertEqual(alvo.motivo, "ok")
        self.assertTrue(60 <= alvo.x <= 125 and 270 <= alvo.y <= 292, alvo.ponto)
        filho = alvo_filho(linhas, palavras, "academico", _PADROES, _ACADEMICO["child"], cf._CONSULTAS)
        self.assertEqual(filho.motivo, "ausente")
        outro = alvo_consultas(linhas, palavras, "financeiro", _PADROES, cf._CONSULTAS)
        self.assertEqual(outro.motivo, "ausente")  # "Consultas" do Academico nao serve ao Financeiro

_FINANCEIRO = cf._MODULES[1]
_CAB_SELECIONADO = "menu_academico_selecionado.png"            # 1: "Academico" clicado e selecionado
_CONSULTAS_SELECIONADO = "menu_consultas_selecionado_filho_visivel.png"  # 2: "Consultas" selecionado, filho visivel
_FIN_SELECIONADO = "menu_financeiro_selecionado.png"            # "Financeiro" clicado e selecionado


def _nivel(linhas, texto: str) -> float:
    achadas = [linha for linha in linhas if texto in linha.normalized()]
    assert len(achadas) == 1, (texto, [linha.normalized() for linha in linhas])
    return achadas[0].box_left


class HierarquiaPelosPixelsTest(unittest.TestCase):
    """O recuo de cada item vem do inicio do icone nos pixels, igual para todas as linhas."""

    def test_niveis_iguais_com_e_sem_selecao_nos_tres_recortes(self) -> None:
        for nome in (_CAB_SELECIONADO, _CONSULTAS_SELECIONADO, _FIN_SELECIONADO):
            _box, linhas, _p = _menu(_vista(nome))
            for modulo in ("academico", "administrativo", "central atendimento", "financeiro", "vestibular"):
                self.assertAlmostEqual(_nivel(linhas, modulo), 31, delta=2, msg=(nome, modulo))

    def test_filhos_e_netos_ficam_um_e_dois_niveis_adentro(self) -> None:
        _box, linhas, _p = _menu(_vista(_CONSULTAS_SELECIONADO))
        consultas = [linha for linha in linhas if 270 < linha.center_y < 292]
        # "Consultas" selecionado: a leitura errada do psm 6 ("consuttas") e a leitura da faixa
        # azul são da mesma linha da árvore e têm o mesmo recuo.
        self.assertIn("consultas", [linha.normalized() for linha in consultas])
        for linha in consultas:
            self.assertAlmostEqual(linha.box_left, 47, delta=2, msg=linha.normalized())
        self.assertAlmostEqual(_nivel(linhas, "relatorios"), 47, delta=2)
        self.assertAlmostEqual(_nivel(linhas, "consulta academica"), 63, delta=2)  # folha, sem seta
        _box, linhas, _p = _menu(_vista(_CAB_SELECIONADO))
        self.assertAlmostEqual(_nivel(linhas, "consultas"), 47, delta=2)

    def test_linhas_que_nao_sao_itens_nao_entram(self) -> None:
        for nome in (_CAB_SELECIONADO, _CONSULTAS_SELECIONADO, _FIN_SELECIONADO):
            _box, linhas, _p = _menu(_vista(nome))
            textos = [linha.normalized() for linha in linhas]
            self.assertFalse([t for t in textos if t in ("acesso", "ambien", "compra", "regime")], (nome, textos))
            self.assertTrue(all(linha.box_left < 140 for linha in linhas), nome)

    def test_recuo_nao_depende_da_caixa_lida(self) -> None:
        """A mesma linha com a caixa comecando na seta, no icone ou no texto da o mesmo recuo."""
        vista = _vista(_CONSULTAS_SELECIONADO)
        for esquerda in (19, 31, 36, 49):
            linha = OcrLine("Academico", 80, 265, 60, 13, esquerda, 259, 108, 272)
            self.assertAlmostEqual(recuo_do_no(vista.bgr, linha, 10, 134), 31, delta=2, msg=esquerda)

    def test_texto_longe_do_no_e_linha_sem_tinta_nao_tem_recuo(self) -> None:
        vista = _vista(_CONSULTAS_SELECIONADO)
        painel = OcrLine("Acesso", 397, 381, 40, 9, 377, 377, 417, 386)  # mesma altura de "Administrativo"
        self.assertIsNone(recuo_do_no(vista.bgr, painel, 10, 134))
        vazio = OcrLine("x", 60, 600, 40, 9, 40, 596, 80, 605)
        self.assertIsNone(recuo_do_no(vista.bgr, vazio, 10, 134))


class RotuloDoCabecalhoTest(unittest.TestCase):
    def test_linha_fundida_da_o_centro_da_palavra_do_modulo(self) -> None:
        linha = OcrLine("Financeiro Acesso", 219, 413, 396, 13, 31, 407, 417, 420)
        palavras = [
            OcrLine("Financeiro", 76.5, 413, 55, 13, 49, 407, 104, 420),
            OcrLine("Acesso", 397, 413, 40, 13, 377, 407, 417, 420),
        ]
        alvo = rotulo_do_cabecalho(linha, palavras, _FINANCEIRO["menu"])
        self.assertAlmostEqual(alvo.center_x, 76.5)

    def test_item_selecionado_sem_palavras_usa_a_propria_linha(self) -> None:
        linha = OcrLine("Financeiro", 77.5, 415.5, 55, 9, 31, 411, 105, 420)
        self.assertIs(rotulo_do_cabecalho(linha, [], _FINANCEIRO["menu"]), linha)

    def test_linha_fundida_sem_a_palavra_do_modulo_nao_da_ponto(self) -> None:
        linha = OcrLine("Financeiro Acesso", 219, 413, 396, 13, 31, 407, 417, 420)
        self.assertIsNone(rotulo_do_cabecalho(linha, [], _FINANCEIRO["menu"]))
        so_painel = [OcrLine("Acesso", 397, 413, 40, 13, 377, 407, 417, 420)]
        self.assertIsNone(rotulo_do_cabecalho(linha, so_painel, _FINANCEIRO["menu"]))

if __name__ == "__main__":
    unittest.main()
