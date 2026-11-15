"""Adaptadores do executor Linux. Não abre navegador nem lê cofre real."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from canvas_remote.canvas_actions import comando_clipboard
from canvas_remote.diagnostico_executor import faltando, host_da_pagina
from canvas_remote.prova_sessao import argumentos_prova, comando_navegador, main
from canvas_remote.trava_executor import adquirir
from remoteapp_dpi import CaptureContext, exigir_windows, hit_to_screen_point
from secret_files import ler_texto, recusar_dpapi


class ExecutorLinuxTest(unittest.TestCase):
    def test_clipboard_separa_windows_e_linux(self) -> None:
        self.assertEqual(comando_clipboard("ler", "win32")[0], "powershell")
        self.assertEqual(comando_clipboard("ler", "linux")[:3], ["xclip", "-selection", "clipboard"])
        self.assertIn("-o", comando_clipboard("ler", "linux"))
        self.assertNotIn("powershell", comando_clipboard("limpar", "linux"))

    def test_limpeza_da_area_de_transferencia_nao_herda_a_saida(self) -> None:
        from canvas_remote import canvas_actions

        chamadas = []
        with patch.object(canvas_actions.sys, "platform", "linux"), patch.object(
            canvas_actions.subprocess, "run", side_effect=lambda *a, **k: chamadas.append((a, k))
        ):
            canvas_actions.clear_clipboard()
        self.assertEqual(len(chamadas), 1)
        args, kwargs = chamadas[0]
        self.assertEqual(args[0], ["xclip", "-selection", "clipboard", "-i"])
        self.assertEqual(kwargs["input"], "limpo")
        self.assertIs(kwargs["stdout"], canvas_actions.subprocess.DEVNULL)
        self.assertIs(kwargs["stderr"], canvas_actions.subprocess.DEVNULL)

    def test_launcher_preserva_o_powershell(self) -> None:
        windows = comando_navegador("win32", Path("abrir.ps1"), Path("abrir.sh"))
        linux = comando_navegador("linux", Path("abrir.ps1"), Path("abrir.sh"))
        self.assertEqual(windows[0], "powershell")
        self.assertEqual(linux[:2], ["sh", "abrir.sh"])

    def test_arquivo_local_nao_aceita_dpapi(self) -> None:
        with self.assertRaises(OSError):
            recusar_dpapi(b"\x01\x00\x00\x00resto")
        with tempfile.TemporaryDirectory() as pasta:
            caminho = Path(pasta) / "senha"
            caminho.write_text("segredo-ficticio\n", encoding="utf-8")
            self.assertEqual(ler_texto(Path(pasta), "senha"), "segredo-ficticio")
            (Path(pasta) / "totp.dpapi").write_bytes(b"abc")
            with self.assertRaises(OSError):
                ler_texto(Path(pasta), "totp.dpapi")

    def test_arquivo_totp_decodifica_base32(self) -> None:
        from login_password_store import load_password_utf8
        from protected_store import has_stored_secret, load_secret_bytes
        from totp_algorithm import totp_at
        from win_dpapi import dpapi_supported

        base32 = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
        invalida = "NAO-E-BASE32!!!"
        with tempfile.TemporaryDirectory() as pasta:
            raiz = Path(pasta)
            ambiente = {"SIAA_SECRET_DIR": pasta}
            with (
                patch("secret_files.sys.platform", "linux"),
                patch.dict(os.environ, ambiente),
            ):
                (raiz / "totp").write_text(" \n", encoding="utf-8")
                self.assertFalse(has_stored_secret())
                with self.assertRaises(OSError):
                    load_secret_bytes()
                (raiz / "totp").write_text(invalida + "\n", encoding="utf-8")
                self.assertFalse(has_stored_secret())
                with self.assertRaises(OSError) as erro:
                    load_secret_bytes()
                self.assertNotIn(invalida, str(erro.exception))
                (raiz / "totp").write_text("GEZD-GNBV GY3TQOJQGEZDGNBVGY3TQOJQ\n", encoding="utf-8")
                chave = load_secret_bytes()
                self.assertEqual(chave, b"12345678901234567890")
                self.assertEqual(totp_at(chave, 59), "287082")
                self.assertTrue(has_stored_secret())
                (raiz / "senha").write_text("segredo-ficticio\n", encoding="utf-8")
                self.assertEqual(load_password_utf8(), "segredo-ficticio")
            if dpapi_supported():
                with self.assertRaises(FileNotFoundError):
                    load_secret_bytes(raiz)
            else:
                with self.assertRaisesRegex(OSError, "DPAPI"):
                    load_secret_bytes(raiz)
            self.assertFalse(has_stored_secret(raiz))

    def test_diretorio_linux_nao_e_consultado_no_windows(self) -> None:
        from secret_files import diretorio_segredos

        with patch.dict(os.environ, {"SIAA_SECRET_DIR": "C:\\segredos"}):
            if sys.platform == "win32":
                self.assertIsNone(diretorio_segredos())

    def test_api_de_tela_continua_exclusiva(self) -> None:
        import remoteapp_dpi as dpi

        ctx = CaptureContext(0, (0, 0, 20, 10), 20, 10, 1.0)
        self.assertEqual(hit_to_screen_point(ctx, 3, 4), (3, 4))
        original = dpi._WIN32_OK
        dpi._WIN32_OK = False
        try:
            with self.assertRaisesRegex(RuntimeError, "Windows apenas"):
                exigir_windows()
        finally:
            dpi._WIN32_OK = original

    def test_trava_impede_segunda_execucao(self) -> None:
        with tempfile.TemporaryDirectory() as pasta:
            ambiente = dict(os.environ)
            ambiente["SIAA_STATE_DIR"] = pasta
            ambiente["PYTHONPATH"] = str(Path(__file__).resolve().parents[0])
            codigo = (
                "import os, time\n"
                "from pathlib import Path\n"
                "from canvas_remote.trava_executor import adquirir\n"
                "adquirir(Path(os.environ['SIAA_STATE_DIR']) / 'executor.lock')\n"
                "print('trava=ativa', flush=True)\n"
                "time.sleep(30)\n"
            )
            primeiro = subprocess.Popen(
                [sys.executable, "-c", codigo],
                cwd=str(Path(__file__).resolve().parents[0]),
                env=ambiente,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            try:
                linha = primeiro.stdout.readline() if primeiro.stdout is not None else ""
                self.assertIn("trava=ativa", linha)
                segundo = subprocess.run(
                    [sys.executable, "-c", "import os\nfrom pathlib import Path\nfrom canvas_remote.trava_executor import adquirir\ntry:\n adquirir(Path(os.environ['SIAA_STATE_DIR']) / 'executor.lock')\nexcept RuntimeError:\n raise SystemExit(3)\n"],
                    cwd=str(Path(__file__).resolve().parents[0]),
                    env=ambiente,
                    capture_output=True,
                    text=True,
                    timeout=15,
                )
                self.assertEqual(segundo.returncode, 3)
            finally:
                primeiro.kill()
                primeiro.wait(timeout=10)

    def test_duas_provas_nao_correm_juntas(self) -> None:
        with tempfile.TemporaryDirectory() as pasta:
            ambiente = dict(os.environ)
            ambiente["SIAA_STATE_DIR"] = pasta
            ambiente["PYTHONPATH"] = str(Path(__file__).resolve().parents[0])
            segurar = (
                "from canvas_remote.trava_executor import prova_exclusiva\n"
                "import time\n"
                "with prova_exclusiva():\n"
                "    print('prova=ativa', flush=True)\n"
                "    time.sleep(30)\n"
            )
            primeiro = subprocess.Popen(
                [sys.executable, "-c", segurar],
                cwd=str(Path(__file__).resolve().parents[0]),
                env=ambiente,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            try:
                linha = primeiro.stdout.readline() if primeiro.stdout is not None else ""
                self.assertIn("prova=ativa", linha)
                segundo = subprocess.run(
                    [sys.executable, "-c", "from canvas_remote.trava_executor import prova_exclusiva\ntry:\n    with prova_exclusiva():\n        print('segunda')\nexcept RuntimeError as exc:\n    if str(exc) != 'prova ja ativa':\n        raise\n    raise SystemExit(3)\n"],
                    cwd=str(Path(__file__).resolve().parents[0]),
                    env=ambiente,
                    capture_output=True,
                    text=True,
                    timeout=15,
                )
                self.assertEqual(segundo.returncode, 3)
                self.assertNotIn("segunda", segundo.stdout)
                self.assertTrue((Path(pasta) / "prova.lock").is_file())
                self.assertFalse((Path(pasta) / "executor.lock").exists())
            finally:
                primeiro.kill()
                primeiro.wait(timeout=10)
            liberada = subprocess.run(
                [sys.executable, "-c", "from canvas_remote.trava_executor import prova_exclusiva\nwith prova_exclusiva():\n    print('liberada', flush=True)\n"],
                cwd=str(Path(__file__).resolve().parents[0]),
                env=ambiente,
                capture_output=True,
                text=True,
                timeout=15,
            )
            self.assertEqual(liberada.returncode, 0, liberada.stderr)
            self.assertIn("liberada", liberada.stdout)

    def test_trava_da_prova_libera_na_falha(self) -> None:
        with tempfile.TemporaryDirectory() as pasta:
            ambiente = dict(os.environ)
            ambiente["SIAA_STATE_DIR"] = pasta
            ambiente["PYTHONPATH"] = str(Path(__file__).resolve().parents[0])
            falha = subprocess.run(
                [sys.executable, "-c", "from canvas_remote.trava_executor import prova_exclusiva\ntry:\n    with prova_exclusiva():\n        raise RuntimeError('falha simulada')\nexcept RuntimeError as exc:\n    if str(exc) != 'falha simulada':\n        raise\nwith prova_exclusiva():\n    print('liberada', flush=True)\n"],
                cwd=str(Path(__file__).resolve().parents[0]),
                env=ambiente,
                capture_output=True,
                text=True,
                timeout=15,
            )
            self.assertEqual(falha.returncode, 0, falha.stderr)
            self.assertIn("liberada", falha.stdout)
            outro = subprocess.run(
                [sys.executable, "-c", "from canvas_remote.trava_executor import prova_exclusiva\nwith prova_exclusiva():\n    print('segunda', flush=True)\n"],
                cwd=str(Path(__file__).resolve().parents[0]),
                env=ambiente,
                capture_output=True,
                text=True,
                timeout=15,
            )
            self.assertEqual(outro.returncode, 0, outro.stderr)
            self.assertIn("segunda", outro.stdout)

    def test_modo_autenticado_para_antes_da_coleta(self) -> None:
        preparo = {
            "SIAA_SESSION_PUBLISH": "0",
            "SIAA_SESSION_URL": "",
            "SIAA_SESSION_TOKEN": "",
            "SIAA_AVD_URL": "https://windows.cloud.microsoft/webclient/avd/arm/subscriptions",
            "SIAA_LOGIN_ACCOUNT": "aluno@example.com",
        }
        with (
            patch.dict(os.environ, preparo, clear=False),
            patch("login_password_store.has_stored_password", return_value=True),
            patch("protected_store.has_stored_secret", return_value=True),
            patch("canvas_remote.prova_sessao.cdp_available", return_value=True),
            patch("canvas_remote.login_actions.execute", return_value=0),
            patch("canvas_remote.collect_flow.run", side_effect=AssertionError("coleta")),
        ):
            codigo = main(["360", "--ate", "autenticado"])
        self.assertEqual(codigo, 0)

    def test_modo_autenticado_recusa_publicacao(self) -> None:
        preparo = {
            "SIAA_SESSION_PUBLISH": "1",
            "SIAA_SESSION_URL": "https://banco-siaa-session-https-lab.6tqx2r.easypanel.host",
            "SIAA_SESSION_TOKEN": "exemplo",
            "SIAA_AVD_URL": "https://windows.cloud.microsoft/webclient/avd/arm/subscriptions",
            "SIAA_LOGIN_ACCOUNT": "aluno@example.com",
        }
        with (
            patch.dict(os.environ, preparo, clear=False),
            patch("login_password_store.has_stored_password", return_value=True),
            patch("protected_store.has_stored_secret", return_value=True),
            patch("canvas_remote.availability.consultar_availability", return_value={"estado": "disponivel", "motivo": ""}),
            patch("canvas_remote.login_actions.execute", side_effect=AssertionError("login")),
            patch("canvas_remote.collect_flow.run", side_effect=AssertionError("coleta")),
        ):
            codigo = main(["--ate", "autenticado"])
        self.assertEqual(codigo, 1)

    def test_diagnostico_nao_exige_navegador_na_lista(self) -> None:
        self.assertEqual(faltando({"tesseract", "xclip"}, "chromium"), [])
        self.assertIn("navegador", faltando({"tesseract", "xclip"}, None))
        self.assertEqual(host_da_pagina("https://windows.cloud.microsoft/webclient/avd/x/y?token=abc"), "windows.cloud.microsoft")
        prazo, ate = argumentos_prova(["360", "--ate", "autenticado"])
        self.assertEqual(prazo, 360.0)
        self.assertEqual(ate, "autenticado")

    def test_adquirir_devolve_descritor(self) -> None:
        with tempfile.TemporaryDirectory() as pasta:
            fd = adquirir(Path(pasta) / "executor.lock")
            os.close(fd)


if __name__ == "__main__":
    unittest.main()
