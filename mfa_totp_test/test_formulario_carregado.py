"""Formulário com aluno carregado antes do Buscar (07/12/2026, prova p64 e rn-b6a08018).

Fato: a aba Consulta Acadêmica mostrava um aluno carregado — "Limpar" sem "Buscar" — e a coleta
parava em ``buscar ausente``. Agora, depois de abrir a Rede e antes de limpá-la, ``_garantir_buscar``:
- "Buscar" visível → nada muda;
- só o "Limpar" DA PÁGINA → um clique, espera curta (dentro do prazo global) pelo "Buscar";
- "Buscar" não reaparece → para (``formulario carregado``), sem segundo clique;
- "Limpar" só no DevTools (ou borda do DevTools indefinida) → nada é clicado.

Capturas reais: ``formulario_linux/academico_aberta_depois_da_recusa.png`` (formulário vazio com
"Buscar", DevTools na Rede), ``formulario_linux/botao_limpar_formulario.png`` (só o botão "Limpar" do
formulário carregado de 07/12, sem o seletor ao lado) e o DevTools de
``rede_linux/rede_inscricoes_vazia_indicador.png`` (dica "Limpar" visível). Tesseract real; só
cliques e relógio são simulados. Sem navegador, sem SIAA.
"""

from __future__ import annotations

import time
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

from canvas_remote import canvas_actions as ca
from canvas_remote import collect_flow as cf
from canvas_remote import rede_limpa as rl
from canvas_remote.canvas_actions import RunLog, View

_FIX = Path(__file__).resolve().parent / "canvas_remote" / "fixtures"
ACAD = next(m for m in cf._MODULES if m["modulo"] == "academico")
# Botão "Buscar" na captura real (x 840–914, y 259–282).
_BUSCAR_CAIXA = (836, 256, 918, 285)
_CACHE: dict[str, np.ndarray] = {}


def _img(rel: str) -> np.ndarray:
    if rel not in _CACHE:
        img = cv2.imread(str(_FIX / rel))
        assert img is not None, rel
        _CACHE[rel] = img
    return _CACHE[rel].copy()


def _view(bgr: np.ndarray) -> View:
    h, w = bgr.shape[:2]
    return View(None, float(w), float(h), w, h, bgr, 0, 0)


def _vazio() -> np.ndarray:
    return _img("formulario_linux/academico_aberta_depois_da_recusa.png")


def _sem_buscar() -> np.ndarray:
    bgr = _vazio()
    x0, y0, x1, y1 = _BUSCAR_CAIXA
    bgr[y0:y1, x0:x1] = 255
    return bgr


def _so_limpar() -> np.ndarray:
    bgr = _sem_buscar()
    botao = _img("formulario_linux/botao_limpar_formulario.png")
    h, w = botao.shape[:2]
    bgr[256:256 + h, 838:838 + w] = botao
    return bgr


def _limpar_so_no_devtools() -> np.ndarray:
    bgr = _sem_buscar()
    devtools = _img("rede_linux/rede_inscricoes_vazia_indicador.png")
    bgr[83:, 1447:] = devtools[83:, 1447:]
    return bgr


class _Base(unittest.TestCase):
    def rodar(self, telas: list[np.ndarray], *, deadline: float | None = None, espera: float = 1.0):
        fila = [_view(t) for t in telas]
        self.cliques: list[tuple[float, float]] = []

        def proxima(_page):
            return fila.pop(0) if len(fila) > 1 else fila[0]

        self.log = RunLog()
        with patch.object(cf, "refresh", side_effect=proxima), patch.object(ca, "refresh", side_effect=proxima), \
                patch.object(cf, "click_shot", side_effect=lambda _v, x, y, *a, **k: self.cliques.append((x, y))), \
                patch.object(cf, "ESPERA_BUSCAR_APOS_LIMPAR_S", espera):
            try:
                cf._garantir_buscar(None, ACAD, self.log, deadline)
                self.erro = None
            except Exception as exc:  # noqa: BLE001
                self.erro = exc

    def notas(self) -> list[str]:
        return [d for d in self.log.diagnostics if d.startswith("formulario ")]


class BuscarDisponivelTest(_Base):
    def test_buscar_visivel_nada_e_clicado(self) -> None:
        self.rodar([_vazio()])
        self.assertIsNone(self.erro)
        self.assertEqual(self.cliques, [])
        self.assertEqual(self.notas(), ["formulario modulo=academico estado=buscar_disponivel"])


