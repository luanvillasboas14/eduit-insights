"""Filtro do Financeiro recusado com o texto certo no campo (rn-85f99088, 10/12/2026 15:28 UTC).

Na fileira de "Mais filtros", o OCR do painel (que começa dentro da página do SIAA) juntou a seta da
barra de rolagem da página (x 1436–1444, fora do DevTools) ao começo do campo e leu "acc"; essa
linha virou o "campo" (caixa 1436–1490) e a confirmação falhou, embora o campo tivesse
``consultaTesouraria.jsf``. Fixtures:
- ``filtro_financeiro_seta_da_pagina.png``: captura real 36 s depois da parada, sem ação entre elas
  (URL e login cobertos com a cor do fundo). O código antigo escolhe a seta ("a", 1436–1444).
- ``filtro_financeiro_seta_da_pagina_recorte_falha.png``: recorte real gravado na própria recusa
  (x 1396–1510, y 170–194): seta, contorno do campo em foco e "consu". Colado sobre a captura
  posterior, reconstitui o quadro da falha nessa faixa.
O campo passa a ser localizado pela estrutura (fileira de tipos, "Mais filtros", "Inverter"), sem usar
o texto lido, e a caixa inteira é relida com a mesma comparação exata. Tesseract real, sem navegador.
"""

from __future__ import annotations

import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

from canvas_remote import collect_flow as cf
from canvas_remote.canvas_actions import View

_F = Path(__file__).resolve().parent / "canvas_remote" / "fixtures" / "rede_linux"
_POSTERIOR = _F / "filtro_financeiro_seta_da_pagina.png"
_RECORTE = _F / "filtro_financeiro_seta_da_pagina_recorte_falha.png"
_ORIGEM_RECORTE = (1396, 170)
_FIN, _ACAD, _INSC = "consultatesouraria", "consultaacademico", "wsvcon01"


def _bgr(path: Path) -> np.ndarray:
    b = cv2.imread(str(path))
    assert b is not None, path
    return b


def _falha() -> np.ndarray:
    b, r = _bgr(_POSTERIOR), _bgr(_RECORTE)
    x, y = _ORIGEM_RECORTE
    b[y:y + r.shape[0], x:x + r.shape[1]] = r
    return b


def _view(b: np.ndarray) -> View:
    h, w = b.shape[:2]
    return View(None, float(w), float(h), w, h, b, 0, 0, capture_id=47)


def _linhas(b: np.ndarray):
    """Linhas OCR do painel (a mesma leitura de ``_read_filter``), sem escolher o campo."""
    v = _view(b)
    rede = cf._rede(v)
    assert rede is not None
    return v, cf.read_region(v, cf._panel_box(v, rede), psm=11)


def _filtro(b: np.ndarray):
    v = _view(b)
    rede = cf._rede(v)
    assert rede is not None
    return v, cf._read_filter(v, rede)


class CausaReproduzidaTest(unittest.TestCase):
    def test_codigo_antigo_escolhe_a_seta_da_pagina(self) -> None:
        from canvas_remote.network_panel import filter_field_line, layout_of

        for nome, b in (("posterior", _bgr(_POSTERIOR)), ("falha", _falha())):
            with self.subTest(nome):
                v, lines = _linhas(b)
                rede = cf._rede(v)
                layout = layout_of(cf._panel_box(v, rede), lines)
                antigo = filter_field_line(lines, list_top=None if layout is None else layout.header_top)
                self.assertLess(antigo.box_right, 1448)  # a escolha antiga termina antes do DevTools


