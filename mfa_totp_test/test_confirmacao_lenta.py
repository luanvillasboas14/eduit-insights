"""Leitura válida da Rede que esgota a janela de 20 s ganha uma confirmação (rn-ec45a913, 10/12/2026)."""

from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from canvas_remote import collect_flow as cf
from canvas_remote import rede_limpa as rl


class _Log:
    def __init__(self) -> None:
        self.diagnostics: list[str] = []
        self.recoveries: list[str] = []


class _Leitura:
    modulo = (1,)
    releitura = releitura_celulas = colunas = ""


class ConfirmacaoLentaTest(unittest.TestCase):
    def rodar(self, leituras, ligada="1", dur=26.8, modulo="financeiro"):
        """``leituras``: posições lidas em cada captura (``()`` = nada válido). Cada uma leva ``dur`` s."""
        rel, feitas = [0.0], []

        def ler(_view, _spec):
            rel[0] += dur
            feitas.append(leituras[min(len(feitas), len(leituras) - 1)])
            return _Leitura()

        def buscar(_l, _spec):
            return (feitas[-1], "ok" if feitas[-1] else "sem_requisicao")

        def unica(_l, _regra):
            return (feitas[-1][0] if feitas[-1] else None, "ok" if feitas[-1] else "sem_requisicao")

        with patch.dict(os.environ, {rl.CONFIRMACAO_LENTA_ENV: ligada}), \
                patch.object(rl.time, "perf_counter", lambda: rel[0]), \
                patch.object(rl, "ler_lista", ler), patch.object(rl, "avaliar_requisicoes_buscar", buscar), \
                patch.object(rl, "avaliar_requisicao_unica", unica), \
                patch.object(rl, "_desselecionar_se_preciso", lambda *a: False), \
                patch.object(rl, "_aviso_antes_da_parada", lambda *a: None), \
                patch.object(rl, "_regra", lambda _s: (None, None)), \
                patch.object(rl, "recorte_da_lista", lambda *a, **k: None), \
                patch.object(cf, "refresh", lambda _p: object()), patch.object(cf, "ensure_deadline", lambda _d: None), \
                patch.object(cf, "_pause", lambda s, _d=None: rel.__setitem__(0, rel[0] + s)):
            spec = {"modulo": modulo}
            try:
                return rl.aguardar_requisicao_nova(None, spec, _Log(), None), len(feitas)
            except RuntimeError as exc:
                return str(exc), len(feitas)

    def test_desligada_para_como_em_10_12(self) -> None:
        self.assertEqual(self.rodar([(300.0,)], ligada=""), ("rede limpa ok", 1))

    def test_ligada_confirma_com_a_segunda_leitura(self) -> None:
        for modulo in ("financeiro", "academico", "inscricoes"):
            with self.subTest(modulo=modulo):
                linha, n = self.rodar([(300.0,)], modulo=modulo)
                self.assertIsInstance(linha, rl.LinhaNova)
                self.assertEqual(n, 2)

    def test_posicao_diferente_para_sem_terceira_leitura(self) -> None:
        self.assertEqual(self.rodar([(300.0,), (900.0,)]), ("rede limpa ok", 2))

    def test_leitura_invalida_nao_ganha_tempo(self) -> None:
        self.assertEqual(self.rodar([()]), ("rede limpa sem requisicao", 1))

    def test_segunda_leitura_invalida_para(self) -> None:
        self.assertEqual(self.rodar([(300.0,), ()]), ("rede limpa sem requisicao", 2))


if __name__ == "__main__":
    unittest.main()
