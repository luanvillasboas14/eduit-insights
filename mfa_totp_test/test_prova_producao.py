"""Restauração das variáveis da prova de produção. Não abre navegador."""

from __future__ import annotations

import os
import subprocess
import unittest
from pathlib import Path


_RAIZ = Path(__file__).resolve().parents[1]
_SCRIPT = _RAIZ / "lab" / "session" / "prod" / "prova.ps1"
_ENV = _SCRIPT.parent / ".env"
_CHAVES = ("SIAA_SESSION_PUBLISH", "SIAA_SESSION_URL", "SIAA_SESSION_TOKEN")


class ProvaProducaoTest(unittest.TestCase):
    def setUp(self) -> None:
        self.anteriores = {chave: os.environ.get(chave) for chave in _CHAVES}
        os.environ["SIAA_SESSION_PUBLISH"] = "0"
        os.environ["SIAA_SESSION_URL"] = "https://antes.example"
        os.environ["SIAA_SESSION_TOKEN"] = "token-anterior"
        _ENV.write_text("SIAA_SESSION_PROD_TOKEN=token-ficticio-producao\n", encoding="utf-8")
        self.addCleanup(self._limpar)

    def _limpar(self) -> None:
        _ENV.unlink(missing_ok=True)
        for chave, valor in self.anteriores.items():
            if valor is None:
                os.environ.pop(chave, None)
            else:
                os.environ[chave] = valor

    def _rodar(self, modo: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                (
                    f"$env:SIAA_SESSION_PUBLISH='0'; "
                    f"$env:SIAA_SESSION_URL='https://antes.example'; "
                    f"$env:SIAA_SESSION_TOKEN='token-anterior'; "
                    f"try {{ . '{_SCRIPT}' -Modo {modo}; Write-Output 'SEM_FALHA' }} catch {{ Write-Output 'FALHOU' }}; "
                    "Write-Output ('PUBLISH=' + [string]$env:SIAA_SESSION_PUBLISH); "
                    "Write-Output ('URL=' + [string]$env:SIAA_SESSION_URL); "
                    "Write-Output ('TOKEN_RESTAURADO=' + [string]($env:SIAA_SESSION_TOKEN -eq 'token-anterior')); "
                    "if ($null -ne $ProdAmbienteOk) { "
                    "Write-Output ('OK_URL=' + [string]$ProdAmbienteOk.Url); "
                    "Write-Output ('OK_HTTPS=' + [string]$ProdAmbienteOk.Https); "
                    "Write-Output ('OK_TOKEN=' + [string]$ProdAmbienteOk.Token) }"
                ),
            ],
            cwd=_RAIZ,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_ambiente_confirma_e_restaura(self) -> None:
        resultado = self._rodar("ambiente")
        self.assertEqual(resultado.returncode, 0, resultado.stderr)
        saida = resultado.stdout
        self.assertIn("PUBLISH=0", saida)
        self.assertIn("URL=https://antes.example", saida)
        self.assertIn("TOKEN_RESTAURADO=True", saida)
        self.assertIn("OK_URL=True", saida)
        self.assertIn("OK_HTTPS=True", saida)
        self.assertIn("OK_TOKEN=True", saida)
        self.assertIn("SEM_FALHA", saida)
        self.assertNotIn("token-ficticio-producao", saida)
        self.assertNotIn("token-ficticio-producao", resultado.stderr)

    def test_falha_tambem_restaura(self) -> None:
        resultado = self._rodar("falha")
        self.assertEqual(resultado.returncode, 0, resultado.stderr)
        self.assertIn("FALHOU", resultado.stdout)
        self.assertIn("PUBLISH=0", resultado.stdout)
        self.assertIn("URL=https://antes.example", resultado.stdout)
        self.assertIn("TOKEN_RESTAURADO=True", resultado.stdout)
        self.assertNotIn("token-ficticio-producao", resultado.stdout + resultado.stderr)


if __name__ == "__main__":
    unittest.main()
