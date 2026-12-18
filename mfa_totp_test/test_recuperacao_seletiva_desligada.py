"""Guarda: a recuperação seletiva continua só decisão, desligada das ações reais.

Nenhum módulo do executor a importa, e ela não importa nada que execute ação (login, navegador,
processos, rede). Ligar exige mudar este teste junto, com prova supervisionada e aval explícito.
"""
from __future__ import annotations

import ast
import unittest
from pathlib import Path

PASTA = Path(__file__).resolve().parent / "canvas_remote"
MODULO = PASTA / "recuperacao_seletiva.py"
PERMITIDOS = {"__future__", "copy", "dataclasses"}


class DesligadaTest(unittest.TestCase):
    def test_nenhum_modulo_do_executor_a_importa(self):
        for arq in sorted(PASTA.rglob("*.py")) + sorted(PASTA.parent.glob("*.py")):
            if arq == MODULO or arq.name.startswith("test_"):
                continue
            arvore = ast.parse(arq.read_text(encoding="utf-8", errors="replace"))
            for no in ast.walk(arvore):
                nomes = []
                if isinstance(no, ast.Import):
                    nomes = [a.name for a in no.names]
                elif isinstance(no, ast.ImportFrom):
                    nomes = [no.module or ""] + [a.name for a in no.names]
                self.assertFalse(any("recuperacao_seletiva" in n for n in nomes), f"{arq.name} importa")

    def test_a_maquina_nao_importa_acao_real(self):
        arvore = ast.parse(MODULO.read_text(encoding="utf-8"))
        importados = set()
        for no in ast.walk(arvore):
            if isinstance(no, ast.Import):
                importados |= {a.name.split(".")[0] for a in no.names}
            elif isinstance(no, ast.ImportFrom):
                importados.add((no.module or "").split(".")[0])
        self.assertLessEqual(importados, PERMITIDOS, importados - PERMITIDOS)


if __name__ == "__main__":
    unittest.main()
