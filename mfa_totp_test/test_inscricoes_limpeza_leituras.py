"""Confirmação da limpeza da Rede por número de leituras (01/12/2026, rn-2b99d321).

Cada leitura (captura + OCR do painel) leva 2,8–3,6 s no Edge remoto; a janela antiga de 6 s só
cabia duas, e uma única leitura não-vazia logo depois do clique derrubava a coleta. Agora: até
``LEITURAS_LIMPEZA`` leituras, duas "vazia" seguidas obrigatórias, e registro sanitizado por leitura.
Capturas reais (só DevTools), leituras lentas simuladas no relógio. Sem navegador.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2

from canvas_remote import collect_flow as cf
from canvas_remote import rede_limpa as rl
from canvas_remote.canvas_actions import RunLog, View

_FIX = Path(__file__).resolve().parent / "canvas_remote" / "fixtures" / "rede_linux"
INSC = cf._inscricoes.SPEC
_CACHE: dict[str, object] = {}


def _vista(nome: str, *, sem_indicador: bool = False) -> View:
    if nome not in _CACHE:
        _CACHE[nome] = cv2.imread(str(_FIX / nome))
    bgr = _CACHE[nome].copy()
    if sem_indicador:
        bgr[500:650, 1449:1915] = 255  # quadro em transição: área da lista ainda sem o indicador
    h, w = bgr.shape[:2]
    return View(None, float(w), float(h), w, h, bgr, 0, 0, capture_id=1)


def VAZIA():
    return _vista("rede_inscricoes_vazia_indicador.png")


def TRANSICAO():
    return _vista("rede_inscricoes_vazia_indicador.png", sem_indicador=True)


def ACUMULADA():
    return _vista("rede_inscricoes_acumulada.png")


def VAZIA_F5():
    return _vista("rede_inscricoes_vazia_apos_f5.png")


class _Relogio:
    """Cada leitura "dura" ``dur`` segundos (captura lenta, como sob carga)."""

    def __init__(self, dur: float) -> None:
        self.t, self.dur = 1000.0, dur

    def __call__(self) -> float:
        return self.t

    def pausa(self, s, _d=None) -> None:
        self.t += max(s, 0.0)

    def refresh(self, telas):
        def _r(_page):
            self.t += self.dur
            return next(telas)
        return _r


def _limpar(sequencia, dur: float = 4.5):
    relogio = _Relogio(dur)
    telas = iter(sequencia)
    log, cliques = RunLog(), []
    with patch.object(cf, "refresh", side_effect=relogio.refresh(telas)), \
            patch.object(cf, "click_shot", side_effect=lambda _v, x, y, **k: cliques.append((x, y))), \
            patch.object(cf, "_pause", relogio.pausa), patch.object(rl.time, "perf_counter", relogio):
        inicio = relogio.t
        try:
            resultado = rl.limpar_rede(None, INSC, log, None)
        except RuntimeError as exc:
            resultado = str(exc)
    leituras = [n for n in log.diagnostics if n.startswith("rede_limpa leitura fase=limpeza")]
    return resultado, leituras, cliques, relogio.t - inicio


class ConfirmacaoPorLeiturasTest(unittest.TestCase):
    def test_devtools_recem_aberto_com_leitura_em_transicao_e_lenta(self) -> None:
        # O caso de rn-2b99d321: lista já vazia, uma leitura sem o indicador logo depois do clique e
        # leituras de 4,5 s. Na janela antiga de 6 s cabiam só duas leituras; agora a terceira confirma.
        resultado, leituras, cliques, decorrido = _limpar([VAZIA(), TRANSICAO(), VAZIA(), VAZIA()])
        self.assertEqual(resultado, 0)
        self.assertEqual(len(leituras), 3)
        self.assertEqual(len(cliques), 1)
        self.assertGreater(decorrido, 6.0)

    def test_requisicoes_antigas_limpas_confirmadas_pelo_rodape(self) -> None:
        resultado, leituras, cliques, _ = _limpar([ACUMULADA(), VAZIA_F5(), VAZIA_F5()])
        self.assertEqual((resultado, len(leituras), len(cliques)), (3, 2, 1))
        self.assertIn("evidencia=rodape_zero", leituras[0])

    def test_vazia_intercalada_exige_duas_seguidas(self) -> None:
        resultado, leituras, _c, _t = _limpar([VAZIA(), VAZIA(), TRANSICAO(), VAZIA(), VAZIA()])
        self.assertEqual((resultado, len(leituras)), (0, 4))

    def test_nunca_vazia_duas_vezes_seguidas_nao_confirma(self) -> None:
        seq = [VAZIA(), VAZIA(), TRANSICAO(), VAZIA(), TRANSICAO(), VAZIA()]
        resultado, leituras, _c, _t = _limpar(seq)
        self.assertEqual(resultado, "rede limpa limpeza nao confirmada")
        self.assertEqual(len(leituras), rl.LEITURAS_LIMPEZA)

    def test_linhas_que_nao_somem_param_em_duas_leituras(self) -> None:
        resultado, leituras, cliques, _ = _limpar([ACUMULADA(), ACUMULADA(), ACUMULADA()] + [ACUMULADA()] * 5)
        self.assertEqual((resultado, len(leituras), len(cliques)), ("rede limpa limpeza malsucedida", 2, 1))

    def test_sem_evidencia_positiva_nao_confirma(self) -> None:
        resultado, leituras, _c, _t = _limpar([VAZIA()] + [TRANSICAO()] * 6)
        self.assertEqual(resultado, "rede limpa sem indicador")
        self.assertEqual(len(leituras), rl.LEITURAS_LIMPEZA)

    def test_prazo_da_coleta_continua_valendo(self) -> None:
        relogio = _Relogio(4.5)
        telas = iter([VAZIA()] + [TRANSICAO()] * 6)
        with patch.object(cf, "refresh", side_effect=relogio.refresh(telas)), patch.object(cf, "click_shot"), \
                patch.object(cf, "_pause", relogio.pausa), patch.object(rl.time, "perf_counter", relogio), \
                patch.object(cf.time, "perf_counter", relogio):
            with self.assertRaisesRegex(RuntimeError, "tempo esgotado"):
                rl.limpar_rede(None, INSC, RunLog(), relogio.t + 8.0)


class RegistroSanitizadoTest(unittest.TestCase):
    _FORMATO = re.compile(
        r"^rede_limpa leitura fase=limpeza n=\d+ t=\d+\.\ds dur=\d+\.\ds linhas=(\d+|ilegivel) "
        r"evidencia=(indicador|rodape_zero|nenhuma|ilegivel) estado=[a-z_]+$")

    def test_cada_leitura_tem_so_campos_sanitizados(self) -> None:
        _r, leituras, _c, _t = _limpar([ACUMULADA(), TRANSICAO(), VAZIA(), VAZIA()])
        self.assertEqual(len(leituras), 3)
        for linha in leituras:
            self.assertRegex(linha, self._FORMATO)
            for proibido in ("wsvcon", "siaa", "cookie", "curl", "viewstate", "jsessionid"):
                self.assertNotIn(proibido, linha.lower())
        self.assertIn("evidencia=nenhuma estado=sem_indicador", leituras[0])
        self.assertIn("dur=4.5s", leituras[1])


if __name__ == "__main__":
    unittest.main()
