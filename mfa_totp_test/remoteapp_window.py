"""Janela RemoteApp SIAA: captura e clique em pixels físicos de tela."""

from __future__ import annotations

import ctypes
import re
import sys
import time
from dataclasses import dataclass

_WIN32 = sys.platform == "win32"
if _WIN32:
    import win32con
    import win32gui

    from remoteapp_dpi import ensure_dpi_awareness

    ensure_dpi_awareness()
    _USER32 = ctypes.windll.user32
else:
    win32con = None
    win32gui = None
    _USER32 = None


def exigir_windows() -> None:
    if not _WIN32:
        raise RuntimeError("Windows apenas")


from remoteapp_dpi import (
    CaptureContext,
    capture_context,
    ensure_dpi_awareness,
    hit_to_screen_point,
    window_rect_physical,
)

_TITLE_NEEDLES = (
    "Microsoft Edge",
    "Workspace Polos",
)

MATCH_TOLERANCE_PX = 18
CLICK_SETTLE_SEC = 0.35


@dataclass(frozen=True)
class WindowMatch:
    hwnd: int
    title: str


@dataclass(frozen=True)
class RelativeHit:
    """Centro em pixels da imagem capturada (mesma base de ctx.width x ctx.height)."""

    center_x: float
    center_y: float
    width: int
    height: int
    method: str
    label: str = ""
    capture_rect: tuple[int, int, int, int] = (0, 0, 0, 0)
    monitor_scale: float = 1.0

    @property
    def rel_x(self) -> float:
        return self.center_x / self.width if self.width else 0.0

    @property
    def rel_y(self) -> float:
        return self.center_y / self.height if self.height else 0.0


def normalize_title(title: str) -> str:
    title = re.sub(r"[\u200b\u200c\u200d\ufeff]", "", title)
    return re.sub(r"\s+", " ", title).strip()


def title_matches(title: str) -> bool:
    t = normalize_title(title)
    return all(needle in t for needle in _TITLE_NEEDLES)


def find_remote_edge_window() -> list[WindowMatch]:
    exigir_windows()
    found: list[WindowMatch] = []

    def _enum(hwnd, _):
        if not win32gui.IsWindowVisible(hwnd):
            return True
        title = win32gui.GetWindowText(hwnd)
        if title and title_matches(title):
            found.append(WindowMatch(hwnd=hwnd, title=normalize_title(title)))
        return True

    win32gui.EnumWindows(_enum, None)
    return found


def window_rect_screen(hwnd: int) -> tuple[int, int, int, int]:
    exigir_windows()
    return window_rect_physical(hwnd)


def is_minimized(hwnd: int) -> bool:
    exigir_windows()
    return bool(win32gui.IsIconic(hwnd))


def point_in_rect(x: int, y: int, rect: tuple[int, int, int, int]) -> bool:
    left, top, right, bottom = rect
    return left <= x < right and top <= y < bottom


def window_uncovered_at_center(hwnd: int) -> bool:
    exigir_windows()
    left, top, right, bottom = window_rect_screen(hwnd)
    cx = (left + right) // 2
    cy = (top + bottom) // 2
    hit = win32gui.WindowFromPoint((cx, cy))
    if hit == hwnd:
        return True
    root = win32gui.GetAncestor(hit, win32con.GA_ROOT)
    return root == hwnd


def activate_window(hwnd: int) -> bool:
    exigir_windows()
    """Primeiro plano sem desmaximizar (ver remoteapp_window_state)."""
    from remoteapp_window_state import ensure_window_foreground

    ok, _changed = ensure_window_foreground(hwnd, log=False, phase="activate_window")
    if ok:
        time.sleep(max(0.0, CLICK_SETTLE_SEC - 0.2))
    return ok


