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

    def test_conteiner_e_rede_ficam_fora_da_limpeza_do_easypanel(self):
        # `docker system prune --all --filter label!=keep=true` só poupa o que tiver exatamente keep=true.
        texto = (RAIZ / "linux/executor/compose.yml").read_text(encoding="utf-8")
        servico, resto = texto.split("\nnetworks:\n")
        self.assertIn('\n    labels:\n      keep: "true"\n', servico)
        self.assertIn('  default:\n    labels:\n      keep: "true"\n', resto)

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

    def _voltar(self, log, progresso="ok"):
        ex, chamadas = "rn-" + "a" * 32, []

        class Api:
            def progresso(self, i, etapa):
                chamadas.append(etapa)
                return progresso

            def interrompida(self, i, motivo):
                chamadas.append(motivo)
                return "ok"

        with tempfile.TemporaryDirectory() as d:
            dep = rv.Dependencias(api=Api(), diretorio=Path(d), executor_id="b" * 32, trava_livre=lambda: True,
                                  iniciar=lambda *a: self.fail("nenhuma prova pode iniciar"))
            r = rv.Renovador(dep)
            r.gravar_atual({"execucao_id": ex, "fase": "em_execucao"})
            if log is not None:
                (Path(d) / f"{ex}.log").write_text(log, encoding="utf-8")
            self.assertTrue(r.resolver_pendente())
            self.assertIsNone(r.ler_atual())
        return chamadas

    def test_reenvia_as_etapas_do_log_antes_da_interrupcao(self):
        log = "t=0.1s chrome ja_ativo\nt=0.1s login remoto\n2026-12-28T10:30:31 t=7.8s intencao credencial senha local\n"
        chamadas = self._voltar(log)
        self.assertEqual(chamadas[-1], "reinicio_executor")
        self.assertEqual((chamadas[0], set(chamadas[1:-1])), ("navegador", {"login_local", "credenciais_enviadas"}))

    def test_sem_credencial_no_log_nao_inventa_credencial(self):
        self.assertEqual(self._voltar("t=0.1s chrome ja_ativo\n"), ["navegador", "reinicio_executor"])
        self.assertEqual(self._voltar(None), ["reinicio_executor"])

    def test_api_ja_encerrou_ou_fora_segue_para_a_interrupcao(self):
        for r in ("encerrada", "falha"):
            self.assertEqual(self._voltar("t=0.1s chrome ja_ativo\nt=0.1s login remoto\n", r), ["navegador", "reinicio_executor"])


if __name__ == "__main__":
    unittest.main()
