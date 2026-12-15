"""Status e Tipo da busca do Financeiro: redirecionamento x leitura (Tesseract real).

- ``rede_financeiro_tipo_c78_20261215.png`` (15/12/2026, ``rn-299568fd``, captura 78): a parada
  ``tipo_nao_xhr`` com uma única linha ``consultaTesouraria.jsf`` **200 xhr** visível. A página do SIAA à
  esquerda não foi preservada; ela vem da captura real ``rede_financeiro_com_rede_do_academico.png``.
- ``rede_financeiro_302_c20_20261214.png`` (14/12/2026, prova do #75, captura 20): a busca devolveu
  **302** e o Tipo aparece como ``xhr / ...`` (Redirecionamento truncado).

O primeiro precisa passar (falha de OCR), o segundo precisa parar como ``redirecionado`` — nunca
``ok`` e nunca ``tipo_nao_xhr``. As regras continuam estritas: 200 e "xhr" inteiros, nada aproximado.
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

_FIX = Path(__file__).resolve().parent / "canvas_remote" / "fixtures" / "rede_linux"
FIN = next(m for m in cf._MODULES if m["modulo"] == "financeiro")
ACAD = next(m for m in cf._MODULES if m["modulo"] == "academico")
_SW, _SH, _X0, _Y0 = 1919, 838, 1447, 110
_PAINEL = (690, _Y0, 1917, _SH - 4)


def _captura(recorte: str, pagina: bool = True) -> View:
    rec = cv2.imread(str(_FIX / recorte))
    h, w = rec.shape[:2]
    bgr = (cv2.imread(str(_FIX / "rede_financeiro_com_rede_do_academico.png"))[:_SH, :_SW].copy() if pagina
           else np.full((_SH, _SW, 3), 40, np.uint8))
    bgr[_Y0:_Y0 + h, _X0:_X0 + w] = rec
    return View(None, float(_SW), float(_SH), _SW, _SH, bgr, 0, 0, capture_id=1)


def _ler(view: View, spec: dict) -> rl.LeituraLista:
    with patch.object(cf, "_rede", return_value=object()), \
            patch.object(cf, "_panel_box", return_value=_PAINEL), \
            patch.object(cf, "_filter_evidence", return_value=(True, "")):
        return rl.ler_lista(view, spec)


class Captura78De15DezTest(unittest.TestCase):
    """200 xhr real: a releitura das células confirma; com fundo liso nem precisa."""

    def test_com_a_pagina_passa(self) -> None:
        for pagina in (True, False):
            with self.subTest(pagina=pagina):
                leitura = _ler(_captura("rede_financeiro_tipo_c78_20261215.png", pagina), FIN)
                ys, motivo = rl.avaliar_requisicoes_buscar(leitura, FIN)
                self.assertEqual((motivo, len(ys)), ("ok", 1))
                self.assertEqual(leitura.redirecionado, ())

    def test_painel_errado_e_corrigido_pela_celula_real(self) -> None:
        """A página real que causou a falha não foi preservada; o erro do painel é reproduzido trocando
        só o texto lido no Tipo e no Status. A célula é relida pelo Tesseract real na mesma captura."""
        original = cf.read_ocr
        for trocas in ({"xhr": "xhn"}, {"200": "2o0"}, {"xhr": "", "200": ""}):
            def _corrompe(view, panel, psm=6, _t=trocas):
                lines, words = original(view, panel, psm=psm)
                saida = []
                for w in words:
                    if w.center_y > 300 and w.text.strip().lower() in _t:
                        w = replace(w, text=_t[w.text.strip().lower()])
                    saida.append(w)
                return lines, saida
            with self.subTest(trocas=trocas), patch.object(cf, "read_ocr", side_effect=_corrompe), \
                    patch.object(rl, "reler_celula", wraps=rl.reler_celula) as celula:
                leitura = _ler(_captura("rede_financeiro_tipo_c78_20261215.png"), FIN)
                self.assertEqual(rl.avaliar_requisicoes_buscar(leitura, FIN)[1], "ok")
                self.assertEqual(leitura.releitura_celulas, "1/1")
                self.assertEqual(celula.call_count, 2)  # só Status e Tipo da linha de nome exato

    def test_tipo_nao_xhr_continua_quando_a_celula_nao_confirma(self) -> None:
        for lido in ("xhr/...", "xh", "xhrx", "fetch", "", None):
            with self.subTest(lido=lido):
                linha = rl.LinhaLida(361.0, "consultatesouraria.jsf", True, False, 1461.0, False, "xhn",
                                     (1473.0, 355.0, 1585.0, 367.0), "200", (355.0, 367.0))
                layout = type("L", (), {"columns": {"nome": (1455, 1597), "status": (1597, 1642),
                                                    "tipo": (1642, 1689), "iniciador": (1689, 1790)}})()
                with patch.object(rl, "reler_celula", side_effect=["200", lido]):
                    linhas, nota = rl._reler_status_tipo(None, layout, [linha], [361.0], FIN)
                self.assertFalse(rl._tipo_ok(linhas[0], FIN))
                self.assertEqual(nota, "0/1")


class ContradicaoPainelCelulaTest(unittest.TestCase):
    """Revisão do #80: a célula só corrige leitura ilegível; valor concreto diferente recusa a busca."""

    _LAYOUT = type("L", (), {"columns": {"nome": (1455, 1597), "status": (1597, 1642),
                                         "tipo": (1642, 1689), "iniciador": (1689, 1790)}})()

    def _linha(self, status: str, ok_200: bool, tipo: str) -> rl.LinhaLida:
        return rl.LinhaLida(361.0, "consultatesouraria.jsf", ok_200, False, 1461.0, False, tipo,
                            (1473.0, 355.0, 1585.0, 367.0), status, (355.0, 367.0))

    def _reler(self, linha, celulas):
        with patch.object(rl, "reler_celula", side_effect=celulas):
            return rl._reler_status_tipo(None, self._LAYOUT, [linha], [361.0], FIN)

    def _avaliar(self, linhas):
        l = linhas[0]
        leitura = rl.LeituraLista((), (l.y,), tuple(x.y for x in linhas if x.ok_200), (l.y,),
                                  tuple(x.y for x in linhas if rl._tipo_ok(x, FIN)), (),
                                  redirecionado=tuple(x.y for x in linhas if rl._redirecionado(x)),
                                  contraditorio=tuple(x.y for x in linhas if x.contraditoria))
        return rl.avaliar_requisicoes_buscar(leitura, FIN)[1]

    def test_contradicoes_recusam(self) -> None:
        casos = [
            ("404 no painel, 200 na célula", self._linha("404", False, "xhr"), ["200", "xhr"]),
            ("fetch no painel, xhr na célula", self._linha("200", True, "fetch"), ["200", "xhr"]),
            ("200 no painel, 302 na célula", self._linha("200", True, "xhn"), ["302", "xhr"]),
            ("falha no painel, 200 na célula", self._linha("(falha)", False, "xhr"), ["200", "xhr"]),
            ("documento no painel, xhr na célula", self._linha("", False, "documento"), ["200", "xhr"]),
        ]
        for nome, linha, celulas in casos:
            with self.subTest(nome):
                linhas, nota = self._reler(linha, celulas)
                self.assertTrue(linhas[0].contraditoria)
                self.assertEqual(nota, "0/1")
                self.assertEqual(self._avaliar(linhas), "leitura_contraditoria")

    def test_ilegivel_no_painel_e_corrigido(self) -> None:
        for linha in (self._linha("2o0", False, "xhn"), self._linha("", False, ""), self._linha("200xhr", False, "")):
            with self.subTest(status=linha.status, tipo=linha.tipo):
                linhas, nota = self._reler(linha, ["200", "xhr"])
                self.assertFalse(linhas[0].contraditoria)
                self.assertEqual((nota, self._avaliar(linhas)), ("1/1", "ok"))

    def test_celula_ilegivel_nao_contradiz(self) -> None:
        linhas, _n = self._reler(self._linha("404", False, "xhr"), ["4o4", "xhr"])
        self.assertFalse(linhas[0].contraditoria)
        self.assertEqual(self._avaliar(linhas), "sem_200")

    def test_mesmo_valor_nao_contradiz(self) -> None:
        linhas, _n = self._reler(self._linha("200", True, "xhn"), ["200", "xhr"])
        self.assertEqual(self._avaliar(linhas), "ok")


