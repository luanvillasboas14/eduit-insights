"""Texto destacado na tela remota (incidente de 18/12/2026). Capturas reais e Tesseract real.

- ``rede_linux/rede_academico_selecao_rn_5b4d0346.png``: captura 68 da ``rn-5b4d0346`` (07:30 BRT),
  recorte x 1447–1918, y 60–833 da captura 1919x838 (só o DevTools). As duas linhas do Buscar estão na
  lista, mas o texto do painel inteiro está selecionado (fundo azul, até o rodapé): a coleta parou em
  ``nome_nao_exato``. ``rede_academico_desselecionada_rn_5b4d0346.png``: os mesmos pixels depois de um
  clique numa área branca da lista (intervenção autorizada de 18/12, sem tecla).
- ``menu_linux/menu_filho_academico_destacado_rn_16fbe511.png``: parada ``item de consulta ausente`` da
  manual ``rn-16fbe511`` (captura 7). "Consulta Acadêmica" com o destaque de nó selecionado da árvore
  (deixado pela execução anterior). ``menu_filho_academico_destacado_tela_20261218.png``: o mesmo estado
  na captura da tela do executor antes da intervenção. Painel central apagado (x >= 322).
"""

from __future__ import annotations

import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

from canvas_remote import collect_flow as cf
from canvas_remote import menu_arvore as ma
from canvas_remote import rede_limpa as rl
from canvas_remote.canvas_actions import RunLog, View

_FIX = Path(__file__).resolve().parent / "canvas_remote" / "fixtures"
_W, _H = 1919, 838
ACAD = next(m for m in cf._MODULES if m["modulo"] == "academico")
FIN = next(m for m in cf._MODULES if m["modulo"] == "financeiro")
_SPEC = {m["modulo"]: m for m in cf._MODULES}
_PADROES = {m["modulo"]: m["menu"] for m in cf._MODULES}
_REGIAO = (10, 167, 322, 770)
_SEL, _DES = "rede_academico_selecao_rn_5b4d0346.png", "rede_academico_desselecionada_rn_5b4d0346.png"
_MENUS = ("menu_filho_academico_destacado_rn_16fbe511.png", "menu_filho_academico_destacado_tela_20261218.png")


def _tela(sub: str, nome: str, origem: tuple[int, int], largura: int | None = None) -> np.ndarray:
    r = cv2.imread(str(_FIX / sub / nome))
    if r is None:
        raise FileNotFoundError(nome)
    b = np.full((_H, _W, 3), 255, np.uint8)
    x, y = origem
    w = min(r.shape[1], largura or r.shape[1], _W - x)
    b[y:y + r.shape[0], x:x + w] = r[:, :w]
    return b


def _vista(nome: str, cid: int = 1) -> View:
    return View(None, float(_W), float(_H), _W, _H, _tela("rede_linux", nome, (1447, 60)), 0, 0, capture_id=cid)


def _arvore(nome: str):
    return ma.arvore(_tela("menu_linux", nome, (0, 167), 322), _REGIAO, shot_w=_W, shot_h=_H)


def _decidir(arv, modulo: str):
    return ma.decidir(arv, modulo, _PADROES, _SPEC[modulo]["child"], cf._CONSULTAS)


