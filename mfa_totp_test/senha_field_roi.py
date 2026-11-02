"""ROI de busca do campo de senha (âncoras OCR, abaixo do título)."""

from __future__ import annotations

import re
from dataclasses import dataclass

from remoteapp_ocr import OcrLine, OcrPage, find_lines_regex, normalize_text

_TITLE_RX = re.compile(r"insira a senha|enter your password", re.IGNORECASE)
_TITLE_FRAGMENT_RX = re.compile(
    r"insira|enter your password|enter password",
    re.IGNORECASE,
)
_MIN_BAND_PX = 28.0
_TITLE_SEPARATION_PX = 22.0
_TITLE_CLEARANCE_PX = 30.0


@dataclass(frozen=True)
class SearchRoi:
    """Retângulo de busca em pixels da captura (x0,y0 inclusivos; x1,y1 exclusivos)."""

    x0: int
    y0: int
    x1: int
    y1: int
    label_band: bool = False


def find_login_title(page: OcrPage) -> tuple[OcrLine | None, str | None]:
    titles = _title_lines(page)
    if not titles:
        return None, "título Insira a senha não encontrado"
    if len(titles) > 1:
        return None, "título Insira a senha ambíguo"
    return titles[0], None


def compute_search_roi(
    page: OcrPage,
    title: OcrLine,
    account_line: OcrLine | None,
) -> tuple[SearchRoi | None, str | None]:
    forgot = find_lines_regex(page, r"esqueceu sua senha|forgot your password|forgot password")
    entrar = _entrar_button_lines(page, title)

    y_below_title = int(title.center_y + _TITLE_CLEARANCE_PX)
    if account_line is not None:
        lower_bound_y = max(y_below_title, int(account_line.center_y + 14.0))
    else:
        lower_bound_y = y_below_title

    upper_candidates: list[float] = []
    if forgot:
        upper_candidates.append(min(ln.center_y for ln in forgot) - 12.0)
    if entrar:
        upper_candidates.append(min(ln.center_y for ln in entrar) - 16.0)
    if not upper_candidates:
        return (
            None,
            "sem link Esqueceu sua senha nem botão Entrar no OCR — ROI indefinida",
        )
    upper_bound_y = int(min(upper_candidates))

    if upper_bound_y - lower_bound_y < _MIN_BAND_PX:
        return None, "faixa vertical do campo demasiado estreita"

    labels = _standalone_password_labels(page, title)
    label_band = False
    if labels:
        label = min(labels, key=lambda ln: ln.center_y)
        band_half = 42
        ly = int(label.center_y)
        lower_bound_y = max(lower_bound_y, ly - band_half)
        upper_bound_y = min(upper_bound_y, ly + band_half)
        label_band = True
        if upper_bound_y - lower_bound_y < 20:
            return None, "faixa ao redor do label Senha demasiado estreita"

    x0 = int(page.width * 0.10)
    x1 = int(page.width * 0.94)
    if x1 - x0 < 80:
        return None, "largura útil da captura insuficiente"

    return (
        SearchRoi(
            x0=x0,
            y0=lower_bound_y,
            y1=upper_bound_y,
            x1=x1,
            label_band=label_band,
        ),
        None,
    )


def _title_lines(page: OcrPage) -> list[OcrLine]:
    return [ln for ln in page.lines if _TITLE_RX.search(normalize_text(ln.text))]


def _entrar_button_lines(page: OcrPage, title: OcrLine) -> list[OcrLine]:
    out: list[OcrLine] = []
    for line in page.lines:
        if line.center_y <= title.center_y + _TITLE_SEPARATION_PX:
            continue
        norm = line.normalized()
        if norm in ("entrar", "sign in", "next"):
            out.append(line)
    return out


def _standalone_password_labels(page: OcrPage, title: OcrLine) -> list[OcrLine]:
    out: list[OcrLine] = []
    for line in page.lines:
        if line.center_y <= title.center_y + _TITLE_SEPARATION_PX:
            continue
        norm = line.normalized()
        if norm not in ("senha", "password"):
            continue
        if _line_is_title_or_fragment(line):
            continue
        if re.search(r"use\s+(sua\s+)?senha|use\s+your\s+password", norm):
            continue
        out.append(line)
    return out


def _line_is_title_or_fragment(line: OcrLine) -> bool:
    norm = normalize_text(line.text)
    if _TITLE_RX.search(norm):
        return True
    if _TITLE_FRAGMENT_RX.search(norm) and ("senha" in norm or "password" in norm):
        return True
    if "insira" in norm:
        return True
    return False