def capture_window_bgr(hwnd: int, pinned_hwnd: int | None = None) -> tuple[object, CaptureContext]:
    exigir_windows()
    if pinned_hwnd is not None and hwnd != pinned_hwnd:
        raise RuntimeError("HWND divergiu da janela selecionada")
    assert_pinned_window(hwnd)
    import mss
    import numpy as np
    from PIL import Image

    ctx = capture_context(hwnd)
    left, top, right, bottom = ctx.rect
    if ctx.width < 50 or ctx.height < 50:
        raise RuntimeError("janela muito pequena ou minimizada")

    with mss.MSS() as sct:
        shot = sct.grab(
            {"left": left, "top": top, "width": ctx.width, "height": ctx.height}
        )
        img = Image.frombytes("RGB", shot.size, shot.rgb)

    import cv2

    arr = np.frombuffer(img.tobytes(), dtype=np.uint8).reshape(
        (ctx.height, ctx.width, 3)
    )
    return cv2.cvtColor(arr, cv2.COLOR_RGB2BGR), ctx


def screen_point(hwnd: int, hit: RelativeHit, pinned_hwnd: int | None = None) -> tuple[int, int]:
    exigir_windows()
    if pinned_hwnd is not None and hwnd != pinned_hwnd:
        raise RuntimeError("HWND divergiu da janela selecionada")
    assert_pinned_window(hwnd)
    ctx = capture_context(hwnd)
    if hit.capture_rect != ctx.rect or hit.width != ctx.width or hit.height != ctx.height:
        raise RuntimeError(
            "contexto de captura mudou (janela/monitor/escala); redetectar alvo"
        )
    return hit_to_screen_point(ctx, hit.center_x, hit.center_y)


def positions_close(a: RelativeHit, b: RelativeHit, tol: float = MATCH_TOLERANCE_PX) -> bool:
    if a.capture_rect != b.capture_rect or a.width != b.width or a.height != b.height:
        return False
    if abs(a.monitor_scale - b.monitor_scale) > 0.001:
        return False
    return abs(a.center_x - b.center_x) <= tol and abs(a.center_y - b.center_y) <= tol


def click_screen(x: int, y: int) -> None:
    exigir_windows()
    _USER32.SetCursorPos(x, y)
    time.sleep(0.05)
    _USER32.mouse_event(win32con.MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
    _USER32.mouse_event(win32con.MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)


def siaa_window_filter_description() -> str:
    return " e ".join(f'"{n}"' for n in _TITLE_NEEDLES)


@dataclass(frozen=True)
class WindowResolveResult:
    window: WindowMatch | None
    error: str | None = None
    ambiguous: tuple[WindowMatch, ...] = ()


def assert_pinned_window(hwnd: int) -> None:
    exigir_windows()
    """Garante que o HWND selecionado segue válido durante a operação."""
    if not win32gui.IsWindow(hwnd):
        raise RuntimeError("HWND inválido ou janela fechada")


def list_visible_window_titles() -> list[str]:
    exigir_windows()
    """Títulos não vazios de janelas visíveis de topo (para diagnóstico de filtro)."""
    seen: set[str] = set()
    ordered: list[str] = []

    def _enum(hwnd, _):
        if not win32gui.IsWindowVisible(hwnd):
            return True
        raw = win32gui.GetWindowText(hwnd)
        if not raw or not raw.strip():
            return True
        title = normalize_title(raw)
        if title not in seen:
            seen.add(title)
            ordered.append(title)
        return True

    win32gui.EnumWindows(_enum, None)
    ordered.sort(key=lambda s: s.casefold())
    return ordered


def resolve_unique_window() -> WindowResolveResult:
    exigir_windows()
    matches = find_remote_edge_window()
    if not matches:
        return WindowResolveResult(None, "janela remota não encontrada")
    if len(matches) > 1:
        return WindowResolveResult(
            None,
            "identificação ambígua de janela",
            tuple(matches),
        )
    return WindowResolveResult(matches[0])


def print_resolve_failure(result: WindowResolveResult) -> None:
    import sys

    print(f"Erro: {result.error}.", file=sys.stderr)
    print(f"Filtro de título atual: {siaa_window_filter_description()}", file=sys.stderr)
    if result.ambiguous:
        print("\nCandidatas ambíguas:", file=sys.stderr)
        for m in result.ambiguous:
            print(f"  - HWND={m.hwnd}  {m.title}", file=sys.stderr)
        return
    print("\nJanelas visíveis (título):", file=sys.stderr)
    titles = list_visible_window_titles()
    if not titles:
        print("  (nenhuma com título não vazio)", file=sys.stderr)
    else:
        for title in titles:
            print(f"  - {title}", file=sys.stderr)
