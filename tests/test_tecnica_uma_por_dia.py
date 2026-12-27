"""Desconexão persistente: com a opção, a repetição no mesmo dia só vale no primeiro dia do problema."""

from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from src import renovacao
from tests.test_autonomia_abertura import ok
from tests import test_classificacao_tecnica_sequencias as seq

DIAS = (17, 18, 19, 20, 21, 23, 24)  # 22 é domingo


class TecnicaUmaPorDiaTest(seq.SequenciasTest):
    def _semana(self, ligada: bool, resultados=lambda i: [seq.C125] * 4, dias=DIAS):
        real = os.environ.get

        def get(nome, padrao=None):  # o simulador recria o ambiente a cada dia
            return ("1" if ligada else "0") if nome == renovacao.TECNICA_UMA_POR_DIA_ENV else real(nome, padrao)

        with patch.object(renovacao.os.environ, "get", get):
            return [self.dia_com(resultados(i), novo=i == 0, dia=d) for i, d in enumerate(dias)]

    def test_persistente(self):
        self.assertEqual([d["execs"] for d in self._semana(True)], [2, 1, 1, 1, 1, 1, 0])

    def test_desligada_nao_muda(self):
        self.assertEqual([d["execs"] for d in self._semana(False)], [2, 2, 2, 2, 2, 2, 0])

    def test_transitoria_recupera_no_mesmo_dia(self):
        d = self._semana(True, lambda i: [seq.C125, ok()], DIAS[:1])[0]
        self.assertEqual(d["execs"], 2)
        self.assertTrue(all(d["pronto"].values()))

    def test_recupera_no_dia_seguinte(self):
        d = self._semana(True, lambda i: [[seq.C125, seq.C125], [ok()]][i], DIAS[:2])[1]
        self.assertEqual(d["execs"], 1)
        self.assertTrue(all(d["pronto"].values()))


for _nome in [n for n in dir(seq.SequenciasTest) if n.startswith("test_")]:
    setattr(TecnicaUmaPorDiaTest, _nome, None)  # só o simulador é herdado


if __name__ == "__main__":
    unittest.main()
