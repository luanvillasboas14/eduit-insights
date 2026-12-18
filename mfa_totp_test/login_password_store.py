"""Senha de login SIAA — DPAPI CurrentUser (arquivo separado do TOTP)."""

from __future__ import annotations

import os
from pathlib import Path

from win_dpapi import dpapi_supported, protect, unprotect

_PASSWORD_NAME = "login_password.dpapi"
_DEFAULT_ROOT = Path(os.environ.get("LOCALAPPDATA", "")) / "Eduit" / "MfaTotpTest"


def password_file_path(store_dir: Path | None = None) -> Path:
    root = store_dir if store_dir is not None else _DEFAULT_ROOT
    return root / _PASSWORD_NAME


def has_stored_password(store_dir: Path | None = None) -> bool:
    if store_dir is None:
        from secret_files import diretorio_segredos, tem_texto

        raiz = diretorio_segredos()
        if raiz is not None:
            return tem_texto(raiz, "senha")
    path = password_file_path(store_dir)
    return path.is_file() and path.stat().st_size > 0


def save_password_utf8(password: str, store_dir: Path | None = None) -> Path:
    if not dpapi_supported():
        raise OSError("DPAPI indisponível neste sistema.")
    if not password:
        raise ValueError("senha vazia")
    data = password.encode("utf-8")
    try:
        root = store_dir if store_dir is not None else _DEFAULT_ROOT
        root.mkdir(parents=True, exist_ok=True)
        target = password_file_path(root)
        ciphertext = protect(data)
        pending = target.with_name(target.name + ".new")
        try:
            pending.write_bytes(ciphertext)
            pending.replace(target)
        finally:
            if pending.exists() and not target.exists():
                pending.unlink(missing_ok=True)
            del ciphertext
        return target
    finally:
        del data


def load_password_utf8(store_dir: Path | None = None) -> str:
    from canvas_remote.sem_login import proibido

    if proibido():
        raise PermissionError("credencial proibida nesta execucao")
    if store_dir is None:
        from secret_files import diretorio_segredos, ler_texto

        raiz = diretorio_segredos()
        if raiz is not None:
            return ler_texto(raiz, "senha")
    if not dpapi_supported():
        raise OSError("DPAPI indisponível neste sistema.")
    path = password_file_path(store_dir)
    if not path.is_file():
        raise FileNotFoundError("nenhuma senha armazenada")
    ciphertext = path.read_bytes()
    try:
        plain = unprotect(ciphertext)
        try:
            return plain.decode("utf-8")
        finally:
            del plain
    finally:
        del ciphertext
