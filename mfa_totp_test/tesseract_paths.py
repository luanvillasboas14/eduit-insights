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


def limitar_threads() -> None:
    """``SIAA_OCR_UMA_THREAD=1``: o Tesseract usa uma thread só (``OMP_THREAD_LIMIT``). Desligado por padrão.

    O texto lido é o mesmo. Medido na imagem do executor: sem disputa de CPU o tempo é parecido; com
    disputa, as 4 threads padrão esperam umas pelas outras e a leitura do menu foi de 0,85 s a 28 s.
    Um valor já definido no ambiente não é alterado."""
    if os.environ.get("SIAA_OCR_UMA_THREAD", "").strip() == "1":
        os.environ.setdefault("OMP_THREAD_LIMIT", "1")


def configure_pytesseract() -> Path:
    import pytesseract

    limitar_threads()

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