class CampoPorEstruturaTest(unittest.TestCase):
    def test_caixa_estrutural_do_campo(self) -> None:
        v, (_p, lines, _t, _f) = _filtro(_bgr(_POSTERIOR))
        x0, y0, x1, y1 = cf._campo_por_estrutura(v, lines)
        self.assertTrue(1448 < x0 <= 1460, x0)   # borda interna do DevTools, depois da seta
        self.assertTrue(1690 < x1 < 1740, x1)    # antes da caixinha do "Inverter" (x 1739)
        self.assertTrue(y0 <= 168 and y1 >= 190, (y0, y1))

    def test_confirma_so_o_filtro_do_financeiro(self) -> None:
        for nome, b in (("posterior", _bgr(_POSTERIOR)), ("falha", _falha())):
            with self.subTest(nome):
                v, (_p, _l, _t, field) = _filtro(b)
                self.assertGreater(field.center_x, 1448)  # clique dentro do campo, nunca na seta
                ok, evidencia = cf._filter_evidence(v, _FIN)
                self.assertTrue(ok, evidencia)
                self.assertIn("releitura_estrutura=", evidencia)
                self.assertIn(_FIN, evidencia)
                for outro in (_ACAD, _INSC):
                    self.assertFalse(cf._filter_evidence(v, outro)[0], outro)

    def test_sem_inverter_nao_ha_caixa_estrutural(self) -> None:
        b = _bgr(_POSTERIOR)
        b[168:190, 1700:1805] = 255
        v, lines = _linhas(b)
        self.assertIsNone(cf._campo_por_estrutura(v, lines))

    def test_dois_mais_filtros_recusam_a_estrutura(self) -> None:
        b = _bgr(_POSTERIOR)
        b[230:250, 1820:1905] = b[170:190, 1820:1905]
        v, lines = _linhas(b)
        self.assertIsNone(cf._campo_por_estrutura(v, lines))

    def test_sem_fileira_de_tipos_nao_ha_caixa_estrutural(self) -> None:
        b = _bgr(_POSTERIOR)
        b[194:238, 1450:1915] = 255
        v, lines = _linhas(b)
        self.assertIsNone(cf._campo_por_estrutura(v, lines))


class OutrosCasosTest(unittest.TestCase):
    def test_c_perdido_do_69_na_caixa_estrutural(self) -> None:
        """Recorte real do #69 (campo começando depois do "c"): a caixa estrutural começa na borda do
        DevTools e inclui o "c"; a releitura exata confirma só o Financeiro."""
        recorte = _bgr(_F / "filtro_consultatesouraria_lido_sem_c.png")
        b = np.full((838, 1919, 3), 255, np.uint8)
        b[168:168 + recorte.shape[0], 1448:1448 + recorte.shape[1]] = recorte
        caixa = (1455, 166, 1448 + recorte.shape[1], 191)
        self.assertIn(_FIN, cf.releitura_do_filtro(b, caixa, 1919, 838, _FIN) or "")
        self.assertIsNone(cf.releitura_do_filtro(b, caixa, 1919, 838, _ACAD))

    def test_filtros_dos_demais_modulos_inalterados(self) -> None:
        casos = {
            "rede_academico_duas_xhr_buscar.png": _ACAD,
            "rede_financeiro_com_rede_do_academico.png": _ACAD,
            "modulo_indisponivel_academico.png": _ACAD,
            "rede_financeiro_aba_rede_nao_lida.png": _FIN,
            "rede_inscricoes_vazia_apos_f5.png": _INSC,
            "rede_inscricoes_acumulada.png": _INSC,
        }
        for nome, proprio in casos.items():
            with self.subTest(nome):
                v = _view(_bgr(_F / nome))
                for stem in (_FIN, _ACAD, _INSC):
                    self.assertEqual(cf._filter_evidence(v, stem)[0], stem == proprio, stem)


class _Teclado:
    def __init__(self):
        self.acoes = []

    def press(self, tecla):
        self.acoes.append(("press", tecla))

    def type(self, texto, delay=0):
        self.acoes.append(("type", texto))


class _Pagina:
    def __init__(self):
        self.keyboard = _Teclado()


