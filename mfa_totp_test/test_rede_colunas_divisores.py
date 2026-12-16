"""Colunas da lista da Rede pelos divisores da tabela (Tesseract real, capturas reais).

Causa comum das paradas ``tipo_nao_xhr`` com "200 xhr" visível (c75 de 16/12, c78 de 15/12, c19 de 10/12):
o OCR do painel inteiro não leu o cabeçalho "Iniciador"; o fim da coluna Tipo virou o início de "Hora"
e a célula juntou Tipo + Iniciador + Tamanho. A releitura da célula (#82) usava os mesmos limites.

Os testes reproduzem a perda do cabeçalho de dois jeitos: pela própria captura (painel inteiro sobre
fundo claro, como no executor) e removendo a palavra "Iniciador" da leitura do OCR. As regras continuam
estritas: nome exato, "200" e "xhr" inteiros, 3xx = redirecionado, contradição recusada.
"""

from __future__ import annotations

import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

from canvas_remote import collect_flow as cf
from canvas_remote import rede_limpa as rl
from canvas_remote.canvas_actions import View
from canvas_remote.network_panel import NetworkLayout

_FIX = Path(__file__).resolve().parent / "canvas_remote" / "fixtures" / "rede_linux"
FIN = next(m for m in cf._MODULES if m["modulo"] == "financeiro")
ACAD = next(m for m in cf._MODULES if m["modulo"] == "academico")
_SW, _SH, _Y0 = 1919, 838, 109
_PAINEL = (690, _Y0, 1917, _SH - 4)

# (arquivo, spec, linhas esperadas)
CAPTURAS_200_XHR = (
    ("rede_financeiro_tipo_c75_20261216.png", FIN, 1),
    ("rede_financeiro_tipo_c78_20261215.png", FIN, 1),
    ("rede_financeiro_ok_c19_20261210.png", FIN, 1),
    ("rede_academico_tipo_c40_20261215.png", ACAD, 2),
)


def _captura(recorte: str, fundo: str = "claro") -> View:
    """Recorte real colado na posição em que foi gravado (fim do painel). ``fundo``: ``claro`` (página
    branca à esquerda), ``escuro`` ou ``pagina`` (página real de outra captura)."""
    rec = cv2.imread(str(_FIX / recorte))
    h, w = rec.shape[:2]
    if fundo == "pagina":
        bgr = cv2.imread(str(_FIX / "rede_financeiro_com_rede_do_academico.png"))[:_SH, :_SW].copy()
    else:
        bgr = np.full((_SH, _SW, 3), 255 if fundo == "claro" else 40, np.uint8)
    x0 = _SW - 2 - w
    bgr[_Y0:_Y0 + h, x0:x0 + w] = rec
    return View(None, float(_SW), float(_SH), _SW, _SH, bgr, 0, 0, capture_id=1)


def _ler(view: View, spec: dict, ocr=None) -> rl.LeituraLista:
    extra = [patch.object(cf, "read_ocr", side_effect=ocr)] if ocr else []
    with patch.object(cf, "_rede", return_value=object()), \
            patch.object(cf, "_panel_box", return_value=_PAINEL), \
            patch.object(cf, "_filter_evidence", return_value=(True, "")):
        for p in extra:
            p.start()
        try:
            return rl.ler_lista(view, spec)
        finally:
            for p in extra:
                p.stop()


def _sem_palavra(*palavras: str):
    """OCR real do painel sem as palavras indicadas no cabeçalho (perda de rótulo)."""
    original = cf.read_ocr

    def _ocr(view, panel, psm=6):
        lines, words = original(view, panel, psm=psm)
        fora = {p.lower() for p in palavras}
        return lines, [w for w in words if not (w.center_y < 360 and w.text.strip().lower() in fora)]
    return _ocr


def _sem_divisores(view: View) -> View:
    """Apaga só os divisores verticais da tabela (cada coluna de divisor recebe o pixel do vizinho)."""
    from canvas_remote.network_panel import layout_of

    lines, words = cf.read_ocr(view, _PAINEL, psm=6)
    layout = layout_of(_PAINEL, [*lines, *words])
    bgr = view.bgr.copy()
    for x in rl.divisores_da_lista(view, layout):
        bgr[:, x] = bgr[:, x + 1]
    return replace(view, bgr=bgr, ocr_cache={})