class Captura20Redirecionamento302Test(unittest.TestCase):
    """302 real: estado próprio, antes do Tipo; não vira ok nem tipo_nao_xhr."""

    def test_302_vira_redirecionado(self) -> None:
        for pagina in (True, False):
            with self.subTest(pagina=pagina):
                leitura = _ler(_captura("rede_financeiro_302_c20_20261214.png", pagina), FIN)
                ys, motivo = rl.avaliar_requisicoes_buscar(leitura, FIN)
                self.assertEqual((ys, motivo), ((), "redirecionado"))
                self.assertEqual(leitura.ok_200, ())

    def test_redirecionado_nao_e_200_nem_tipo(self) -> None:
        linha = rl.LinhaLida(361.0, "consultatesouraria.jsf", False, False, 1461.0, False, "xhr/...",
                             None, "302", (355.0, 367.0))
        self.assertTrue(rl._redirecionado(linha))
        self.assertFalse(rl._tipo_ok(linha, FIN))
        for status in ("200", "30", "3021", "402", "3o2", ""):
            with self.subTest(status=status):
                self.assertFalse(rl._redirecionado(rl.LinhaLida(1.0, "", False, False, None, status=status)))

    def test_ordem_nome_antes_do_redirecionamento(self) -> None:
        leitura = rl.LeituraLista((), (361.0,), (), (), (), (), redirecionado=(361.0,))
        self.assertEqual(rl.avaliar_requisicoes_buscar(leitura, FIN)[1], "nome_nao_exato")
        leitura = rl.LeituraLista((), (361.0,), (), (361.0,), (), (), redirecionado=(361.0,))
        self.assertEqual(rl.avaliar_requisicoes_buscar(leitura, FIN)[1], "redirecionado")

    def test_redirecionado_nao_libera_repeticao(self) -> None:
        """Na espera do Buscar, ``redirecionado`` é só mais um motivo: a parada passa pela leitura
        da página (``_aviso_antes_da_parada``) e levanta a mesma RuntimeError da Rede."""
        log = type("Log", (), {"diagnostics": []})()
        with patch.object(cf, "refresh", return_value=None), \
                patch.object(cf, "ensure_deadline"), patch.object(cf, "_pause"), \
                patch.object(rl, "ler_lista", return_value=rl.LeituraLista(
                    (), (361.0,), (), (361.0,), (), (), redirecionado=(361.0,))), \
                patch.object(rl, "ESPERA_LINHA_NOVA_S", 0.0), \
                patch.object(rl, "_aviso_antes_da_parada") as aviso, \
                patch.object(rl, "_parar_com_recorte", side_effect=RuntimeError("rede limpa redirecionado")):
            with self.assertRaisesRegex(RuntimeError, "redirecionado"):
                rl._aguardar_buscar(None, FIN, log, None)
        aviso.assert_called_once()
        self.assertEqual(aviso.call_args.args[3], "redirecionado")


class SemMudancaTest(unittest.TestCase):

    def test_c78_do_75_continua_ok(self) -> None:
        recorte = cv2.imread(str(_FIX / "rede_financeiro_nome_celula_c78.png"))
        bgr = cv2.imread(str(_FIX / "rede_financeiro_com_rede_do_academico.png"))[:_SH, :_SW].copy()
        bgr[_Y0:_Y0 + recorte.shape[0], _X0:_X0 + recorte.shape[1]] = recorte
        leitura = _ler(View(None, float(_SW), float(_SH), _SW, _SH, bgr, 0, 0, capture_id=1), FIN)
        self.assertEqual(rl.avaliar_requisicoes_buscar(leitura, FIN)[1], "ok")

    def test_academico_duas_xhr_sem_releitura(self) -> None:
        img = cv2.imread(str(_FIX / "rede_academico_duas_xhr_buscar.png"))
        h, w = img.shape[:2]
        leitura = rl.ler_lista(View(None, float(w), float(h), w, h, img, 0, 0, capture_id=1), ACAD)
        self.assertEqual(rl.avaliar_requisicoes_buscar(leitura, ACAD)[1], "ok")
        self.assertEqual(leitura.releitura_celulas, "")


if __name__ == "__main__":
    unittest.main()