class MenuFolhaDestacadaTest(unittest.TestCase):
    def test_folha_destacada_real_e_lida_e_clicada(self) -> None:
        for nome in _MENUS:
            with self.subTest(nome=nome):
                arv = _arvore(nome)
                folha = next(i for i in arv.itens if i.selecionado and i.nivel == 2)
                self.assertEqual(folha.texto, "consulta academica")
                d = _decidir(arv, "academico")
                self.assertEqual((d.acao, d.ponto[1]), ("clicar_filho", folha.cy))
                # O ponto fica na faixa da linha destacada.
                self.assertTrue(folha.topo <= d.ponto[1] <= folha.base)

    def test_mesma_captura_para_o_financeiro_continua_abrindo_o_cabecalho(self) -> None:
        d = _decidir(_arvore(_MENUS[0]), "financeiro")
        self.assertEqual(d.acao, "abrir_cabecalho")

    def test_folha_destacada_que_so_le_prefixo_continua_ausente(self) -> None:
        """Sem nenhuma variante que leia o nome inteiro, a decisão não aceita "consulta" (sem flexibilizar)."""
        def ler(bgr, item, x_fim, sw, sh, conhecidos=()):
            if item.selecionado and item.nivel == 2:
                return "consulta", (item.texto_x0 + 20.0, item.cy)
            return ma.ler_rotulo_tesseract(bgr, item, x_fim, sw, sh, conhecidos)

        arv = ma.arvore(_tela("menu_linux", _MENUS[0], (0, 167), 322), _REGIAO, shot_w=_W, shot_h=_H, ler=ler)
        folha = next(i for i in arv.itens if i.selecionado and i.nivel == 2)
        self.assertEqual(folha.texto, "consulta")
        d = _decidir(arv, "academico")
        self.assertEqual((d.acao, d.motivo), ("parar", "item de consulta ausente"))

    def test_folhas_nao_destacadas_nao_usam_a_lista(self) -> None:
        arv = _arvore(_MENUS[0])
        outras = [i for i in arv.itens if i.nivel == 2 and not i.selecionado]
        self.assertEqual(len(outras), 2)
        self.assertTrue(all(i.texto and "academica" not in i.texto for i in outras))


class MenuContradicaoTest(unittest.TestCase):
    """Folha destacada: variantes que leem folhas conhecidas diferentes deixam a linha ilegível."""

    def _folha(self):
        bgr = _tela("menu_linux", _MENUS[0], (0, 167), 322)
        arv = ma.arvore(bgr, _REGIAO, shot_w=_W, shot_h=_H)
        return bgr, next(i for i in arv.itens if i.selecionado and i.nivel == 2)

    def _ler(self, textos):
        from remoteapp_ocr import OcrLine

        fila = list(textos)

        def ocr(_img, *_a, **_k):
            t = fila.pop(0) if len(fila) > 1 else fila[0]
            return [OcrLine(t, 20.0, 6.0, 40, 12, 0.0, 0.0, 40.0, 12.0)]

        bgr, folha = self._folha()
        with patch("remoteapp_ocr.ocr_lines_from_bgr_crop", side_effect=ocr):
            return ma.ler_rotulo_tesseract(bgr, folha, 322, _W, _H, ma.FOLHAS_CONHECIDAS)

    def test_variantes_contraditorias_ficam_ilegiveis(self) -> None:
        texto, ponto = self._ler(["Consulta Acadêmica", "Consulta Envio De Dados Para O Campus V"])
        self.assertEqual((texto, ponto), (None, None))

    def test_variantes_coerentes_e_prefixo_valem(self) -> None:
        texto, _ponto = self._ler(["Consulta", "Consulta Acadêmica", "Consulta Academica"])
        self.assertEqual(texto, "consulta academica")

    def test_linha_ilegivel_faz_a_decisao_esperar(self) -> None:
        def ler(bgr, item, x_fim, sw, sh, conhecidos=()):
            if item.selecionado and item.nivel == 2:
                return None, None
            return ma.ler_rotulo_tesseract(bgr, item, x_fim, sw, sh, conhecidos)

        arv = ma.arvore(_tela("menu_linux", _MENUS[0], (0, 167), 322), _REGIAO, shot_w=_W, shot_h=_H, ler=ler)
        d = _decidir(arv, "academico")
        self.assertEqual((d.acao, d.motivo), ("aguardar", "item de consulta ilegivel"))


# Espera menor que uma leitura: só a primeira acontece. Com 5 s, numa máquina rápida cabia uma segunda
# leitura, que confirmava a seleção de novo e clicava (correto no produto), e o teste falhava.
_UMA_LEITURA_S = 0.1


