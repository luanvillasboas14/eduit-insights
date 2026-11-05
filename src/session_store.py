"""Armazenamento compartilhado dos cookies de sessao do SIAA.

Centraliza o caminho dos arquivos de cookie, a separacao por modulo
(academico / financeiro pelos paths /siaa_academico e /siaa_financeiro)
e a validacao do token usado para proteger o endpoint de atualizacao.

Usado tanto pelo endpoint HTTP (src/demo.py) quanto pelo coletor de
sessao via Playwright (src/session_collector.py).
"""
from __future__ import annotations

import hmac
import os
import tempfile
from pathlib import Path
from typing import Iterable

from src.env_loader import get_project_root

_PROJECT_ROOT = get_project_root()
COOKIES_DIR = _PROJECT_ROOT / "cookies"

COOKIE_FILES = {
    "academico": COOKIES_DIR / "academico.txt",
    "financeiro": COOKIES_DIR / "financeiro.txt",
}

VALID_MODULES = tuple(COOKIE_FILES.keys())

# Path prefixes usados para decidir a quais modulos um cookie pertence.
_MODULE_PATH_PREFIX = {
    "academico": "/siaa_academico",
    "financeiro": "/siaa_financeiro",
}


def is_valid_module(module: str) -> bool:
    return module in COOKIE_FILES


def jsessionid_value(cookie_header: str) -> str:
    """Valor de um par cujo nome é exatamente JSESSIONID. Vazio se ausente."""
    for part in (cookie_header or "").split(";"):
        name, sep, value = part.strip().partition("=")
        if sep and name.strip() == "JSESSIONID" and value.strip():
            return value.strip()
    return ""


def save_module_cookies(module: str, cookie_header: str) -> Path:
    """Grava o header Cookie do modulo no arquivo correspondente.

    Levanta ValueError se o modulo for invalido ou o header estiver vazio.
    Retorna o Path gravado.
    """
    module = (module or "").strip().lower()
    if not is_valid_module(module):
        raise ValueError(
            f"module deve ser um de {VALID_MODULES}, recebido: {module!r}"
        )
    cookie_header = (cookie_header or "").strip()
    if not cookie_header:
        raise ValueError("cookie_header vazio")

    target = COOKIE_FILES[module]
    target.parent.mkdir(parents=True, exist_ok=True)

    fd, tmp_path = tempfile.mkstemp(dir=target.parent, suffix=".tmp")
    try:
        os.write(fd, cookie_header.encode("utf-8"))
        os.fsync(fd)
        os.close(fd)
        os.replace(tmp_path, target)
    except Exception:
        try:
            os.close(fd)
        except OSError:
            pass
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise
    return target


def split_cookies_by_module(
    cookies: Iterable[dict],
) -> dict[str, str]:
    """Separa uma lista de cookies (estilo Playwright) por modulo.

    Cada cookie e um dict com ao menos 'name', 'value' e 'path'.
    Cookies de path "/" (raiz) sao considerados genericos e vao para
    todos os modulos. Cookies com path especifico vao apenas ao seu modulo.

    Retorna {"academico": "<header>", "financeiro": "<header>"}.
    """
    per_module: dict[str, list[tuple[str, str]]] = {m: [] for m in VALID_MODULES}
    seen: dict[str, set[str]] = {m: set() for m in VALID_MODULES}

    for c in cookies:
        name = (c.get("name") or "").strip()
        value = c.get("value") or ""
        if not name:
            continue
        path = (c.get("path") or "/").rstrip("/") or "/"

        for module, prefix in _MODULE_PATH_PREFIX.items():
            belongs = path == "/" or path.startswith(prefix)
            if belongs and name not in seen[module]:
                per_module[module].append((name, value))
                seen[module].add(name)

    return {
        module: "; ".join(f"{n}={v}" for n, v in pairs)
        for module, pairs in per_module.items()
    }


def expected_token() -> str:
    """Token esperado para proteger o endpoint de atualizacao de sessao.

    Lido de SIAA_SESSION_TOKEN. Vazio significa endpoint sem protecao
    (modo local/dev).
    """
    return (os.environ.get("SIAA_SESSION_TOKEN", "") or "").strip()


def token_required() -> bool:
    return bool(expected_token())


def check_token(provided: str | None) -> bool:
    """Compara o token informado com o esperado em tempo constante.

    Se nenhum token estiver configurado (modo local), aceita qualquer chamada.
    """
    expected = expected_token()
    if not expected:
        return True
    if not provided:
        return False
    return hmac.compare_digest(provided.strip(), expected)
