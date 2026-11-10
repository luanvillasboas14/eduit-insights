"""Segredos em arquivos locais. Não lê e não descriptografa cofre DPAPI."""

from __future__ import annotations

import os
import sys
from pathlib import Path

_PREFIXO_DPAPI = b"\x01\x00\x00\x00"


def diretorio_segredos() -> Path | None:
    """No Windows o cofre continua sendo o DPAPI. O diretório não é consultado."""
    if sys.platform == "win32":
        return None
    bruto = os.environ.get("SIAA_SECRET_DIR", "").strip()
    if not bruto:
        return None
    return Path(bruto)


def recusar_dpapi(conteudo: bytes) -> None:
    if conteudo.startswith(_PREFIXO_DPAPI) or b"DPAPI" in conteudo[:16]:
        raise OSError("cofre DPAPI recusado neste sistema")


def ler_texto(raiz: Path, nome: str) -> str:
    if nome.endswith(".dpapi") or "/" in nome or "\\" in nome:
        raise OSError("nome de segredo recusado")
    caminho = raiz / nome
    if caminho.suffix == ".dpapi":
        raise OSError("cofre DPAPI recusado neste sistema")
    conteudo = caminho.read_bytes()
    recusar_dpapi(conteudo)
    texto = conteudo.decode("utf-8").strip()
    if not texto:
        raise OSError("segredo vazio")
    return texto


def tem_texto(raiz: Path, nome: str) -> bool:
    try:
        return bool(ler_texto(raiz, nome))
    except (OSError, UnicodeError):
        return False
