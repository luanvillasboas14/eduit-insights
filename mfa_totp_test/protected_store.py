"""Persistência da chave TOTP criptografada com DPAPI (fora do repositório)."""

from __future__ import annotations

import os
from pathlib import Path

from win_dpapi import dpapi_supported, protect, unprotect

_SECRET_NAME = "totp_secret.dpapi"
_DEFAULT_ROOT = Path(os.environ.get("LOCALAPPDATA", "")) / "Eduit" / "MfaTotpTest"


def default_store_dir() -> Path:
    return _DEFAULT_ROOT


def secret_file_path(store_dir: Path | None = None) -> Path:
    root = store_dir if store_dir is not None else _DEFAULT_ROOT
    return root / _SECRET_NAME


def has_stored_secret(store_dir: Path | None = None) -> bool:
    if store_dir is None:
        from secret_files import diretorio_segredos, tem_texto

        raiz = diretorio_segredos()
        if raiz is not None:
            return tem_texto(raiz, "totp")
    path = secret_file_path(store_dir)
    return path.is_file() and path.stat().st_size > 0


def save_secret_bytes(secret: bytes, store_dir: Path | None = None) -> Path:
    if not dpapi_supported():
        raise OSError("DPAPI indisponível neste sistema.")
    if not secret:
        raise ValueError("chave vazia")

    root = store_dir if store_dir is not None else _DEFAULT_ROOT
    root.mkdir(parents=True, exist_ok=True)
    target = secret_file_path(root)
    ciphertext = protect(secret)
    pending = target.with_name(target.name + ".new")
    try:
        pending.write_bytes(ciphertext)
        pending.replace(target)
    finally:
        if pending.exists() and not target.exists():
            pending.unlink(missing_ok=True)
        del ciphertext
    return target


def load_secret_bytes(store_dir: Path | None = None) -> bytes:
    if store_dir is None:
        from secret_files import diretorio_segredos, ler_texto

        raiz = diretorio_segredos()
        if raiz is not None:
            return ler_texto(raiz, "totp").encode("utf-8")
    if not dpapi_supported():
        raise OSError("DPAPI indisponível neste sistema.")
    path = secret_file_path(store_dir)
    if not path.is_file():
        raise FileNotFoundError("nenhuma chave armazenada")
    ciphertext = path.read_bytes()
    try:
        return unprotect(ciphertext)
    finally:
        del ciphertext
