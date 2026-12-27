"""Históricos depois de uma queda do servidor (bytes nulos no fim do arquivo, 26/12/2026)."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src import conexao


class AnexarDuravelTest(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.arq = Path(d.name) / "sub" / "h.jsonl"

    def test_cria_e_anexa(self):
        conexao.anexar_duravel(self.arq, "a\n")
        conexao.anexar_duravel(self.arq, "b\nc\n")
        self.assertEqual(self.arq.read_bytes(), b"a\nb\nc\n")

    def test_registro_novo_nao_se_cola_ao_danificado(self):
        self.arq.parent.mkdir()
        self.arq.write_bytes(b"a\n" + b"\0" * 202)
        conexao.anexar_duravel(self.arq, "b\n")
        self.assertEqual(self.arq.read_bytes().split(b"\n"), [b"a", b"\0" * 202, b"b", b""])

    def test_sincroniza_antes_de_voltar(self):
        real, vistos = os.fsync, []
        with patch.object(conexao.os, "fsync", lambda fd: (vistos.append(self.arq.read_bytes()), real(fd))):
            conexao.anexar_duravel(self.arq, "a\n")
        self.assertEqual(vistos, [b"a\n"])


if __name__ == "__main__":
    unittest.main()
