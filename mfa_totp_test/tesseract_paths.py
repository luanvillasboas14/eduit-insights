"""Resolve o executável do Tesseract no Windows (PATH ou instalação padrão)."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

_DEFAULT_WINDOWS = (
    Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe"),
    Path(r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe"),
)


def resolve_tesseract_executable() -> Path | None:
    env = (os.environ.get("TESSERACT_CMD") or "").strip()
    if env:
        p = Path(env)
        if p.is_file():
            return p

    found = shutil.which("tesseract")
    if found:
        return Path(found)

    for candidate in _DEFAULT_WINDOWS:
        if candidate.is_file():
            return candidate
    return None


def configure_pytesseract() -> Path:
    import pytesseract

    user_data = Path(os.environ.get("LOCALAPPDATA", "")) / "tessdata"
    if (user_data / "por.traineddata").is_file() and not os.environ.get("TESSDATA_PREFIX"):
        os.environ["TESSDATA_PREFIX"] = str(user_data)

    resolved = resolve_tesseract_executable()
    if resolved is None:
        raise RuntimeError(
            "Tesseract OCR não encontrado. Instale com:\n"
            "  winget install --id UB-Mannheim.TesseractOCR --exact\n"
            "Ou defina TESSERACT_CMD apontando para tesseract.exe."
        )
    pytesseract.pytesseract.tesseract_cmd = str(resolved)
    return resolved
