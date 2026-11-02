"""Detecção visual de borda/sublinhado do campo de senha (OpenCV, ROI restrita)."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from senha_field_roi import SearchRoi

_MIN_FIELD_WIDTH_FRAC = 0.34
_DEFAULT_FIELD_HEIGHT_PX = 36
_PAIR_GAP_MIN = 22
_PAIR_GAP_MAX = 56
_SCORE_REL_TOL = 0.12


@dataclass(frozen=True)
class PasswordFieldRect:
    x0: float
    y0: float
    x1: float
    y1: float
    method: str


@dataclass(frozen=True)
class _LineCandidate:
    y: int
    x0: int
    x1: int
    score: float


def detect_password_field_rect(
    bgr,
    roi: SearchRoi,
    page_width: int,
    page_height: int,
) -> tuple[PasswordFieldRect | None, str | None]:
    import cv2

    y0 = max(0, min(roi.y0, page_height - 1))
    y1 = max(y0 + 1, min(roi.y1, page_height))
    x0 = max(0, min(roi.x0, page_width - 1))
    x1 = max(x0 + 1, min(roi.x1, page_width))
    crop = bgr[y0:y1, x0:x1]
    if crop.size == 0:
        return None, "ROI vazia na captura"

    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    lines = _find_horizontal_borders(gray)
    if not lines:
        return None, "nenhuma borda/sublinhado horizontal detectado na ROI"

    boxes = _boxes_from_lines(lines, gray.shape[0], gray.shape[1])
    if not boxes:
        return None, "bordas detectadas mas sem retângulo de campo válido"

    boxes = sorted(boxes, key=lambda b: b.score, reverse=True)
    best = boxes[0]
    if len(boxes) > 1 and (best.score - boxes[1].score) < best.score * _SCORE_REL_TOL:
        return None, "múltiplos campos candidatos com pontuação semelhante"

    rect = PasswordFieldRect(
        x0=float(x0 + best.x0),
        y0=float(y0 + best.y0),
        x1=float(x0 + best.x1),
        y1=float(y0 + best.y1),
        method=best.method,
    )
    return rect, None


@dataclass(frozen=True)
class _BoxCandidate:
    x0: int
    y0: int
    x1: int
    y1: int
    score: float
    method: str


def _find_horizontal_borders(gray: np.ndarray) -> list[_LineCandidate]:
    import cv2

    h, w = gray.shape
    if h < 16 or w < 100:
        return []

    blurred = cv2.GaussianBlur(gray, (3, 3), 0)
    gy = cv2.Scharr(blurred, cv2.CV_32F, 0, 1)
    gy = np.abs(gy)
    med = float(np.median(blurred))
    dark = blurred < (med - 6.0)
    min_run = max(40, int(w * _MIN_FIELD_WIDTH_FRAC))

    raw: list[_LineCandidate] = []
    for y in range(1, h - 1):
        edge_row = float(gy[y].mean())
        runs = _dark_runs(dark[y], min_run)
        for x0, x1 in runs:
            run_edge = float(gy[y, x0:x1].mean())
            score = run_edge + edge_row * 0.35 + (x1 - x0) * 0.02
            raw.append(_LineCandidate(y=y, x0=x0, x1=x1, score=score))

    if not raw:
        return []
    return _cluster_line_candidates(raw)


def _dark_runs(row: np.ndarray, min_len: int) -> list[tuple[int, int]]:
    runs: list[tuple[int, int]] = []
    start: int | None = None
    for i, v in enumerate(row):
        if v and start is None:
            start = i
        elif not v and start is not None:
            if i - start >= min_len:
                runs.append((start, i))
            start = None
    if start is not None and len(row) - start >= min_len:
        runs.append((start, len(row)))
    return runs


def _cluster_line_candidates(raw: list[_LineCandidate]) -> list[_LineCandidate]:
    raw = sorted(raw, key=lambda c: c.y)
    clusters: list[list[_LineCandidate]] = []
    for item in raw:
        if not clusters or item.y - clusters[-1][-1].y > 4:
            clusters.append([item])
        else:
            clusters[-1].append(item)
    out: list[_LineCandidate] = []
    for group in clusters:
        y = int(round(sum(c.y for c in group) / len(group)))
        x0 = min(c.x0 for c in group)
        x1 = max(c.x1 for c in group)
        score = max(c.score for c in group)
        out.append(_LineCandidate(y=y, x0=x0, x1=x1, score=score))
    return out


def _boxes_from_lines(
    lines: list[_LineCandidate], roi_h: int, roi_w: int
) -> list[_BoxCandidate]:
    lines = sorted(lines, key=lambda ln: ln.y)
    boxes: list[_BoxCandidate] = []

    for ln in lines:
        y1 = min(roi_h - 1, ln.y + 2)
        y0 = max(0, y1 - _DEFAULT_FIELD_HEIGHT_PX)
        boxes.append(
            _BoxCandidate(
                x0=ln.x0,
                y0=y0,
                x1=ln.x1,
                y1=y1,
                score=ln.score,
                method="cv_underline",
            )
        )

    for i, top in enumerate(lines):
        for bottom in lines[i + 1 :]:
            gap = bottom.y - top.y
            if gap < _PAIR_GAP_MIN or gap > _PAIR_GAP_MAX:
                continue
            x0 = max(top.x0, bottom.x0)
            x1 = min(top.x1, bottom.x1)
            if x1 - x0 < int(roi_w * _MIN_FIELD_WIDTH_FRAC):
                continue
            score = (top.score + bottom.score) * 0.5 + gap * 0.1
            boxes.append(
                _BoxCandidate(
                    x0=x0,
                    y0=top.y,
                    x1=x1,
                    y1=bottom.y + 2,
                    score=score,
                    method="cv_border_pair",
                )
            )

    return [b for b in boxes if b.x1 - b.x0 >= int(roi_w * _MIN_FIELD_WIDTH_FRAC)]
