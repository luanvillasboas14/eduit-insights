"""Leitura e confirmação do e-mail (faixa Microsoft → título + OCR ampliado)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum

from remoteapp_ocr import OcrLine, OcrPage, normalize_text, ocr_lines_from_bgr_crop
from senha_field_roi import find_login_title

_TITLE_GAP_PX = 6.0
_MIN_EMAIL_BAND_PX = 14.0
_CARD_PAD_X = 20.0
_MAX_CARD_WIDTH_FRAC = 0.44
_MAX_CARD_WIDTH_PX = 520.0
_MASK_PATTERN = re.compile(r"[*•●…]{2,}|[*•●]")
_EMAIL_TOKEN_RX = re.compile(
    r"[A-Za-z0-9][A-Za-z0-9._+-]*@[A-Za-z0-9][A-Za-z0-9.-]*\.[A-Za-z]{2,}",
)


class AccountStatus(str, Enum):
    OK = "ok"
    NO_CANDIDATE = "no_candidate"
    MISMATCH = "mismatch"
    NO_HINT = "no_hint"
    AMBIGUOUS = "ambiguous"
    MASKED = "masked"


@dataclass(frozen=True)
class PixRect:
    x0: float
    y0: float
    x1: float
    y1: float


@dataclass(frozen=True)
class AccountResolution:
    status: AccountStatus
    detail: str
    email_search_roi: PixRect | None
    account_line: OcrLine | None
    candidate_count: int
    used_boosted_ocr: bool
    microsoft_box: tuple[float, float, float, float] | None = None
    title_box: tuple[float, float, float, float] | None = None


def normalize_account_compare(value: str) -> str:
    return re.sub(r"\s+", "", value.lower())


def account_emails_equal(expected: str, ocr_text: str) -> bool:
    exp = normalize_account_compare(expected)
    if not exp or "@" not in exp:
        return False
    return exp == normalize_account_compare(ocr_text)


def extract_email_addresses_from_ocr(text: str) -> tuple[str, ...]:
    """Tokens com @ na linha OCR (sem fuzzy; ordem preservada)."""
    seen: set[str] = set()
    out: list[str] = []
    for token in _EMAIL_TOKEN_RX.findall(text or ""):
        key = normalize_account_compare(token)
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(token)
    return tuple(out)


def ocr_line_matches_account(hint: str, line_text: str) -> tuple[bool, str | None]:
    """Igualdade completa: linha inteira ou endereço extraído dentro da linha."""
    if account_emails_equal(hint, line_text):
        return True, normalize_account_compare(hint)
    for token in extract_email_addresses_from_ocr(line_text):
        if account_emails_equal(hint, token):
            return True, normalize_account_compare(token)
    return False, None


def is_masked_account_text(text: str) -> bool:
    if _MASK_PATTERN.search(text):
        return True
    compact = normalize_account_compare(text)
    if "@" not in compact:
        return False
    local, _domain = compact.split("@", 1)
    return len(local) < 3 and any(c.isdigit() for c in local)


def _looks_like_email(text: str) -> bool:
    t = normalize_account_compare(text)
    return "@" in t and "." in t


def _line_box(line: OcrLine) -> tuple[float, float, float, float]:
    if line.has_box():
        return line.box_left, line.box_top, line.box_right, line.box_bottom
    half_w, half_h = 120.0, 14.0
    return (
        line.center_x - half_w,
        line.center_y - half_h,
        line.center_x + half_w,
        line.center_y + half_h,
    )


def _find_microsoft_line(page: OcrPage, title: OcrLine) -> OcrLine | None:
    ms = [
        ln
        for ln in page.lines
        if ln.center_y < title.center_y - 4
        and "microsoft" in normalize_text(ln.text)
    ]
    if not ms:
        return None
    return max(ms, key=lambda ln: ln.center_y)


def email_search_roi_for_page(
    page: OcrPage,
    title: OcrLine,
) -> tuple[PixRect | None, tuple[float, float, float, float] | None, tuple[float, float, float, float] | None, str | None]:
    """Faixa entre as caixas OCR de Microsoft e do título (cartão de login)."""
    ms_line = _find_microsoft_line(page, title)
    tbox = _line_box(title)
    if ms_line is None:
        return (
            None,
            None,
            tbox,
            "texto Microsoft não localizado para delimitar o cartão",
        )
    mbox = _line_box(ms_line)
    y0 = mbox[3] + _TITLE_GAP_PX
    y1 = tbox[1] - _TITLE_GAP_PX
    if y1 - y0 < _MIN_EMAIL_BAND_PX:
        return (
            None,
            mbox,
            tbox,
            "faixa entre Microsoft e título demasiado estreita",
        )

    x0 = min(mbox[0], tbox[0]) - _CARD_PAD_X
    x1 = max(mbox[2], tbox[2]) + _CARD_PAD_X
    card_w = x1 - x0
    max_w = min(page.width * _MAX_CARD_WIDTH_FRAC, _MAX_CARD_WIDTH_PX)
    if card_w > max_w:
        cx = (min(mbox[0], tbox[0]) + max(mbox[2], tbox[2])) / 2.0
        x0 = cx - max_w / 2.0
        x1 = cx + max_w / 2.0
    x0 = max(0.0, x0)
    x1 = min(float(page.width), x1)
    if x1 - x0 < 80:
        return None, mbox, tbox, "largura do cartão insuficiente no OCR"

    return (
        PixRect(x0=x0, y0=y0, x1=x1, y1=y1),
        mbox,
        tbox,
        None,
    )


def _candidates_in_roi(page: OcrPage, roi: PixRect) -> list[OcrLine]:
    out: list[OcrLine] = []
    for line in page.lines:
        if not _line_in_roi(line, roi):
            continue
        if _looks_like_email(line.text) or is_masked_account_text(line.text):
            out.append(line)
    return out


def _merged_text_in_roi(page: OcrPage, roi: PixRect) -> str:
    lines = [ln for ln in page.lines if _line_in_roi(ln, roi)]
    lines.sort(key=lambda ln: (ln.center_y, ln.center_x))
    return " ".join(ln.text for ln in lines)


def _line_in_roi(line: OcrLine, roi: PixRect) -> bool:
    return (
        roi.x0 <= line.center_x <= roi.x1
        and roi.y0 <= line.center_y <= roi.y1
    )


def _merge_lines(page: OcrPage, extra: list[OcrLine]) -> OcrPage:
    if not extra:
        return page
    combined = list(page.lines) + extra
    return OcrPage(lines=tuple(combined), width=page.width, height=page.height)


def resolve_account_on_screen(
    page: OcrPage,
    bgr,
    conta_hint: str,
) -> tuple[OcrPage, AccountResolution]:
    title, title_err = find_login_title(page)
    if title is None:
        return page, AccountResolution(
            AccountStatus.NO_CANDIDATE,
            title_err or "título ausente",
            None,
            None,
            0,
            False,
        )

    roi, mbox, tbox, roi_err = email_search_roi_for_page(page, title)
    if roi is None:
        return page, AccountResolution(
            AccountStatus.NO_CANDIDATE,
            roi_err or "ROI do e-mail indefinida",
            None,
            None,
            0,
            False,
            mbox,
            tbox,
        )

    working = page
    candidates = _candidates_in_roi(working, roi)
    boosted = False
    if bgr is not None:
        extra = ocr_lines_from_bgr_crop(
            bgr,
            int(roi.x0),
            int(roi.y0),
            int(roi.x1),
            int(roi.y1),
            page.width,
            page.height,
        )
        if extra:
            boosted = True
            working = _merge_lines(working, extra)
            candidates = _candidates_in_roi(working, roi)

    hint = (conta_hint or "").strip()
    if not hint or "@" not in hint:
        return working, AccountResolution(
            AccountStatus.NO_HINT,
            "informe --conta com o e-mail completo esperado na tela",
            roi,
            None,
            len(candidates),
            boosted,
            mbox,
            tbox,
        )

    matched = [ln for ln in candidates if account_emails_equal(hint, ln.text)]
    if not matched:
        merged = _merged_text_in_roi(working, roi)
        if merged and account_emails_equal(hint, merged):
            matched = [
                OcrLine(
                    text=merged,
                    center_x=(roi.x0 + roi.x1) / 2.0,
                    center_y=(roi.y0 + roi.y1) / 2.0,
                    width=page.width,
                    height=page.height,
                    box_left=roi.x0,
                    box_top=roi.y0,
                    box_right=roi.x1,
                    box_bottom=roi.y1,
                )
            ]

    if not candidates and not matched:
        return working, AccountResolution(
            AccountStatus.NO_CANDIDATE,
            "nenhum candidato a e-mail na faixa do cartão "
            f"(x≈{int(roi.x0)}–{int(roi.x1)} y≈{int(roi.y0)}–{int(roi.y1)}; "
            f"OCR_ampliado={'sim' if boosted else 'não'})",
            roi,
            None,
            0,
            boosted,
            mbox,
            tbox,
        )

    if matched:
        from escolha_conta_selection import dedupe_lines_by_box_overlap

        unique_matched = dedupe_lines_by_box_overlap(matched)
        if len(unique_matched) > 1:
            return working, AccountResolution(
                AccountStatus.AMBIGUOUS,
                f"{len(matched)} linha(s) OCR com o e-mail, "
                f"{len(unique_matched)} alvo(s) visual(is) distinto(s)",
                roi,
                None,
                len(candidates),
                boosted,
                mbox,
                tbox,
            )
        matched = unique_matched
        return working, AccountResolution(
            AccountStatus.OK,
            "e-mail completo confirmado na faixa do cartão",
            roi,
            matched[0],
            max(len(candidates), 1),
            boosted,
            mbox,
            tbox,
        )

    if any(is_masked_account_text(ln.text) for ln in candidates):
        return working, AccountResolution(
            AccountStatus.MASKED,
            "e-mail mascarado ou parcial no OCR — confirmação do endereço completo impossível",
            roi,
            None,
            len(candidates),
            boosted,
            mbox,
            tbox,
        )

    return working, AccountResolution(
        AccountStatus.MISMATCH,
        f"{len(candidates)} candidato(s) na faixa, mas nenhum igual a --conta "
        f"(igualdade completa; só caixa e espaços normalizados)",
        roi,
        None,
        len(candidates),
        boosted,
        mbox,
        tbox,
    )


def account_confirmed(res: AccountResolution) -> bool:
    return res.status == AccountStatus.OK and res.account_line is not None
