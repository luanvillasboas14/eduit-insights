"""Restauração das variáveis da prova de produção. Não abre navegador."""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


_RAIZ = Path(__file__).resolve().parents[1]
_PROD = _RAIZ / "lab" / "session" / "prod"
_ENV_REAL = _PROD / ".env"
_CHAVES = ("SIAA_SESSION_PUBLISH", "SIAA_SESSION_URL", "SIAA_SESSION_TOKEN")
_TOKEN_FICTICIO = "token-ficticio-producao"


def _assinatura(caminho: Path) -> tuple[int, int, str] | None:
    if not caminho.exists():
        return None
    dados = caminho.read_bytes()
    estado = caminho.stat()
    return estado.st_size, estado.st_mtime_ns, hashlib.sha256(dados).hexdigest()


class ProvaProducaoTest(unittest.TestCase):
    def setUp(self) -> None:
        self.anteriores = {chave: os.environ.get(chave) for chave in _CHAVES}
        self.real_antes = _assinatura(_ENV_REAL)
        self.temporario = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporario.cleanup)
        self.addCleanup(self._restaurar_processo)
        destino = Path(self.temporario.name)
        shutil.copy(self._script_real("restaurar_processo.ps1"), destino / "restaurar_processo.ps1")
        shutil.copy(self._script_real("prova.ps1"), destino / "prova.ps1")
        self.script = destino / "prova.ps1"
        self.env_ficticio = destino / ".env"
        self.env_ficticio.write_text(
            f"SIAA_SESSION_PROD_TOKEN={_TOKEN_FICTICIO}\n",
            encoding="utf-8",
        )
        self.assertNotEqual(self.env_ficticio.resolve(), _ENV_REAL.resolve())
        self.assertEqual(self.script.parent.resolve(), destino.resolve())

    def _script_real(self, nome: str) -> Path:
        caminho = _PROD / nome
        self.assertTrue(caminho.is_file(), nome)
        return caminho

    def _restaurar_processo(self) -> None:
        for chave, valor in self.anteriores.items():
            if valor is None:
                os.environ.pop(chave, None)
            else:
                os.environ[chave] = valor
        self.assertEqual(_assinatura(_ENV_REAL), self.real_antes, "configuracao real alterada")

    def _rodar(self, modo: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                (
                    "$env:SIAA_SESSION_PUBLISH='0'; "
                    "$env:SIAA_SESSION_URL='https://antes.example'; "
                    "$env:SIAA_SESSION_TOKEN='token-anterior'; "
                    f"try {{ . '{self.script}' -Modo {modo}; Write-Output 'SEM_FALHA' }} catch {{ Write-Output 'FALHOU' }}; "
                    "Write-Output ('PUBLISH=' + [string]$env:SIAA_SESSION_PUBLISH); "
                    "Write-Output ('URL=' + [string]$env:SIAA_SESSION_URL); "
                    "Write-Output ('TOKEN_RESTAURADO=' + [string]($env:SIAA_SESSION_TOKEN -eq 'token-anterior')); "
                    "if ($null -ne $ProdAmbienteOk) { "
                    "Write-Output ('OK_URL=' + [string]$ProdAmbienteOk.Url); "
                    "Write-Output ('OK_HTTPS=' + [string]$ProdAmbienteOk.Https); "
                    "Write-Output ('OK_TOKEN=' + [string]$ProdAmbienteOk.Token) }"
                ),
            ],
            cwd=self.temporario.name,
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
        self.assertNotIn(_TOKEN_FICTICIO, saida)
        self.assertNotIn(_TOKEN_FICTICIO, resultado.stderr)

    def test_falha_tambem_restaura(self) -> None:
        resultado = self._rodar("falha")
        self.assertEqual(resultado.returncode, 0, resultado.stderr)
        self.assertIn("FALHOU", resultado.stdout)
        self.assertIn("PUBLISH=0", resultado.stdout)
        self.assertIn("URL=https://antes.example", resultado.stdout)
        self.assertIn("TOKEN_RESTAURADO=True", resultado.stdout)
        self.assertNotIn(_TOKEN_FICTICIO, resultado.stdout + resultado.stderr)


if __name__ == "__main__":
    unittest.main()
