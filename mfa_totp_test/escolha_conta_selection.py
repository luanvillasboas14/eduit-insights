"""Seleção de conta na lista «Escolha uma conta» (OCR, sem login automático extra)."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from remoteapp_ocr import OcrLine, OcrPage, find_lines_regex, line_to_hit, ocr_lines_from_bgr_crop
from remoteapp_dpi import CaptureContext
from remoteapp_window import RelativeHit
from senha_field_account import (
    PixRect,
    extract_email_addresses_from_ocr,
    normalize_account_compare,
    ocr_line_matches_account,
)

_OVERLAP_MIN = 0.35
_TEXT_PREVIEW = 56
_LIST_TITLE_GAP_PX = 10.0
_LIST_BOTTOM_FRAC = 0.92
_LIST_PAD_X_FRAC = 0.06


class AccountListStatus(str, Enum):
    OK = "ok"
    ZERO = "zero"
    MULTIPLE = "multiple"
    NO_HINT = "no_hint"


@dataclass(frozen=True)
class AccountListMatch:
    line: OcrLine
    source: str
    normalized: str


@dataclass(frozen=True)
class ListCandidateAudit:
    line: OcrLine
    source: str
    extracted: tuple[str, ...]
    rejection: str


@dataclass(frozen=True)
class AccountListSelection:
    status: AccountListStatus
    detail: str
    target: OcrLine | None
    raw_matches: tuple[AccountListMatch, ...]
    unique_targets: tuple[OcrLine, ...]
    lines_scanned: int
    list_roi: PixRect | None
    candidate_audits: tuple[ListCandidateAudit, ...]
    used_boosted_ocr: bool


def _line_rect(line: OcrLine) -> tuple[float, float, float, float]:
    if line.has_box():
        return line.box_left, line.box_top, line.box_right, line.box_bottom
    hw, hh = 140.0, 16.0
    return (
        line.center_x - hw,
        line.center_y - hh,
        line.center_x + hw,
        line.center_y + hh,
    )


def _rect_area(rect: tuple[float, float, float, float]) -> float:
    l, t, r, b = rect
    return max(0.0, r - l) * max(0.0, b - t)


def box_overlap_ratio(a: OcrLine, b: OcrLine) -> float:
    ax0, ay0, ax1, ay1 = _line_rect(a)
    bx0, by0, bx1, by1 = _line_rect(b)
    ix0, iy0 = max(ax0, bx0), max(ay0, by0)
    ix1, iy1 = min(ax1, bx1), min(ay1, by1)
    if ix1 <= ix0 or iy1 <= iy0:
        return 0.0
    inter = (ix1 - ix0) * (iy1 - iy0)
    ma = _rect_area((ax0, ay0, ax1, ay1))
    mb = _rect_area((bx0, by0, bx1, by1))
    denom = min(ma, mb)
    if denom <= 0:
        return 0.0
    return inter / denom


def format_line_box(line: OcrLine) -> str:
    l, t, r, b = _line_rect(line)
    return f"({l:.0f},{t:.0f})-({r:.0f},{b:.0f}) c=({line.center_x:.0f},{line.center_y:.0f})"


def _preview_text(text: str) -> str:
    t = " ".join(text.split())
    if len(t) <= _TEXT_PREVIEW:
        return t
    return t[: _TEXT_PREVIEW - 1] + "…"


def _line_in_roi(line: OcrLine, roi: PixRect) -> bool:
    return (
        roi.x0 <= line.center_x <= roi.x1
        and roi.y0 <= line.center_y <= roi.y1
    )


def account_picker_list_roi(page: OcrPage) -> tuple[PixRect | None, str | None]:
    titles = find_lines_regex(
        page,
        r"escolha uma conta|pick an account|choose an account",
    )
    if not titles:
        return None, "título «Escolha uma conta» não encontrado no OCR"
    title = min(titles, key=lambda ln: ln.center_y)
    _, ttop, _, tbot = _line_rect(title)
    y0 = tbot + _LIST_TITLE_GAP_PX
    y1 = float(page.height) * _LIST_BOTTOM_FRAC
    if y1 - y0 < 40:
        return None, "região abaixo do título demasiado estreita"
    x0 = float(page.width) * _LIST_PAD_X_FRAC
    x1 = float(page.width) * (1.0 - _LIST_PAD_X_FRAC)
    return PixRect(x0=x0, y0=y0, x1=x1, y1=y1), None


def _audit_line(hint: str, line: OcrLine, source: str) -> ListCandidateAudit:
    extracted = extract_email_addresses_from_ocr(line.text)
    matched, _norm = ocr_line_matches_account(hint, line.text)
    if matched:
        return ListCandidateAudit(
            line, source, extracted, "corresponde a --conta (igualdade completa)"
        )
    if not extracted:
        return ListCandidateAudit(
            line,
            source,
            (),
            "sem endereço @ reconhecível na linha",
        )
    want = normalize_account_compare(hint)
    parts = ", ".join(normalize_account_compare(e) for e in extracted)
    return ListCandidateAudit(
        line,
        source,
        extracted,
        f"extraído [{parts}] ≠ --conta ({want})",
    )


def dedupe_lines_by_box_overlap(
    lines: list[OcrLine],
    *,
    min_overlap: float = _OVERLAP_MIN,
) -> list[OcrLine]:
    clusters: list[list[OcrLine]] = []
    for line in lines:
        placed = False
        for cluster in clusters:
            if box_overlap_ratio(cluster[0], line) >= min_overlap:
                cluster.append(line)
                placed = True
                break
        if not placed:
            clusters.append([line])
    reps: list[OcrLine] = []
    for cluster in clusters:
        reps.append(max(cluster, key=lambda ln: len(ln.text)))
    reps.sort(key=lambda ln: (ln.center_y, ln.center_x))
    return reps


def _collect_matches_in_lines(
    lines: list[OcrLine],
    hint: str,
    source: str,
) -> list[AccountListMatch]:
    out: list[AccountListMatch] = []
    for line in lines:
        ok, norm = ocr_line_matches_account(hint, line.text)
        if not ok or norm is None:
            continue
        out.append(AccountListMatch(line=line, source=source, normalized=norm))
    return out


def resolve_account_list_selection(
    page: OcrPage,
    conta_hint: str,
    *,
    bgr=None,
) -> AccountListSelection:
    hint = (conta_hint or "").strip()
    scanned = len(page.lines)
    empty_audits: tuple[ListCandidateAudit, ...] = ()

    if not hint or "@" not in hint:
        return AccountListSelection(
            AccountListStatus.NO_HINT,
            "configure --conta com o e-mail completo",
            None,
            (),
            (),
            scanned,
            None,
            empty_audits,
            False,
        )

    roi, roi_err = account_picker_list_roi(page)
    boosted = False
    audits: list[ListCandidateAudit] = []

    listed: list[tuple[OcrLine, str]] = []
    for ln in page.lines:
        if roi is None or _line_in_roi(ln, roi):
            listed.append((ln, "page_ocr"))

    if roi is not None and bgr is not None:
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
            for ln in extra:
                if _line_in_roi(ln, roi):
                    listed.append((ln, "ocr_ampliado"))

    seen_line_ids: set[tuple[float, float, str]] = set()
    unique_listed: list[tuple[OcrLine, str]] = []
    for ln, src in listed:
        key = (ln.center_x, ln.center_y, ln.text[:48])
        if key in seen_line_ids:
            continue
        seen_line_ids.add(key)
        unique_listed.append((ln, src))

    for ln, src in unique_listed:
        audits.append(_audit_line(hint, ln, src))

    raw: list[AccountListMatch] = []
    for ln, src in unique_listed:
        raw.extend(_collect_matches_in_lines([ln], hint, src))

    unique = dedupe_lines_by_box_overlap([m.line for m in raw])

    if roi is None:
        detail_prefix = roi_err or "região da lista indefinida"
    else:
        detail_prefix = (
            f"região lista x≈{int(roi.x0)}–{int(roi.x1)} y≈{int(roi.y0)}–{int(roi.y1)}"
        )

    if not audits:
        return AccountListSelection(
            AccountListStatus.ZERO,
            f"nenhum candidato na região da lista ({detail_prefix}; "
            f"OCR_ampliado={'sim' if boosted else 'não'})",
            None,
            tuple(raw),
            (),
            scanned,
            roi,
            tuple(audits),
            boosted,
        )

    if not raw:
        return AccountListSelection(
            AccountListStatus.ZERO,
            f"nenhum e-mail na lista igual a --conta ({detail_prefix}; "
            f"{len(audits)} candidato(s) na região; OCR_ampliado={'sim' if boosted else 'não'})",
            None,
            tuple(raw),
            (),
            scanned,
            roi,
            tuple(audits),
            boosted,
        )

    if len(unique) > 1:
        positions = "; ".join(format_line_box(ln) for ln in unique[:4])
        extra = f" (+{len(unique) - 4})" if len(unique) > 4 else ""
        return AccountListSelection(
            AccountListStatus.MULTIPLE,
            f"{len(raw)} correspondência(s), {len(unique)} alvo(s) distinto(s): "
            f"{positions}{extra}",
            None,
            tuple(raw),
            tuple(unique),
            scanned,
            roi,
            tuple(audits),
            boosted,
        )

    return AccountListSelection(
        AccountListStatus.OK,
        "um único alvo visual confirmado",
        unique[0],
        tuple(raw),
        tuple(unique),
        scanned,
        roi,
        tuple(audits),
        boosted,
    )


def log_account_list_selection(sel: AccountListSelection, *, conta_hint: str) -> None:
    hint_norm = normalize_account_compare(conta_hint) if conta_hint else ""
    roi_s = "—"
    if sel.list_roi is not None:
        r = sel.list_roi
        roi_s = f"x≈{int(r.x0)}–{int(r.x1)} y≈{int(r.y0)}–{int(r.y1)}"
    print(
        f"escolha_conta: status={sel.status.value} linhas_OCR_página={sel.lines_scanned} "
        f"região_lista={roi_s} OCR_ampliado={'sim' if sel.used_boosted_ocr else 'não'} "
        f"matches={len(sel.raw_matches)} alvos_únicos={len(sel.unique_targets)}",
        flush=True,
    )
    if hint_norm:
        print(f"  --conta (normalizado): {hint_norm[:72]}{'…' if len(hint_norm) > 72 else ''}")
    if not sel.candidate_audits:
        print("  candidatos na região: nenhum", flush=True)
    else:
        print(f"  candidatos na região ({len(sel.candidate_audits)}):", flush=True)
        for i, a in enumerate(sel.candidate_audits):
            ext = (
                ", ".join(normalize_account_compare(e) for e in a.extracted)
                if a.extracted
                else "—"
            )
            print(
                f"    [{i}] origem={a.source} caixa={format_line_box(a.line)} "
                f"extraído=[{ext}] motivo={a.rejection}",
                flush=True,
            )
            print(f"        lido='{_preview_text(a.line.text)}'", flush=True)
    for i, m in enumerate(sel.raw_matches):
        print(
            f"  match[{i}] origem={m.source} caixa={format_line_box(m.line)} "
            f"texto='{_preview_text(m.line.text)}'",
            flush=True,
        )
    if sel.status == AccountListStatus.OK and sel.target is not None:
        print(f"  alvo_clique: {format_line_box(sel.target)}", flush=True)
    elif sel.detail:
        print(f"  detalhe: {sel.detail}", flush=True)


def verdict_from_passes(expected: str, passes: list[list[str]]) -> str:
    """Igualdade exata. Leituras discordantes não autorizam nem viram outra conta."""
    from senha_field_account import account_emails_equal, normalize_account_compare

    groups: list[list[str]] = []
    for tokens in passes:
        found: list[str] = []
        for token in tokens:
            key = normalize_account_compare(token)
            if not key or "@" not in key or key in found:
                continue
            found.append(key)
        groups.append(found)
    if any(account_emails_equal(expected, token) for group in groups for token in group):
        return "confirmada"
    present = [group for group in groups if group]
    if not present:
        return "nao_visivel"
    if len(present) >= 2 and len(present[0]) == 1 and present[0] == present[1]:
        return "divergente"
    if len(groups) == 1 and len(present) == 1 and len(present[0]) == 1:
        return "divergente"
    return "insuficiente"


def account_card_box(page: OcrPage) -> tuple[PixRect | None, str | None]:
    """Só a primeira linha de conta, abaixo do título."""
    titles = find_lines_regex(
        page,
        r"escolha uma conta|pick an account|choose an account",
    )
    if not titles:
        return None, "titulo ausente"
    title = min(titles, key=lambda ln: ln.center_y)
    _, _, _, bottom = _line_rect(title)
    y0 = bottom + 8.0
    y1 = min(float(page.height), y0 + 112.0)
    if y1 - y0 < 24:
        return None, "cartao estreito"
    return PixRect(x0=page.width * 0.15, y0=y0, x1=page.width * 0.85, y1=y1), None


_SEGUIR = frozenset({"nao_visivel", "insuficiente"})


def _tokens_in(lines: list[OcrLine]) -> list[str]:
    found: list[str] = []
    for line in lines:
        for token in extract_email_addresses_from_ocr(line.text):
            if token not in found:
                found.append(token)
    return found


def _resultado_variante(tokens: list[str], expected: str) -> str:
    """Resultado da passagem, sem devolver o endereço."""
    from senha_field_account import account_emails_equal, normalize_account_compare

    chaves: list[str] = []
    for token in tokens:
        chave = normalize_account_compare(token)
        if not chave or "@" not in chave or chave in chaves:
            continue
        chaves.append(chave)
    if not chaves:
        return "vazio"
    if any(account_emails_equal(expected, chave) for chave in chaves):
        return "exato"
    if len(chaves) == 1:
        return "outro"
    return "misto"


def formato_variantes(trace: list[tuple[str, str]]) -> str:
    return " ".join(f"{nome}={resultado}" for nome, resultado in trace)


def _anotar(trace: list[tuple[str, str]] | None, nome: str, tokens: list[str], expected: str) -> None:
    if trace is not None:
        trace.append((nome, _resultado_variante(tokens, expected)))


def read_account_card(
    page: OcrPage,
    expected: str,
    bgr=None,
    trace: list[tuple[str, str]] | None = None,
) -> tuple[str, OcrLine | None]:
    """Lê o cartão. Incerteza consulta o complemento na mesma captura."""
    from senha_field_account import account_emails_equal

    box, _err = account_card_box(page)
    if box is None:
        _anotar(trace, "cartao", [], expected)
        return "insuficiente", None
    groups = [[line for line in page.lines if _line_in_roi(line, box)]]
    _anotar(trace, "pagina_psm6", _tokens_in(groups[0]), expected)
    if bgr is not None:
        groups.append(_crop_lines(bgr, box, page, 7))
        _anotar(trace, "recorte_psm7", _tokens_in(groups[-1]), expected)
        if verdict_from_passes(expected, [_tokens_in(group) for group in groups]) in _SEGUIR:
            groups.append(_crop_lines(bgr, box, page, 6))
            _anotar(trace, "recorte_psm6", _tokens_in(groups[-1]), expected)
    if verdict_from_passes(expected, [_tokens_in(group) for group in groups]) in _SEGUIR:
        wide, _wide_err = account_picker_list_roi(page)
        if wide is not None:
            groups.append([line for line in page.lines if _line_in_roi(line, wide)])
            _anotar(trace, "lista_pagina_psm6", _tokens_in(groups[-1]), expected)
            if bgr is not None:
                groups.append(_crop_lines(bgr, wide, page, 6))
                _anotar(trace, "lista_recorte_psm6", _tokens_in(groups[-1]), expected)
    status = verdict_from_passes(expected, [_tokens_in(group) for group in groups])
    if status != "confirmada":
        return status, None
    matches = [
        line
        for group in groups
        for line in group
        if any(
            account_emails_equal(expected, token)
            for token in extract_email_addresses_from_ocr(line.text)
        )
    ]
    unique = dedupe_lines_by_box_overlap(matches)
    if len(unique) != 1:
        if trace is not None:
            trace.append(("alvos", "varios" if len(unique) > 1 else "nenhum"))
        return ("ambiguo" if len(unique) > 1 else "insuficiente"), None
    return "confirmada", unique[0]


def _crop_lines(bgr, box: PixRect, page: OcrPage, psm: int) -> list[OcrLine]:
    return ocr_lines_from_bgr_crop(
        bgr,
        int(box.x0),
        int(box.y0),
        int(box.x1),
        int(box.y1),
        page.width,
        page.height,
        psm=psm,
    )


def account_list_click_target(
    page: OcrPage,
    conta_hint: str,
    ctx: CaptureContext | None = None,
    *,
    bgr=None,
) -> tuple[RelativeHit | None, str | None, AccountListSelection]:
    sel = resolve_account_list_selection(page, conta_hint, bgr=bgr)
    log_account_list_selection(sel, conta_hint=conta_hint)
    if sel.status == AccountListStatus.NO_HINT:
        return None, sel.detail, sel
    if sel.status == AccountListStatus.ZERO:
        return None, sel.detail, sel
    if sel.status == AccountListStatus.MULTIPLE:
        return None, sel.detail, sel
    assert sel.target is not None
    return line_to_hit(sel.target, label="conta_configurada", ctx=ctx), None, sel