class SoLimparNoFormularioTest(_Base):
    def test_um_clique_no_limpar_da_pagina_e_buscar_volta(self) -> None:
        self.rodar([_so_limpar(), _vazio()])
        self.assertIsNone(self.erro)
        self.assertEqual(len(self.cliques), 1)
        x, y = self.cliques[0]
        self.assertTrue(838 <= x <= 925 and 256 <= y <= 286, self.cliques)
        self.assertEqual(self.notas(), [
            "formulario modulo=academico estado=carregado limpar=pagina",
            "formulario modulo=academico resultado=buscar_disponivel",
        ])
        self.assertIn("formulario academico limpo", self.log.recoveries)


class LimparSoNoDevtoolsTest(_Base):
    def test_limpar_do_devtools_nao_e_clicado(self) -> None:
        v = _view(_limpar_so_no_devtools())
        # O risco existe: a caixa antiga (_content_box) acha o "Limpar" do DevTools.
        antigo = cf._button(v, cf._LIMPAR)
        self.assertIsNotNone(antigo)
        self.assertGreater(antigo.box_left, 1440)
        caixa = cf._caixa_da_pagina(v)
        self.assertIsNotNone(caixa)
        self.assertLess(caixa[2], 1448)
        self.rodar([_limpar_so_no_devtools()])
        self.assertIsNone(self.erro)
        self.assertEqual(self.cliques, [])
        self.assertEqual(self.notas(), ["formulario modulo=academico estado=sem_buscar limpar=ausente_na_pagina"])

    def test_sem_rede_nada_e_clicado(self) -> None:
        bgr = _so_limpar()
        bgr[83:, 1447:] = 255  # DevTools ausente: borda indefinida
        self.rodar([bgr])
        self.assertEqual(self.cliques, [])
        self.assertEqual(self.notas(), ["formulario modulo=academico estado=sem_buscar limpar=borda_devtools_indefinida"])


class BuscarNaoReapareceTest(_Base):
    def test_para_sem_segundo_clique(self) -> None:
        self.rodar([_so_limpar()], espera=0.5)
        self.assertIsInstance(self.erro, RuntimeError)
        self.assertEqual(str(self.erro), "formulario carregado")
        self.assertEqual(len(self.cliques), 1)
        self.assertEqual(self.notas()[-1], "formulario modulo=academico resultado=buscar_nao_reapareceu pagina=sem_aviso")


class PrazoGlobalTest(_Base):
    def test_prazo_esgotado_antes_nada_e_clicado(self) -> None:
        self.rodar([_so_limpar()], deadline=time.perf_counter() - 1)
        self.assertIsNotNone(self.erro)
        self.assertEqual(self.cliques, [])

    def test_espera_nunca_passa_do_prazo_global(self) -> None:
        inicio = time.perf_counter()
        self.rodar([_so_limpar()], deadline=time.perf_counter() + 6, espera=60)
        self.assertIsNotNone(self.erro)
        self.assertEqual(len(self.cliques), 1)
        self.assertLess(time.perf_counter() - inicio, 20)


class OrdemDasEtapasTest(unittest.TestCase):
    def test_formulario_depois_da_rede_e_antes_da_limpeza(self) -> None:
        ordem: list[str] = []

        def marca(nome, retorno=None):
            def f(*_a, **_k):
                ordem.append(nome)
                return retorno
            return f

        with patch.object(cf, "open_consulta", marca("menu")), patch.object(cf, "_confirmar_modulo", marca("confirmacao")), \
                patch.object(cf, "open_rede", marca("rede")), patch.object(cf, "_garantir_buscar", marca("formulario")), \
                patch.object(cf, "_limpar_antes_do_buscar", marca("limpeza")), \
                patch.object(cf, "_buscar_requisicao_nova", marca("busca", "linha")), \
                patch.object(cf, "copy_request_bash", marca("copia", {})):
            cf._coletar_modulo(None, ACAD, RunLog(), time.perf_counter() + 300)
        self.assertEqual(ordem, ["menu", "confirmacao", "rede", "formulario", "limpeza", "busca", "copia"])


class BordaDoDevtoolsTest(unittest.TestCase):
    def test_borda_na_captura_real(self) -> None:
        v = _view(_vazio())
        borda = rl.borda_esquerda_devtools(v, cf._rede(v))
        self.assertIsNotNone(borda)
        self.assertTrue(1430 <= borda <= 1447, borda)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
