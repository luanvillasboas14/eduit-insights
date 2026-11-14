"""Ciclo de vida do executor Linux: scripts de shell com processos simulados e a trava.

O roteiro de shell (`linux/executor/tests/test_ciclo_vida.sh`) usa Xvfb/chrome falsos e um
servidor HTTP local no lugar do CDP. Aqui ele roda como um único teste: se não houver um `sh`
utilizável (por exemplo, Python do Windows fora do Git Bash), o teste é PULADO com o motivo,
nunca declarado como aprovado.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from canvas_remote import trava_executor

_ROTEIRO = Path(__file__).resolve().parents[1] / "linux" / "executor" / "tests" / "test_ciclo_vida.sh"
_ESPERADOS = 33  # PASS + SKIP; o SKIP do flock real so ocorre fora do Linux


def _shell() -> str | None:
    return shutil.which("dash") or shutil.which("sh")


class RoteiroDeShellTest(unittest.TestCase):
    def test_roteiro_completo_com_processos_simulados(self) -> None:
        shell = _shell()
        if shell is None:
            self.skipTest("sem sh/dash no PATH: o roteiro de ciclo de vida nao foi executado")
        if shutil.which("python") is None:
            self.skipTest("o roteiro usa `python -m http.server` como CDP falso e nao achou `python`")
        resultado = subprocess.run(
            [shell, str(_ROTEIRO)],
            capture_output=True,
            text=True,
            timeout=900,
            check=False,
        )
        saida = resultado.stdout + resultado.stderr
        aprovados = re.findall(r"^PASS (\S+)", saida, flags=re.M)
        pulados = re.findall(r"^SKIP (\S+)", saida, flags=re.M)
        reprovados = re.findall(r"^FAIL (\S+)", saida, flags=re.M)
        self.assertEqual(reprovados, [], saida[-4000:])
        self.assertEqual(resultado.returncode, 0, saida[-4000:])
        self.assertGreaterEqual(len(aprovados) + len(pulados), _ESPERADOS, saida[-4000:])
        if pulados:
            # Pulado nao e aprovado: o motivo fica visivel no relatorio do unittest.
            self.skipTest(f"{len(aprovados)} aprovados; pulados no roteiro: {pulados}")


class TravaDoExecutorTest(unittest.TestCase):
    def test_main_publica_o_fd_da_trava_para_o_supervisor(self) -> None:
        with tempfile.TemporaryDirectory() as estado, patch.dict(os.environ, {"SIAA_STATE_DIR": estado}, clear=False):
            os.environ.pop("SIAA_LOCK_FD", None)
            chamadas: list[list[str]] = []
            with patch.object(trava_executor.os, "execvp", side_effect=lambda cmd, args: chamadas.append(list(args))):
                trava_executor.main(["--", "sh", "-c", "true"])
            fd_txt = os.environ.get("SIAA_LOCK_FD", "")
            self.assertTrue(fd_txt.isdigit(), fd_txt)
            self.assertEqual(chamadas, [["sh", "-c", "true"]])
            self.assertTrue(os.get_inheritable(int(fd_txt)))  # o supervisor recebe o exec com o fd
            # Enquanto o fd está aberto, o executor não sobe duas vezes.
            self.assertEqual(trava_executor.main(["--", "true"]), 3)
            trava_executor.liberar(int(fd_txt))
            os.environ.pop("SIAA_LOCK_FD", None)

    def test_prova_exclusiva_nao_deixa_o_fd_herdavel(self) -> None:
        if not os.path.isdir("/proc/self/fd"):
            self.skipTest("sem /proc/self/fd: nao da para listar os fds herdaveis neste sistema")
        with tempfile.TemporaryDirectory() as estado:
            raiz = Path(estado)
            with trava_executor.prova_exclusiva(raiz):
                lock = str(trava_executor.caminho_prova(raiz))
                donos = []
                for nome in os.listdir("/proc/self/fd"):
                    try:
                        if os.readlink(f"/proc/self/fd/{nome}") == lock:
                            donos.append(int(nome))
                    except OSError:
                        continue
                self.assertEqual(len(donos), 1, donos)
                self.assertFalse(os.get_inheritable(donos[0]))


if __name__ == "__main__":
    unittest.main()
