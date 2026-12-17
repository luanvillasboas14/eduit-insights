"""Árvore estrutural do menu (menu_arvore) e abertura da consulta (collect_flow.open_consulta).

Incidente rn-f8180c08 (16/12/2026): Financeiro aberto pelo clique no cabeçalho, mas o psm 6 da
caixa do menu (que incluía o painel central) não devolveu a linha "Consultas" do Financeiro, e a
abertura parou com "item de consulta ausente". A captura dessa parada, sem o painel, é a fixture
``menu_rn_f8180c08_financeiro_aberto_consultas_recolhido.png``.

Três grupos de testes:
- ``Sintetico*``: árvore desenhada (seta, ícone, bloco de texto) e OCR por linha injetado. Cobrem
  combinações de grupos e as condições de espera/parada sem depender do Tesseract.
- ``CapturasReais*``: fixtures sanitizadas do executor Linux com o Tesseract real.
- ``Abertura*``: ``open_consulta`` com capturas reais em sequência, cliques registrados.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

from canvas_remote import collect_flow as cf
from canvas_remote import menu_arvore as ma
from canvas_remote.canvas_actions import RunLog, View

_FIXTURES = Path(__file__).resolve().parent / "canvas_remote" / "fixtures" / "menu_linux"
_LARGURA, _ALTURA = 1919, 838
_TOPO = 167
_PADROES = {item["modulo"]: item["menu"] for item in cf._MODULES}
_SPEC = {item["modulo"]: item for item in cf._MODULES}
_SPEC["inscricoes"] = cf._inscricoes.SPEC
_PADROES["inscricoes"] = cf._inscricoes.SPEC["menu"]
_REGIAO = (10, _TOPO, 322, 770)

_INCIDENTE_RECOLHIDO = "menu_rn_f8180c08_financeiro_recolhido.png"
_INCIDENTE_PARADA = "menu_rn_f8180c08_financeiro_aberto_consultas_recolhido.png"
_AMBOS_ABERTOS = "menu_ambos_abertos_filho_financeiro_selecionado.png"
_AMBOS_RECOLHIDOS = "menu_ambos_recolhidos.png"
_ACAD_FECHADO_FIN_ABERTO = "menu_academico_recolhido_financeiro_aberto.png"
_CONSULTAS_SELECIONADO = "menu_consultas_selecionado_ilegivel.png"


def _decidir(arv, modulo: str):
    return ma.decidir(arv, modulo, _PADROES, _SPEC[modulo]["child"], cf._CONSULTAS)


# --- árvore sintética ------------------------------------------------------------------------

_PASSO_LINHA = 17
_ALTURA_LINHA = 15


def _desenhar(linhas, *, y0: int = 260, painel: bool = False, bgr=None):
    """linhas: (nivel, seta, selecionado) com seta em {"aberta", "fechada", None}.
    Devolve (bgr, centros_y). Título "Menu" (sem ícone) acima da primeira linha."""
    if bgr is None:
        bgr = np.full((_ALTURA, _LARGURA, 3), 255, np.uint8)
    bgr[y0 - 40:y0 - 31, 14:45] = 40  # título: tinta sem ícone (não é item)
    centros = []
    for i, (nivel, seta, selecionado, *_rotulo) in enumerate(linhas):
        topo = y0 + i * _PASSO_LINHA
        cy = topo + _ALTURA_LINHA // 2
        icone = 31 + 16 * nivel
        if seta == "aberta":
            bgr[cy - 2:cy + 2, icone - 12:icone - 5] = 60
        elif seta == "fechada":
            bgr[cy - 3:cy + 4, icone - 10:icone - 6] = 60
        bgr[topo:topo + 14, icone:icone + 14] = (40, 170, 210)
        if selecionado:
            bgr[topo:topo + _ALTURA_LINHA, icone + 14:icone + 100] = (200, 120, 30)
        else:
            bgr[cy - 4:cy + 5, icone + 18:icone + 90] = 50  # bloco de texto
        centros.append(float(cy))
    if painel:
        bgr[_TOPO:770, 324:325] = 150  # borda do painel do menu
        for y in range(_TOPO + 20, 760, 23):  # texto do painel central
            bgr[y:y + 10, 332:415] = 30
    return bgr, centros


def _ler_falso(centros, rotulos):
    """OCR por linha: o rótulo da linha cujo centro coincide; None = ilegível."""

    def ler(_bgr, item, _x_fim, _w, _h, _conhecidos=()):
        i = min(range(len(centros)), key=lambda k: abs(centros[k] - item.cy))
        texto = rotulos[i]
        if texto is None:
            return None, None
        return texto, (item.texto_x0 + 30.0, item.cy)

    return ler


def _arvore_sintetica(linhas_rotulos, **kw):
    linhas = [(n, s, sel) for n, s, sel, _r in linhas_rotulos]
    rotulos = [r for *_x, r in linhas_rotulos]
    bgr, centros = _desenhar(linhas, **kw)
    return ma.arvore(bgr, _REGIAO, shot_w=_LARGURA, shot_h=_ALTURA, ler=_ler_falso(centros, rotulos)), centros


# Blocos reutilizáveis: (nivel, seta, selecionado, rotulo)
def _academico(aberto: bool, consultas_aberto: bool = True, filho_sel: bool = False):
    if not aberto:
        return [(0, "fechada", False, "academico")]
    linhas = [(0, "aberta", False, "academico")]
    if consultas_aberto:
        linhas += [(1, "aberta", False, "consultas"),
                   (2, None, False, "acesso ao novo portal do aluno"),
                   (2, None, filho_sel, "consulta academica"),
                   (2, None, False, "consulta envio de dados")]
    else:
        linhas += [(1, "fechada", False, "consultas")]
    return linhas + [(1, "fechada", False, "relatorios")]


def _financeiro(aberto: bool, consultas_aberto: bool = False, filho_sel: bool = False):
    if not aberto:
        return [(0, "fechada", False, "financeiro")]
    linhas = [(0, "aberta", False, "financeiro")]
    if consultas_aberto:
        linhas += [(1, "aberta", False, "consultas"),
                   (2, None, filho_sel, "consulta alunos - caf"),
                   (2, None, False, "consulta titulos")]
    else:
        linhas += [(1, "fechada", False, "consultas")]
    return linhas + [(1, "fechada", False, "relatorios"), (1, "fechada", False, "rotinas eventuais")]


_MEIO = [(0, "fechada", False, "administrativo"), (0, "fechada", False, "central atendimento ao aluno")]
_FIM = [(0, "fechada", False, "vestibular")]


def _menu(acad, fin):
    return acad + _MEIO + fin + _FIM


def _y_de(arv, rotulo: str, nivel: int | None = None, pai_rotulo: str | None = None) -> float:
    for item in arv.itens:
        if item.texto == rotulo and (nivel is None or item.nivel == nivel):
            if pai_rotulo is None or (item.pai is not None and arv.itens[item.pai].texto == pai_rotulo):
                return item.cy
    raise AssertionError(f"{rotulo} ausente")


class SinteticoEstruturaTest(unittest.TestCase):
    def test_niveis_pais_e_estados_pela_estrutura(self) -> None:
        arv, _c = _arvore_sintetica(_menu(_academico(True), _financeiro(True)))
        self.assertIsNone(arv.incerta)
        rotulos = [(i.nivel, i.texto) for i in arv.itens]
        self.assertEqual(rotulos[0], (0, "academico"))
        self.assertEqual(rotulos[1], (1, "consultas"))
        self.assertEqual(rotulos[3], (2, "consulta academica"))
        # Cada "Consultas" pertence ao próprio cabeçalho.
        consultas = [i for i, item in enumerate(arv.itens) if item.texto == "consultas"]
        self.assertEqual([arv.itens[arv.itens[i].pai].texto for i in consultas], ["academico", "financeiro"])
        self.assertEqual(arv.estado(0), "aberto")
        self.assertEqual(arv.estado(consultas[1]), "fechado")
        self.assertEqual(arv.estado(3), "folha")

    def test_titulo_sem_icone_nao_e_item(self) -> None:
        arv, _c = _arvore_sintetica(_menu(_academico(False), _financeiro(False)))
        self.assertEqual(len(arv.itens), 5)
        self.assertEqual({i.nivel for i in arv.itens}, {0})

    def test_painel_central_nao_entra_na_arvore(self) -> None:
        linhas = _menu(_academico(True), _financeiro(True))
        sem, _c = _arvore_sintetica(linhas)
        com, _c = _arvore_sintetica(linhas, painel=True)
        self.assertEqual([(i.nivel, i.texto, i.topo) for i in sem.itens], [(i.nivel, i.texto, i.topo) for i in com.itens])

    def test_fim_da_arvore_e_a_borda_medida(self) -> None:
        bgr, _c = _desenhar(_menu(_academico(True), _financeiro(True)), painel=True)
        vista = View(None, float(_LARGURA), float(_ALTURA), _LARGURA, _ALTURA, bgr, 0, 0, capture_id=1)
        self.assertEqual(cf._regiao_da_arvore(vista)[2], 324)
        bgr2, _c = _desenhar(_menu(_academico(True), _financeiro(True)))
        vista2 = View(None, float(_LARGURA), float(_ALTURA), _LARGURA, _ALTURA, bgr2, 0, 0, capture_id=2)
        self.assertEqual(cf._regiao_da_arvore(vista2)[2], int(_LARGURA * 0.168))  # sem borda visível

    def test_seta_aberta_e_fechada_pela_forma(self) -> None:
        arv, _c = _arvore_sintetica(_menu(_academico(True), _financeiro(False)))
        self.assertEqual(arv.itens[0].seta, "aberta")
        fin = next(i for i in arv.itens if i.texto == "financeiro")
        self.assertEqual(fin.seta, "fechada")
        self.assertIsNone(next(i for i in arv.itens if i.texto == "consulta academica").seta)


class SinteticoCombinacoesTest(unittest.TestCase):
    def test_academico_aberto_financeiro_fechado(self) -> None:
        arv, _c = _arvore_sintetica(_menu(_academico(True), _financeiro(False)))
        fin = _decidir(arv, "financeiro")
        self.assertEqual(fin.acao, "abrir_cabecalho")
        self.assertEqual(fin.ponto[1], _y_de(arv, "financeiro", 0))
        aca = _decidir(arv, "academico")
        self.assertEqual(aca.acao, "clicar_filho")
        self.assertEqual(aca.ponto[1], _y_de(arv, "consulta academica"))

    def test_academico_fechado_financeiro_aberto(self) -> None:
        arv, _c = _arvore_sintetica(_menu(_academico(False), _financeiro(True, consultas_aberto=True)))
        self.assertEqual(_decidir(arv, "academico").acao, "abrir_cabecalho")
        fin = _decidir(arv, "financeiro")
        self.assertEqual(fin.acao, "clicar_filho")
        self.assertEqual(fin.ponto[1], _y_de(arv, "consulta alunos - caf"))

    def test_ambos_abertos_cada_um_no_proprio_grupo(self) -> None:
        arv, _c = _arvore_sintetica(_menu(_academico(True), _financeiro(True, consultas_aberto=True)))
        self.assertEqual(_decidir(arv, "academico").ponto[1], _y_de(arv, "consulta academica"))
        self.assertEqual(_decidir(arv, "financeiro").ponto[1], _y_de(arv, "consulta alunos - caf"))

    def test_ambos_fechados(self) -> None:
        arv, _c = _arvore_sintetica(_menu(_academico(False), _financeiro(False)))
        for modulo in ("academico", "financeiro"):
            with self.subTest(modulo=modulo):
                d = _decidir(arv, modulo)
                self.assertEqual(d.acao, "abrir_cabecalho")
                self.assertEqual(d.ponto[1], _y_de(arv, modulo, 0))

    def test_dois_consultas_visiveis_o_do_financeiro_e_o_alvo(self) -> None:
        """Forma do incidente: Acadêmico com Consultas aberto, Financeiro aberto com Consultas recolhido."""
        arv, _c = _arvore_sintetica(_menu(_academico(True), _financeiro(True)))
        d = _decidir(arv, "financeiro")
        self.assertEqual(d.acao, "abrir_consultas")
        self.assertEqual(d.ponto[1], _y_de(arv, "consultas", 1, "financeiro"))
        self.assertNotEqual(d.ponto[1], _y_de(arv, "consultas", 1, "academico"))

    def test_consultas_aberto_e_fechado(self) -> None:
        fechado, _c = _arvore_sintetica(_menu(_academico(True, consultas_aberto=False), _financeiro(False)))
        d = _decidir(fechado, "academico")
        self.assertEqual((d.acao, d.ponto[1]), ("abrir_consultas", _y_de(fechado, "consultas", 1, "academico")))
        aberto, _c = _arvore_sintetica(_menu(_academico(True, consultas_aberto=True), _financeiro(False)))
        self.assertEqual(_decidir(aberto, "academico").acao, "clicar_filho")

    def test_item_de_consulta_ja_visivel_e_selecionado(self) -> None:
        arv, _c = _arvore_sintetica(_menu(_academico(True, filho_sel=True), _financeiro(False)))
        filho = next(i for i in arv.itens if i.texto == "consulta academica")
        self.assertTrue(filho.selecionado)
        d = _decidir(arv, "academico")
        self.assertEqual((d.acao, d.ponto[1]), ("clicar_filho", filho.cy))

    def test_ponto_de_clique_fica_na_faixa_da_linha_e_depois_do_icone(self) -> None:
        arv, _c = _arvore_sintetica(_menu(_academico(True), _financeiro(True)))
        d = _decidir(arv, "financeiro")
        alvo = next(i for i in arv.itens if i.cy == d.ponto[1])
        self.assertTrue(alvo.topo <= d.ponto[1] <= alvo.base)
        self.assertGreater(d.ponto[0], alvo.no_x + 14)


class SinteticoEsperaEParadaTest(unittest.TestCase):
    def _com_rotulo(self, linhas, alvo: str, novo):
        return [(n, s, sel, novo if r == alvo else r) for n, s, sel, r in linhas]

    def test_cabecalho_ilegivel_espera(self) -> None:
        linhas = self._com_rotulo(_menu(_academico(True), _financeiro(False)), "financeiro", None)
        arv, _c = _arvore_sintetica(linhas)
        self.assertEqual(_decidir(arv, "financeiro").acao, "aguardar")

    def test_cabecalho_parcialmente_ilegivel_desconhecido_espera(self) -> None:
        linhas = self._com_rotulo(_menu(_academico(True), _financeiro(False)), "financeiro", "inense ro")
        arv, _c = _arvore_sintetica(linhas)
        d = _decidir(arv, "financeiro")
        self.assertEqual((d.acao, d.motivo), ("aguardar", "cabecalho do modulo ilegivel"))

    def test_cabecalho_com_uma_letra_trocada_e_reconhecido(self) -> None:
        linhas = self._com_rotulo(_menu(_academico(False), _financeiro(False)), "academico", "acadeemico")
        arv, _c = _arvore_sintetica(linhas)
        self.assertEqual(_decidir(arv, "academico").acao, "abrir_cabecalho")
        # e não vira o cabeçalho de outro módulo
        self.assertEqual(_decidir(arv, "financeiro").ponto[1], _y_de(arv, "financeiro", 0))

    def test_consultas_ilegivel_no_grupo_espera(self) -> None:
        linhas = _menu(_academico(True), _financeiro(True))
        i = next(k for k, l in enumerate(linhas) if l[3] == "financeiro") + 1
        linhas[i] = (1, "fechada", False, "eons alot")
        arv, _c = _arvore_sintetica(linhas)
        d = _decidir(arv, "financeiro")
        self.assertEqual((d.acao, d.motivo), ("aguardar", "consultas ilegivel no grupo"))

    def test_seta_aberta_sem_filhos_e_transicao(self) -> None:
        linhas = _menu(_academico(False), [(0, "aberta", False, "financeiro")])
        arv, _c = _arvore_sintetica(linhas)
        d = _decidir(arv, "financeiro")
        self.assertEqual((d.acao, d.motivo), ("aguardar", "cabecalho em transicao"))

    def test_seta_fechada_com_filhos_e_transicao(self) -> None:
        linhas = _menu(_academico(False), [(0, "fechada", False, "financeiro"), (1, "fechada", False, "consultas")])
        arv, _c = _arvore_sintetica(linhas)
        self.assertEqual(_decidir(arv, "financeiro").motivo, "cabecalho em transicao")

    def test_consultas_em_transicao(self) -> None:
        fin = [(0, "aberta", False, "financeiro"), (1, "aberta", False, "consultas"), (1, "fechada", False, "relatorios")]
        arv, _c = _arvore_sintetica(_menu(_academico(False), fin))
        self.assertEqual(_decidir(arv, "financeiro").motivo, "consultas em transicao")

    def test_linhas_coladas_tornam_a_arvore_incerta(self) -> None:
        bgr, centros = _desenhar(_menu(_academico(False), _financeiro(False)))
        bgr[int(centros[1]):int(centros[2]) + 2, 40:200] = 50  # duas linhas emendadas
        arv = ma.arvore(bgr, _REGIAO, shot_w=_LARGURA, shot_h=_ALTURA, ler=_ler_falso(centros, ["x"] * len(centros)))
        self.assertEqual(arv.incerta, "linhas coladas")
        self.assertEqual(_decidir(arv, "financeiro").acao, "aguardar")

    def test_salto_de_nivel_torna_a_arvore_incerta(self) -> None:
        linhas = [(0, "aberta", False, "academico"), (2, None, False, "consulta academica"), (1, "fechada", False, "consultas")]
        arv, _c = _arvore_sintetica(linhas + _MEIO + _financeiro(False) + _FIM)
        self.assertIsNotNone(arv.incerta)
        self.assertEqual(_decidir(arv, "academico").acao, "aguardar")

    def test_modulo_ausente_com_tudo_legivel_para(self) -> None:
        arv, _c = _arvore_sintetica(_academico(False) + _MEIO + _FIM)
        self.assertEqual(_decidir(arv, "financeiro").motivo, "menu do modulo ausente")

    def test_dois_cabecalhos_do_modulo_param(self) -> None:
        arv, _c = _arvore_sintetica(_menu(_academico(False), _financeiro(False)) + [(0, "fechada", False, "financeiro")])
        self.assertEqual(_decidir(arv, "financeiro").motivo, "cabecalho do modulo ambiguo")

    def test_dois_consultas_no_mesmo_grupo_param(self) -> None:
        fin = _financeiro(True) + [(1, "fechada", False, "consultas")]
        arv, _c = _arvore_sintetica(_menu(_academico(True), fin))
        d = _decidir(arv, "financeiro")
        self.assertEqual((d.acao, d.motivo, d.ponto), ("parar", "item de consulta ambiguo", None))

    def test_consultas_ausente_no_grupo_para(self) -> None:
        fin = [(0, "aberta", False, "financeiro"), (1, "fechada", False, "relatorios")]
        arv, _c = _arvore_sintetica(_menu(_academico(True), fin))
        self.assertEqual(_decidir(arv, "financeiro").motivo, "consultas ausente no grupo")

    def test_filho_ausente_com_consultas_aberto_para(self) -> None:
        fin = [(0, "aberta", False, "financeiro"), (1, "aberta", False, "consultas"), (2, None, False, "consulta titulos")]
        arv, _c = _arvore_sintetica(_menu(_academico(False), fin))
        self.assertEqual(_decidir(arv, "financeiro").motivo, "item de consulta ausente")

    def test_filho_ilegivel_espera(self) -> None:
        fin = [(0, "aberta", False, "financeiro"), (1, "aberta", False, "consultas"), (2, None, False, None)]
        arv, _c = _arvore_sintetica(_menu(_academico(False), fin))
        self.assertEqual(_decidir(arv, "financeiro").motivo, "item de consulta ilegivel")

    def test_dois_filhos_iguais_param(self) -> None:
        fin = [(0, "aberta", False, "financeiro"), (1, "aberta", False, "consultas"),
               (2, None, False, "consulta alunos - caf"), (2, None, False, "consulta alunos - caf")]
        arv, _c = _arvore_sintetica(_menu(_academico(False), fin))
        self.assertEqual(_decidir(arv, "financeiro").motivo, "item de consulta ambiguo")

    def test_filho_so_no_outro_grupo_nao_serve(self) -> None:
        """"Consulta Acadêmica" visível no Acadêmico não é alvo do Financeiro, nem vice-versa."""
        fin = [(0, "aberta", False, "financeiro"), (1, "aberta", False, "consultas"), (2, None, False, "consulta titulos")]
        arv, _c = _arvore_sintetica(_menu(_academico(True), fin))
        d = _decidir(arv, "financeiro")
        self.assertEqual((d.acao, d.motivo), ("parar", "item de consulta ausente"))


def _vista(nome: str, capture_id: int = 7, painel: bool = False) -> View:
    recorte = cv2.imread(str(_FIXTURES / nome))
    if recorte is None:
        raise FileNotFoundError(_FIXTURES / nome)
    bgr = np.full((_ALTURA, _LARGURA, 3), 255, np.uint8)
    bgr[_TOPO:_TOPO + recorte.shape[0], 0:recorte.shape[1]] = recorte
    if painel:  # painel central sintético, como na captura original da parada
        bgr[_TOPO:770, 324:325] = 150
        for y in range(_TOPO + 20, 760, 23):
            bgr[y:y + 10, 332:415] = 30
    return View(None, float(_LARGURA), float(_ALTURA), _LARGURA, _ALTURA, bgr, 0, 0, capture_id=capture_id)


class CapturasReaisTest(unittest.TestCase):
    """Tesseract real sobre as fixtures; decisões conferidas nos três módulos."""

    _cache: dict = {}

    def _decisoes(self, nome: str, painel: bool = False):
        chave = (nome, painel)
        if chave not in self._cache:
            vista = _vista(nome, painel=painel)
            arv = cf._arvore_do_menu(vista)
            self._cache[chave] = (arv, {m: _decidir(arv, m) for m in _SPEC})
        return self._cache[chave]

    def assertDecisao(self, d, acao: str, y: float | None = None) -> None:
        self.assertEqual(d.acao, acao, d)
        if y is not None:
            self.assertIsNotNone(d.ponto)
            self.assertLessEqual(abs(d.ponto[1] - y), 4, d)

    def test_incidente_observacao_inicial(self) -> None:
        _arv, d = self._decisoes(_INCIDENTE_RECOLHIDO)
        self.assertDecisao(d["financeiro"], "abrir_cabecalho", 416)
        self.assertDecisao(d["academico"], "clicar_filho", 326)

    def test_incidente_parada_abre_o_consultas_do_financeiro(self) -> None:
        """Na captura em que o executor parou, o alvo é o Consultas do Financeiro (y 432)."""
        for painel in (False, True):
            with self.subTest(painel=painel):
                arv, d = self._decisoes(_INCIDENTE_PARADA, painel=painel)
                self.assertIsNone(arv.incerta)
                consultas = [it for it in arv.itens if it.texto == "consultas"]
                self.assertEqual(len(consultas), 2)
                self.assertEqual([arv.itens[it.pai].nivel for it in consultas], [0, 0])
                self.assertEqual(arv.itens[consultas[1].pai].texto, "financeiro")
                self.assertLess(consultas[0].cy, arv.itens[consultas[1].pai].cy)  # o 1º é do Acadêmico
                self.assertDecisao(d["financeiro"], "abrir_consultas", 432)
                self.assertDecisao(d["academico"], "clicar_filho", 326)
                self.assertDecisao(d["inscricoes"], "abrir_cabecalho", 518)

    def test_academico_recolhido_financeiro_aberto(self) -> None:
        _arv, d = self._decisoes(_ACAD_FECHADO_FIN_ABERTO)
        self.assertDecisao(d["academico"], "abrir_cabecalho", 264)
        self.assertDecisao(d["financeiro"], "clicar_filho", 354)

    def test_ambos_abertos(self) -> None:
        _arv, d = self._decisoes(_AMBOS_ABERTOS)
        self.assertDecisao(d["academico"], "clicar_filho", 326)
        self.assertDecisao(d["financeiro"], "clicar_filho", 454)

    def test_ambos_recolhidos(self) -> None:
        _arv, d = self._decisoes(_AMBOS_RECOLHIDOS)
        self.assertDecisao(d["academico"], "abrir_cabecalho", 264)
        self.assertDecisao(d["financeiro"], "abrir_cabecalho", 316)
        self.assertDecisao(d["inscricoes"], "abrir_cabecalho", 332)

    def test_consultas_selecionado(self) -> None:
        _arv, d = self._decisoes(_CONSULTAS_SELECIONADO)
        self.assertDecisao(d["academico"], "clicar_filho", 326)

    def test_fixtures_anteriores(self) -> None:
        casos = [
            ("menu_consultas_selecionado_recolhido.png", "academico", "abrir_consultas", 282),
            ("menu_filho_destacado_composto.png", "academico", "clicar_filho", 325),
            ("menu_consultas_expandido.png", "academico", "clicar_filho", 326),
            ("menu_vestibular_selecionado.png", "inscricoes", "abrir_cabecalho", 332),
            ("menu_vestibular_expandido_selecionado.png", "inscricoes", "abrir_consultas", 366),
            ("menu_financeiro_selecionado.png", "financeiro", "abrir_consultas", None),
        ]
        for nome, modulo, acao, y in casos:
            with self.subTest(nome=nome):
                _arv, d = self._decisoes(nome)
                self.assertDecisao(d[modulo], acao, y)


class AberturaTest(unittest.TestCase):
    """open_consulta com capturas reais: a tela mostrada depende de quantos cliques já houve."""

    def _abrir(self, telas, spec_modulo: str = "financeiro", *, alternar: bool = False, prazo_cai_em=None,
               form_apos: int | None = None, roteiro: list | None = None):
        cliques: list[tuple[float, float]] = []
        leituras = {"n": 0, "prazo": 0}

        def refresh(_page):
            leituras["n"] += 1
            if roteiro:  # telas exatas por leitura (a última se repete)
                return roteiro.pop(0) if len(roteiro) > 1 else roteiro[0]
            if alternar:
                return telas[leituras["n"] % 2]
            return telas[min(len(cliques), len(telas) - 1)]

        def prazo(_deadline):
            leituras["prazo"] += 1
            if prazo_cai_em is not None and leituras["prazo"] >= prazo_cai_em:
                raise RuntimeError("tempo esgotado")

        def formulario(_view, _modulo):
            return form_apos is not None and len(cliques) >= form_apos

        with tempfile.TemporaryDirectory() as estado, patch.dict("os.environ", {"SIAA_STATE_DIR": estado}), \
                patch.object(cf, "refresh", side_effect=refresh), patch.object(cf, "_pause"), \
                patch.object(cf, "_raise_if_expired"), patch.object(cf, "ensure_deadline", side_effect=prazo), \
                patch.object(cf, "_form_matches", side_effect=formulario), \
                patch.object(cf, "_aguardar_formulario", side_effect=lambda page, _m, _d: refresh(page)), \
                patch.object(cf, "_module_tab", return_value=None), \
                patch.object(cf, "_refuse_screen", side_effect=RuntimeError("formulario nao abriu")), \
                patch.object(cf, "click_shot", side_effect=lambda _v, x, y, **_k: cliques.append((x, y))):
            log = RunLog()
            erro = None
            try:
                cf.open_consulta(None, _SPEC[spec_modulo], log)
            except RuntimeError as exc:
                erro = str(exc)
            diag = Path(estado) / "diagnostics"
            arquivos = sorted(p.name for p in diag.glob("*.png")) if diag.exists() else []
            imagens = {nome: cv2.imread(str(diag / nome)) for nome in arquivos}
        return cliques, erro, log, imagens

    def test_sequencia_do_incidente_abre_a_consulta_financeira(self) -> None:
        telas = [_vista(_INCIDENTE_RECOLHIDO, 1), _vista(_INCIDENTE_PARADA, 2, painel=True), _vista(_AMBOS_ABERTOS, 3)]
        cliques, erro, log, imagens = self._abrir(telas, form_apos=3)
        self.assertIsNone(erro)
        self.assertEqual(len(cliques), 3, cliques)
        self.assertLessEqual(abs(cliques[0][1] - 416), 4)  # cabeçalho Financeiro
        self.assertLessEqual(abs(cliques[1][1] - 432), 4)  # Consultas do Financeiro
        self.assertLessEqual(abs(cliques[2][1] - 454), 4)  # Consulta Alunos - Caf
        self.assertTrue(any(n.startswith("menu inicial modulo=financeiro cabecalho=fechado") for n in log.diagnostics))
        obs = imagens["menu-observacao-inicial-financeiro.png"]
        self.assertTrue((obs[:, 324:] == 255).all())

    def test_tela_parada_no_estado_do_incidente_limita_dois_cliques_em_consultas(self) -> None:
        cliques, erro, log, imagens = self._abrir([_vista(_INCIDENTE_PARADA, 57, painel=True)])
        self.assertEqual(erro, "consultas nao abriu")
        self.assertEqual(len(cliques), 2, cliques)
        self.assertTrue(all(abs(y - 432) <= 4 for _x, y in cliques), cliques)
        self.assertIn("consultas reaberto financeiro", log.recoveries)
        parada = imagens["menu-captura-57-consultas-nao-abriu.png"]
        self.assertTrue((parada[:, 324:] == 255).all())  # painel central fora do diagnóstico

    def test_cabecalho_que_nao_abre_recebe_um_clique(self) -> None:
        cliques, erro, _log, _i = self._abrir([_vista(_INCIDENTE_RECOLHIDO)])
        self.assertEqual(erro, "cabecalho do modulo nao abriu")
        self.assertEqual(len(cliques), 1)

    def test_filho_visivel_um_clique_direto(self) -> None:
        cliques, erro, _log, _i = self._abrir([_vista(_AMBOS_ABERTOS)], "academico", form_apos=1)
        self.assertIsNone(erro)
        self.assertEqual(len(cliques), 1)
        self.assertLessEqual(abs(cliques[0][1] - 326), 4)

    def test_menu_em_movimento_nao_clica(self) -> None:
        telas = [_vista(_INCIDENTE_RECOLHIDO, 1), _vista(_INCIDENTE_PARADA, 2)]
        cliques, erro, log, _i = self._abrir(telas, alternar=True)
        self.assertEqual(erro, "menu em movimento")
        self.assertEqual(cliques, [])
        self.assertTrue(any("menu releitura financeiro menu em movimento" == r for r in log.recoveries))

    def test_menu_que_muda_depois_da_decisao_nao_e_clicado(self) -> None:
        """A decisão sai de duas leituras iguais da tela recolhida; a captura antes do clique já
        mostra outra árvore: nada é clicado sobre a decisão antiga, e o passo é refeito."""
        recolhido, aberto = _vista(_INCIDENTE_RECOLHIDO, 1), _vista(_INCIDENTE_PARADA, 2)
        cliques, erro, log, _i = self._abrir(
            [], roteiro=[recolhido, recolhido, aberto, aberto, aberto, aberto], form_apos=None)
        self.assertIn("menu releitura financeiro menu mudou antes do clique", log.recoveries)
        # Refeito sobre a árvore nova: o clique é no Consultas do Financeiro, nunca no cabeçalho.
        self.assertTrue(cliques, erro)
        self.assertLessEqual(abs(cliques[0][1] - 432), 4, cliques)

    def test_limite_atingido_para_sem_captura_extra(self) -> None:
        leituras = []
        vista = _vista(_INCIDENTE_PARADA, 57)
        original = cf._arvore_inalterada

        def contar(page, view):
            leituras.append(1)
            return original(page, view)

        with patch.object(cf, "_arvore_inalterada", side_effect=contar):
            cliques, erro, _log, _i = self._abrir([vista])
        self.assertEqual((erro, len(cliques)), ("consultas nao abriu", 2))
        self.assertEqual(len(leituras), 2)  # uma conferência por clique; nenhuma no passo que para

    def test_prazo_interrompe_antes_do_segundo_clique(self) -> None:
        cliques, erro, _log, _i = self._abrir([_vista(_INCIDENTE_PARADA, 57)], prazo_cai_em=3)
        self.assertEqual(erro, "tempo esgotado")
        self.assertEqual(len(cliques), 1)

    def test_rotulo_ilegivel_espera_e_para_sem_clicar(self) -> None:
        espera = (ma.Arvore(()), ma.Decisao("aguardar", "consultas ilegivel no grupo"))
        with patch.object(cf, "_decisao_do_menu", return_value=espera):
            cliques, erro, log, _i = self._abrir([_vista(_INCIDENTE_PARADA)])
        self.assertEqual(erro, "consultas ilegivel no grupo")
        self.assertEqual(cliques, [])
        self.assertEqual(sum(r.startswith("menu releitura") for r in log.recoveries), cf._MAX_ESPERAS_MENU)

    def test_alvo_ausente_para_sem_clicar(self) -> None:
        parada = (ma.Arvore(()), ma.Decisao("parar", "item de consulta ausente"))
        with patch.object(cf, "_decisao_do_menu", return_value=parada):
            cliques, erro, _log, imagens = self._abrir([_vista(_INCIDENTE_PARADA, 9)])
        self.assertEqual(erro, "item de consulta ausente")
        self.assertEqual(cliques, [])
        self.assertIn("menu-captura-9-item-de-consulta-ausente.png", imagens)

    def test_ponto_fora_da_arvore_e_recusado(self) -> None:
        fora = (ma.Arvore(()), ma.Decisao("clicar_filho", "item de consulta visivel", (600.0, 400.0)))
        with patch.object(cf, "_decisao_do_menu", return_value=fora):
            cliques, erro, _log, _i = self._abrir([_vista(_INCIDENTE_PARADA)])
        self.assertEqual(erro, "alvo de OCR fora da regiao lida")
        self.assertEqual(cliques, [])


if __name__ == "__main__":
    unittest.main()
