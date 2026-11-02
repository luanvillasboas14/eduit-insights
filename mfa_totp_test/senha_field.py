"""Campo de senha: âncoras OCR + detecção visual de borda na ROI."""

from __future__ import annotations

from remoteapp_dpi import CaptureContext
from remoteapp_ocr import OcrLine, OcrPage
from remoteapp_window import RelativeHit
from login_session import LoginSession
from senha_field_account import (
    AccountResolution,
    AccountStatus,
    account_confirmed,
    resolve_account_on_screen,
)
from senha_field_roi import compute_search_roi, find_login_title
from senha_field_vision import PasswordFieldRect, detect_password_field_rect


def confirm_configured_account(
    page: OcrPage,
    conta_hint: str,
    *,
    bgr=None,
    session: LoginSession | None = None,
) -> tuple[bool, str | None, AccountResolution | None]:
    if session and session.skip_email_on_password_screen():
        if not account_emails_equal_session(session, conta_hint):
            return False, "conta na sessão difere de --conta", None
        return True, None, None
    _page, res = resolve_account_on_screen(page, bgr, conta_hint)
    if account_confirmed(res):
        return True, None, res
    return False, res.detail, res


def account_emails_equal_session(session: LoginSession, conta_hint: str) -> bool:
    from senha_field_account import account_emails_equal

    return account_emails_equal(session.conta, conta_hint)


def locate_password_field(
    page: OcrPage,
    ctx: CaptureContext,
    bgr,
    conta_hint: str,
    *,
    session: LoginSession | None = None,
) -> tuple[RelativeHit | None, PasswordFieldRect | None, str | None, OcrPage, AccountResolution | None]:
    work_page = page
    acc: AccountResolution | None = None
    account_line: OcrLine | None = None

    if session and session.skip_email_on_password_screen():
        if not account_emails_equal_session(session, conta_hint):
            return (
                None,
                None,
                "conta confirmada na sessão não coincide com --conta",
                work_page,
                None,
            )
    else:
        work_page, acc = resolve_account_on_screen(page, bgr, conta_hint)
        if not account_confirmed(acc):
            return None, None, acc.detail, work_page, acc
        account_line = acc.account_line

    title, terr = find_login_title(work_page)
    if title is None:
        return None, None, terr or "título Insira a senha ausente", work_page, acc

    roi, roi_err = compute_search_roi(work_page, title, account_line)
    if roi is None:
        return None, None, roi_err, work_page, acc
    rect, vis_err = detect_password_field_rect(bgr, roi, work_page.width, work_page.height)
    if rect is None:
        return None, None, vis_err, work_page, acc
    cx = (rect.x0 + rect.x1) / 2.0
    cy = (rect.y0 + rect.y1) / 2.0
    hit = RelativeHit(
        center_x=cx,
        center_y=cy,
        width=work_page.width,
        height=work_page.height,
        method=rect.method,
        label="campo_senha",
        capture_rect=ctx.rect,
        monitor_scale=ctx.monitor_scale,
    )
    return hit, rect, None, work_page, acc


def password_field_hit(
    page: OcrPage,
    ctx: CaptureContext | None = None,
    *,
    bgr=None,
    conta_hint: str = "",
    session: LoginSession | None = None,
) -> tuple[RelativeHit | None, str | None]:
    if ctx is None or bgr is None:
        return None, "captura BGR necessária para localização visual do campo"
    hit, _rect, err, _wp, _acc = locate_password_field(
        page, ctx, bgr, conta_hint, session=session
    )
    return hit, err
