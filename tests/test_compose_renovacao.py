"""Opções da renovação no Compose REAL da API (``docker-compose.yml``), sem subir contêiner.

Revisão de 26/12: o #120 e o #122 liam ``SIAA_RENOVACAO_PRAZOS_C``/``SIAA_RENOVACAO_EXTENSAO_VM`` em
``src/renovacao.py``, mas o Compose não as encaminhava: ligadas no EasyPanel, nunca chegavam à API.
Padrão do #116: a mesma opção, com ``:-0``, em todo serviço que importa ``src.renovacao``
(keepalive, session-api e alertas); o painel (insights-api) não recebe.

Dois níveis: (1) estrutura do arquivo, sempre; (2) ``docker compose config`` com valores fictícios
(ligada, desligada e ausente), quando o Docker Compose existe na máquina.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
COMPOSE = RAIZ / "docker-compose.yml"
OPCOES = ("SIAA_RENOVACAO_PRAZOS_C", "SIAA_RENOVACAO_EXTENSAO_VM", "SIAA_RENOVACAO_CLASSIFICACAO_TECNICA",
          "SIAA_RENOVACAO_TECNICA_UMA_POR_DIA")
COM_RENOVACAO = ("keepalive", "session-api", "alertas")
SEM_RENOVACAO = ("insights-api",)


def _blocos() -> dict[str, str]:
    texto = "\n" + COMPOSE.read_text(encoding="utf-8").replace("\r\n", "\n")
    servicos = texto.split("\nservices:\n", 1)[1].split("\nvolumes:\n", 1)[0]
    partes = re.split(r"^  ([a-z][a-z0-9-]*):\n", servicos, flags=re.M)
    return {partes[i]: partes[i + 1] for i in range(1, len(partes), 2)}


def _config(ambiente: dict[str, str]) -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith("SIAA_")}
    env.update(ambiente)
    saida = subprocess.run(
        ["docker", "compose", "-f", str(COMPOSE), "config", "--format", "json"],
        cwd=RAIZ, env=env, capture_output=True, text=True, timeout=60, check=True).stdout
    return json.loads(saida)["services"]


def _compose_disponivel() -> bool:
    if shutil.which("docker") is None:
        return False
    try:
        return subprocess.run(["docker", "compose", "version"], capture_output=True,
                              timeout=30).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


@unittest.skipUnless(COMPOSE.exists(), "docker-compose.yml fora desta copia (imagem)")
class EstruturaDoComposeTest(unittest.TestCase):
    def test_cada_opcao_nos_servicos_da_renovacao_desligada_por_padrao(self) -> None:
        blocos = _blocos()
        for opcao in OPCOES:
            linha = f"      - {opcao}=${{{opcao}:-0}}\n"
            for servico in COM_RENOVACAO:
                self.assertEqual(blocos[servico].count(linha), 1, f"{opcao} em {servico}")
            for servico in SEM_RENOVACAO:
                self.assertNotIn(opcao, blocos[servico], f"{opcao} em {servico}")

    def test_servicos_que_importam_a_renovacao_sao_os_esperados(self) -> None:
        self.assertEqual(set(_blocos()), set(COM_RENOVACAO) | set(SEM_RENOVACAO))


@unittest.skipUnless(_compose_disponivel(), "sem docker compose nesta máquina")
class ComposeRealTest(unittest.TestCase):
    def _valores(self, ambiente: dict[str, str]) -> dict[str, dict[str, str | None]]:
        servicos = _config({"SIAA_SESSION_TOKEN": "ficticio", **ambiente})
        return {s: {o: (servicos[s].get("environment") or {}).get(o) for o in OPCOES} for s in servicos}

    def test_ausente_fica_desligada(self) -> None:
        valores = self._valores({})
        for servico in COM_RENOVACAO:
            self.assertEqual(valores[servico], {o: "0" for o in OPCOES}, servico)

    def test_desligada_explicita(self) -> None:
        valores = self._valores({o: "0" for o in OPCOES})
        for servico in COM_RENOVACAO:
            self.assertEqual(valores[servico], {o: "0" for o in OPCOES}, servico)

    def test_ligada_chega_aos_servicos_da_renovacao_e_nao_ao_painel(self) -> None:
        valores = self._valores({o: "1" for o in OPCOES})
        for servico in COM_RENOVACAO:
            self.assertEqual(valores[servico], {o: "1" for o in OPCOES}, servico)
        for servico in SEM_RENOVACAO:
            self.assertEqual(valores[servico], {o: None for o in OPCOES}, servico)

    def test_cada_opcao_liga_sozinha(self) -> None:
        for opcao in OPCOES:
            valores = self._valores({opcao: "1"})
            for servico in COM_RENOVACAO:
                esperado = {o: ("1" if o == opcao else "0") for o in OPCOES}
                self.assertEqual(valores[servico], esperado, f"{opcao} {servico}")


if __name__ == "__main__":
    unittest.main()
