"""Reinício do servidor: o executor volta sozinho, sem perder o registro da execução iniciada."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from canvas_remote import renovador as rv

RAIZ = Path(__file__).resolve().parents[1]


class ReinicioAutomaticoTest(unittest.TestCase):
    def test_compose_religa_e_respeita_parada_manual(self):
        linhas = (RAIZ / "linux/executor/compose.yml").read_text(encoding="utf-8").splitlines()
        self.assertEqual([x.strip() for x in linhas if x.strip().startswith("restart:")], ["restart: unless-stopped"])

    @unittest.skipIf(sys.platform == "win32", "fsync de diretório só existe no Linux")
    def test_registro_chega_ao_disco_com_o_diretorio(self):
        ordem = []
        fsync, replace = os.fsync, os.replace

        def _fsync(fd):
            ordem.append("dir" if os.path.isdir(f"/proc/self/fd/{fd}") else "arquivo")
            fsync(fd)

        def _replace(a, b):
            ordem.append("replace")
            replace(a, b)

        with tempfile.TemporaryDirectory() as d, mock.patch.object(os, "fsync", _fsync), \
                mock.patch.object(os, "replace", _replace):
            rv.gravar_atomico(Path(d) / "atual.json", "{}")
        self.assertEqual(ordem, ["arquivo", "replace", "dir"])


if __name__ == "__main__":
    unittest.main()