class FallbackSoDentroDoDevtoolsTest(unittest.TestCase):
    """Sem a caixa estrutural, o caminho antigo só vale com evidência independente de que o campo
    está dentro do DevTools (borda da fileira de tipos ou de "Nenhuma limitação")."""

    def test_sem_estrutura_a_seta_da_pagina_e_recusada(self) -> None:
        with patch.object(cf, "_campo_por_estrutura", lambda v, l: None):
            v = _view(_bgr(_POSTERIOR))
            rede = cf._rede(v)
            with self.assertRaises(cf.CampoForaDoDevtools) as ctx:
                cf._read_filter(v, rede)
            self.assertIn("fonte=tipos", str(ctx.exception))
            self.assertNotIn("consult", str(ctx.exception))  # só caixas, nunca o texto lido
            ok, evidencia = cf._filter_evidence(v, _FIN)
            self.assertFalse(ok)
            self.assertTrue(evidencia.startswith("campo_fora_do_devtools"), evidencia)

    def test_sem_estrutura_e_sem_evidencia_da_borda_recusa_ate_campo_valido(self) -> None:
        with patch.object(cf, "_campo_por_estrutura", lambda v, l: None), \
                patch.object(cf, "_borda_devtools", lambda v, l: (None, "sem_evidencia")):
            v = _view(_bgr(_F / "rede_academico_duas_xhr_buscar.png"))
            with self.assertRaises(cf.CampoForaDoDevtools):
                cf._read_filter(v, cf._rede(v))
            self.assertFalse(cf._filter_evidence(v, _ACAD)[0])

    def test_sem_estrutura_com_borda_e_campo_dentro_segue_o_caminho_antigo(self) -> None:
        v = _view(_bgr(_F / "rede_inscricoes_acumulada.png"))
        rede = cf._rede(v)
        _p, lines, _t, field = cf._read_filter(v, rede)
        self.assertIsNone(cf._campo_por_estrutura(v, lines))
        self.assertEqual(cf._borda_devtools(v, lines)[1], "tipos")
        self.assertGreaterEqual(field.box_left, 1451)
        self.assertTrue(cf._filter_evidence(v, _INSC)[0])

    def test_borda_por_nenhuma_limitacao_sem_fileira_de_tipos(self) -> None:
        b = _bgr(_F / "rede_inscricoes_acumulada.png")
        b[194:238, 1450:1915] = 255  # apaga a fileira de tipos
        v = _view(b)
        _p, lines, _t, field = cf._read_filter(v, cf._rede(v))
        self.assertEqual(cf._borda_devtools(v, lines)[1], "limitacao")
        self.assertGreaterEqual(field.box_left, 1451)

    def test_aplicar_filtro_para_sem_clicar_e_grava_so_dados_tecnicos(self) -> None:
        gravados, cliques, pagina = [], [], _Pagina()

        def preservar(png, texto, *, origem):
            gravados.append((png, texto, origem))
            return "20261210T000000Z-1-filtro-fora-devtools"

        v = _view(_bgr(_POSTERIOR))
        rede, log = cf._rede(v), cf.RunLog()
        with patch.object(cf, "_campo_por_estrutura", lambda v, l: None), \
                patch.object(cf, "click_shot", lambda *a, **k: cliques.append(a)), \
                patch("canvas_remote.paradas.preservar", preservar):
            with self.assertRaisesRegex(RuntimeError, "^filtro da rede fora do devtools$"):
                cf._apply_network_filter(pagina, v, rede, "consultaTesouraria.jsf", log, None)
        self.assertEqual(cliques, [])
        self.assertEqual(pagina.keyboard.acoes, [])
        png, texto, origem = gravados[0]
        self.assertIsNone(png)
        self.assertEqual(origem, "filtro-fora-devtools")
        self.assertIn("motivo=filtro_campo_fora_do_devtools", texto)
        self.assertNotIn("consult", texto.lower())

    def test_falha_do_diagnostico_nao_troca_o_erro(self) -> None:
        def falha(png, texto, *, origem):
            raise OSError("disco cheio")

        v = _view(_bgr(_POSTERIOR))
        rede, log = cf._rede(v), cf.RunLog()
        with patch.object(cf, "_campo_por_estrutura", lambda v, l: None), \
                patch.object(cf, "click_shot", lambda *a, **k: None), \
                patch("canvas_remote.paradas.preservar", falha):
            with self.assertRaisesRegex(RuntimeError, "^filtro da rede fora do devtools$"):
                cf._apply_network_filter(_Pagina(), v, rede, "consultaTesouraria.jsf", log, None)
        self.assertIn("diagnostico filtro_fora_do_devtools nao gravado OSError", log.diagnostics)


if __name__ == "__main__":
    unittest.main()
