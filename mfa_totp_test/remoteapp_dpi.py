"""DPI e coordenadas físicas de tela (pixels reais, monitores com origem negativa)."""

from __future__ import annotations

import ctypes
import sys
from dataclasses import dataclass
from typing import Callable

if sys.platform == "win32":
    _USER32 = ctypes.windll.user32
    _SHCORE = ctypes.windll.shcore
    _DWM = ctypes.windll.dwmapi
    _WIN32_OK = True
else:
    _USER32 = None
    _SHCORE = None
    _DWM = None
    _WIN32_OK = False


def exigir_windows() -> None:
    """A API de tela continua exclusiva do Windows."""
    if not _WIN32_OK:
        raise RuntimeError("Windows apenas")

DWMWA_EXTENDED_FRAME_BOUNDS = 9
MONITOR_DEFAULTTONEAREST = 2

_AWARENESS_LABELS = {
    0: "unaware",
    1: "system",
    2: "per_monitor",
    3: "per_monitor_v2",
}


class _RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long), ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


class _MONITORINFOEX(ctypes.Structure):
    _fields_ = [
        ("cbSize", ctypes.c_ulong),
        ("rcMonitor", _RECT),
        ("rcWork", _RECT),
        ("dwFlags", ctypes.c_ulong),
        ("szDevice", ctypes.c_wchar * 32),
    ]


@dataclass(frozen=True)
class MonitorInfo:
    handle: int
    left: int
    top: int
    right: int
    bottom: int
    scale: float
    primary: bool
    device: str

    @property
    def width(self) -> int:
        return self.right - self.left

    @property
    def height(self) -> int:
        return self.bottom - self.top


@dataclass(frozen=True)
class CaptureContext:
    """Convenção única: retângulo e clique em pixels físicos de tela."""

    hwnd: int
    rect: tuple[int, int, int, int]
    width: int
    height: int
    monitor_scale: float

    def fingerprint(self) -> tuple:
        return (self.hwnd, self.rect, self.width, self.height, round(self.monitor_scale, 4))


def ensure_dpi_awareness() -> str:
    """Torna o processo consciente de DPI (preferência Per-Monitor V2)."""
    exigir_windows()
    try:
        _SHCORE.SetProcessDpiAwareness(2)
        return "per_monitor_v2"
    except Exception:
        pass
    try:
        _USER32.SetProcessDPIAware()
        return "system"
    except Exception:
        return "unaware"


def process_dpi_awareness() -> str:
    exigir_windows()
    awareness = ctypes.c_int()
    try:
        _SHCORE.GetProcessDpiAwareness(0, ctypes.byref(awareness))
        return _AWARENESS_LABELS.get(awareness.value, f"unknown_{awareness.value}")
    except Exception:
        return "unknown"


def _scale_for_monitor(hmon: int) -> float:
    exigir_windows()
    factor = ctypes.c_uint()
    try:
        if _SHCORE.GetScaleFactorForMonitor(hmon, ctypes.byref(factor)) == 0:
            return factor.value / 100.0
    except Exception:
        pass
    return 1.0


def monitor_at_point(x: int, y: int) -> tuple[int, float]:
    exigir_windows()
    class POINT(ctypes.Structure):
        _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

    pt = POINT(x, y)
    hmon = _USER32.MonitorFromPoint(pt, MONITOR_DEFAULTTONEAREST)
    return hmon, _scale_for_monitor(hmon)


def enum_monitors() -> list[MonitorInfo]:
    exigir_windows()
    out: list[MonitorInfo] = []

    def _cb(hmon, _hdc, _rect, _data):
        info = _MONITORINFOEX()
        info.cbSize = ctypes.sizeof(_MONITORINFOEX)
        if not _USER32.GetMonitorInfoW(hmon, ctypes.byref(info)):
            return 1
        r = info.rcMonitor
        out.append(
            MonitorInfo(
                handle=hmon,
                left=r.left,
                top=r.top,
                right=r.right,
                bottom=r.bottom,
                scale=_scale_for_monitor(hmon),
                primary=bool(info.dwFlags & 1),
                device=info.szDevice,
            )
        )
        return 1

    cb_type = ctypes.WINFUNCTYPE(
        ctypes.c_int,
        ctypes.c_ulong,
        ctypes.c_ulong,
        ctypes.POINTER(_RECT),
        ctypes.c_longlong,
    )
    _USER32.EnumDisplayMonitors(0, 0, cb_type(_cb), 0)
    return out


def window_rect_physical(hwnd: int) -> tuple[int, int, int, int]:
    """Retângulo externo em pixels físicos (DWM quando disponível)."""
    exigir_windows()
    rect = _RECT()
    try:
        if _DWM.DwmGetWindowAttribute(
            hwnd,
            DWMWA_EXTENDED_FRAME_BOUNDS,
            ctypes.byref(rect),
            ctypes.sizeof(rect),
        ) == 0:
            return rect.left, rect.top, rect.right, rect.bottom
    except Exception:
        pass
    import win32gui

    return win32gui.GetWindowRect(hwnd)


def capture_context(hwnd: int) -> CaptureContext:
    exigir_windows()
    rect = window_rect_physical(hwnd)
    left, top, right, bottom = rect
    width = right - left
    height = bottom - top
    cx = (left + right) // 2
    cy = (top + bottom) // 2
    _, scale = monitor_at_point(cx, cy)
    return CaptureContext(
        hwnd=hwnd,
        rect=rect,
        width=width,
        height=height,
        monitor_scale=scale,
    )


def hit_to_screen_point(ctx: CaptureContext, center_x: float, center_y: float) -> tuple[int, int]:
    """Converte ponto OCR (pixels da captura) → tela física."""
    left, top, _, _ = ctx.rect
    if ctx.width <= 0 or ctx.height <= 0:
        raise RuntimeError("captura inválida")
    sx = left + int(round(center_x))
    sy = top + int(round(center_y))
    right = left + ctx.width
    bottom = top + ctx.height
    if not (left <= sx < right and top <= sy < bottom):
        raise RuntimeError("coordenada fora da janela")
    return sx, sy


def is_window_zoomed(hwnd: int) -> bool:
    exigir_windows()
    return bool(_USER32.IsZoomed(hwnd))