class DivisoresTest(unittest.TestCase):
    def test_as_capturas_tem_os_mesmos_divisores(self) -> None:
        posicoes = set()
        for arquivo, spec, _n in CAPTURAS_200_XHR:
            with self.subTest(arquivo=arquivo):
                view = _captura(arquivo)
                lines, words = cf.read_ocr(view, _PAINEL, psm=6)
                from canvas_remote.network_panel import layout_of
                layout = layout_of(_PAINEL, [*lines, *words])
                xs = rl.divisores_da_lista(view, layout)
                self.assertGreaterEqual(len(xs), 6)
                posicoes.add(tuple(xs))
        self.assertEqual(len(posicoes), 1)  # mesma geometria nas quatro capturas

    def test_coerencia_com_o_cabecalho(self) -> None:
        def lay(colunas):
            return NetworkLayout((0, 0, 500, 500), (0, 0, 500, 10), 10, 30, colunas, (0, 30, 500, 500))
        div = [8, 150, 196, 242, 350, 396, 442]
        base = {"nome": (15.0, 30.0), "status": (156.0, 180.0), "tipo": (202.0, 220.0), "hora": (402.0, 430.0)}
        colunas = rl.colunas_por_divisores(lay(base), div)
        from canvas_remote.network_panel import _column_end
        self.assertEqual(_column_end(colunas, "tipo"), 243.0)  # divisor, não "Hora"
        self.assertEqual(_column_end(colunas, "status"), 202.0)  # rótulo seguinte, como antes
        # dois rótulos na mesma célula -> incoerente
        self.assertIsNone(rl.colunas_por_divisores(lay({**base, "iniciador": (210.0, 230.0)}), div))
        # rótulo fora de qualquer célula (antes do primeiro divisor) -> incoerente
        self.assertIsNone(rl.colunas_por_divisores(lay({**base, "nome": (2.0, 6.0)}), div))
        # poucos divisores -> incoerente
        self.assertIsNone(rl.colunas_por_divisores(lay(base), div[:2]))
        # sem Nome -> incoerente
        self.assertIsNone(rl.colunas_por_divisores(lay({k: v for k, v in base.items() if k != "nome"}), div))


class CapturasReaisTest(unittest.TestCase):
    def test_200_xhr_passa_com_qualquer_fundo(self) -> None:
        for arquivo, spec, n in CAPTURAS_200_XHR:
            for fundo in ("claro", "escuro", "pagina"):
                with self.subTest(arquivo=arquivo, fundo=fundo):
                    leitura = _ler(_captura(arquivo, fundo), spec)
                    ys, motivo = rl.avaliar_requisicoes_buscar(leitura, spec)
                    self.assertEqual((motivo, len(ys)), ("ok", n))
                    self.assertTrue(leitura.colunas.startswith("divisores="), leitura.colunas)
                    self.assertNotIn("incoerentes", leitura.colunas)

    def test_perda_do_cabecalho_iniciador_e_tamanho(self) -> None:
        for arquivo, spec, n in CAPTURAS_200_XHR:
            with self.subTest(arquivo=arquivo):
                leitura = _ler(_captura(arquivo, "escuro"), spec, ocr=_sem_palavra("Iniciador", "Tama..."))
                self.assertEqual(rl.avaliar_requisicoes_buscar(leitura, spec)[1], "ok")

    def test_sem_divisores_fica_como_antes_e_nao_aprova(self) -> None:
        """Sem a geometria, a perda do rótulo continua recusada (nunca aprova por aproximação)."""
        view = _sem_divisores(_captura("rede_financeiro_tipo_c75_20261216.png", "escuro"))
        leitura = _ler(view, FIN, ocr=_sem_palavra("Iniciador"))
        self.assertTrue(leitura.colunas.startswith("divisores=incoerentes"), leitura.colunas)
        self.assertEqual(rl.avaliar_requisicoes_buscar(leitura, FIN)[1], "tipo_nao_xhr")

    def test_redirecionamento_continua_redirecionado(self) -> None:
        for fundo in ("claro", "escuro"):
            with self.subTest(fundo=fundo):
                leitura = _ler(_captura("rede_financeiro_302_c20_20261214.png", fundo), FIN)
                self.assertEqual(rl.avaliar_requisicoes_buscar(leitura, FIN)[1], "redirecionado")

    def test_tipo_concreto_diferente_continua_recusado(self) -> None:
        original = cf.read_ocr

        def _fetch(view, panel, psm=6):
            lines, words = original(view, panel, psm=psm)
            return lines, [replace(w, text="fetch") if w.text.strip().lower() == "xhr" and w.center_y > 340 else w
                           for w in words]
        leitura = _ler(_captura("rede_financeiro_tipo_c75_20261216.png", "escuro"), FIN, ocr=_fetch)
        self.assertEqual(rl.avaliar_requisicoes_buscar(leitura, FIN)[1], "leitura_contraditoria")

    def test_nome_de_outro_modulo_continua_recusado(self) -> None:
        leitura = _ler(_captura("rede_financeiro_tipo_c75_20261216.png", "escuro"), ACAD)
        self.assertNotEqual(rl.avaliar_requisicoes_buscar(leitura, ACAD)[1], "ok")


if __name__ == "__main__":
    unittest.main()