class RedeSelecaoRealTest(unittest.TestCase):
    def test_selecao_explica_a_recusa(self) -> None:
        sel, des = _vista(_SEL), _vista(_DES)
        self.assertEqual(rl.avaliar_requisicoes_buscar(rl.ler_lista(sel, ACAD), ACAD)[1], "nome_nao_exato")
        ys, motivo = rl.avaliar_requisicoes_buscar(rl.ler_lista(des, ACAD), ACAD)
        self.assertEqual((motivo, len(ys)), ("ok", 2))

    def _aguardar(self, telas: list, avaliar=None, espera: float = 5.0):
        """``telas``: nomes de fixture ou funções que devolvem a View (para capturas alteradas)."""
        fila = list(telas)
        cliques: list[tuple[float, float]] = []

        def proxima(_p):
            item = fila.pop(0) if len(fila) > 1 else fila[0]
            return item() if callable(item) else _vista(item)

        log = RunLog()
        extras = [patch.object(rl, "avaliar_requisicoes_buscar", side_effect=avaliar)] if avaliar else []
        with patch.object(cf, "refresh", side_effect=proxima), patch.object(cf, "_pause"), \
                patch.object(cf, "click_shot", side_effect=lambda _v, x, y: cliques.append((x, y))), \
                patch.object(cf, "_gravar_diagnostico"), patch.object(rl, "ESPERA_LINHA_NOVA_S", espera):
            for p in extras:
                p.start()
            try:
                return rl.aguardar_requisicao_nova(None, ACAD, log, None), cliques, log
            except RuntimeError as exc:
                return str(exc), cliques, log
            finally:
                for p in extras:
                    p.stop()

    def test_uma_desselecao_e_a_confirmacao_recomeca(self) -> None:
        # leitura recusada, captura de confirmação (ainda selecionada), captura depois do clique e duas
        # leituras novas. Espera normal de 1 s: só cabe porque a desseleção estende a espera uma vez.
        linha, cliques, log = self._aguardar([_SEL, _SEL, _DES, _DES, _DES], espera=1.0)
        self.assertIsInstance(linha, rl.LinhaNova)
        self.assertEqual(len(linha.posicoes), 2)
        self.assertEqual(len(cliques), 1)
        x, y = cliques[0]
        self.assertGreater(y, 110 + 280)  # canvas: linhas em y ~ 300–320  # área branca abaixo das linhas, dentro da lista
        self.assertTrue(any("desselecao=feita motivo_antes=nome_nao_exato" in d for d in log.diagnostics))
        self.assertTrue(any("selecao do texto da lista removida" in r for r in log.recoveries))

    def test_area_que_mudou_antes_do_clique_cancela(self) -> None:
        """A captura de confirmação mostra a área de clique ocupada: nenhum clique."""
        def ocupada():
            v = _vista(_SEL)
            v.bgr[400:800, 1447:1900] = 128  # uma "linha" cobrindo a área branca da lista
            return v

        res, cliques, log = self._aguardar([_SEL, ocupada, _SEL], espera=_UMA_LEITURA_S)
        self.assertEqual(res, "rede limpa nome nao exato")
        self.assertEqual(cliques, [])
        self.assertTrue(any("desselecao cancelada antes do clique branco=nao" in d for d in log.diagnostics))

    def test_selecao_que_sumiu_antes_do_clique_cancela(self) -> None:
        res, cliques, log = self._aguardar([_SEL, _DES, _SEL], espera=_UMA_LEITURA_S)
        self.assertEqual(cliques, [])
        self.assertTrue(any("desselecao cancelada antes do clique" in d for d in log.diagnostics))

    def test_selecao_que_persiste_para_com_um_unico_clique(self) -> None:
        res, cliques, log = self._aguardar([_SEL])
        self.assertEqual(res, "rede limpa nome nao exato")
        self.assertEqual(len(cliques), 1)

    def test_recusa_sem_selecao_nao_clica(self) -> None:
        res, cliques, _log = self._aguardar([_DES], avaliar=lambda *_a: ((), "nome_nao_exato"))
        self.assertEqual(res, "rede limpa nome nao exato")
        self.assertEqual(cliques, [])

    def test_trafego_concorrente_nao_dessele(self) -> None:
        res, cliques, _log = self._aguardar([_SEL], avaliar=lambda *_a: ((), "trafego_concorrente"))
        self.assertEqual(res, "rede limpa trafego concorrente")
        self.assertEqual(cliques, [])


if __name__ == "__main__":
    unittest.main()
