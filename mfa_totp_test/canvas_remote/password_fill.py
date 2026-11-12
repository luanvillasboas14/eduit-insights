"""Preenchimento do campo de senha no canvas remoto. Não lê o valor."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from remoteapp_ocr import OcrPage


@dataclass(frozen=True)
class PasswordAssessment:
    fill: str
    field_xy: tuple[float, float] | None = None
    enter_xy: tuple[float, float] | None = None


def classify_fill(gray: np.ndarray) -> tuple[str, tuple[float, float] | None]:
    """mascarado, vazio ou incerto. O centro é do traço ou dos pontos, não um caractere."""
    import cv2

    if gray.size == 0 or gray.shape[0] < 12 or gray.shape[1] < 40:
        return "incerto", None
    _, dark = cv2.threshold(gray, 80, 255, cv2.THRESH_BINARY_INV)
    count, _labels, stats, _centroids = cv2.connectedComponentsWithStats(dark, 8)
    dots: list[tuple[float, float]] = []
    lines: list[tuple[int, int, int, int]] = []
    for index in range(1, count):
        x, y, width, height, area = (int(v) for v in stats[index])
        if 4 <= width <= 22 and 4 <= height <= 22 and 12 <= area <= 280:
            dots.append((x + width / 2.0, y + height / 2.0))
        elif width >= 120 and height <= 4 and area >= 80:
            lines.append((x, y, width, height))
    row = _aligned_row(dots)
    if row is not None:
        return "mascarado", row
    if len(lines) == 1:
        x, y, width, height = lines[0]
        return "vazio", (x + width / 2.0, y + height / 2.0)
    return "incerto", None


def substituir_senha_remota(campo, botao, focar, substituir, clicar) -> str:
    """Foca, substitui uma vez e clica Entrar. Não lê o valor."""
    if campo is None:
        return "alvo nao localizado"
    if botao is None:
        return "botao entrar ausente"
    focar(campo)
    substituir()
    clicar(botao)
    return "substituida"


def assess_remote_password(view, page: OcrPage) -> PasswordAssessment:
    """Olha só o canvas. Não consulta o DOM do Chrome."""
    title = _title(page)
    if title is None:
        return PasswordAssessment("incerto")
    band = _field_band(page, title)
    if band is None:
        return PasswordAssessment("incerto")
    x0, y0, x1, y1 = band
    crop = view.bgr[y0:y1, x0:x1]
    if crop.size == 0:
        return PasswordAssessment("incerto")
    import cv2

    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    fill, center = classify_fill(gray)
    field = None if center is None else (x0 + center[0], y0 + center[1])
    enter = _enter_button(view, page, title)
    if fill == "mascarado" and enter is None:
        return PasswordAssessment("mascarado", field, None)
    if fill == "vazio" and field is None:
        return PasswordAssessment("incerto")
    return PasswordAssessment(fill, field, enter)


def _aligned_row(dots: list[tuple[float, float]]) -> tuple[float, float] | None:
    if len(dots) < 4:
        return None
    dots = sorted(dots, key=lambda item: item[1])
    best: list[tuple[float, float]] = []
    for anchor in dots:
        row = [item for item in dots if abs(item[1] - anchor[1]) <= 3]
        if len(row) > len(best):
            best = row
    if len(best) < 4:
        return None
    xs = sorted(item[0] for item in best)
    if xs[-1] - xs[0] < 24:
        return None
    return (sum(xs) / len(xs), sum(item[1] for item in best) / len(best))


def _title(page: OcrPage):
    found = [line for line in page.lines if "insira a senha" in line.normalized() or "enter your password" in line.normalized()]
    if len(found) != 1:
        return None
    return found[0]


def _field_band(page: OcrPage, title) -> tuple[int, int, int, int] | None:
    y0 = int(title.box_bottom + 4 if title.has_box() else title.center_y + 12)
    forgot = [
        line.center_y
        for line in page.lines
        if line.center_y > title.center_y + 20
        and any(word in line.normalized() for word in ("esqueci", "esqueceu", "forgot"))
    ]
    y1 = int(min(forgot) - 6) if forgot else y0 + 100
    if y1 - y0 < 16:
        return None
    x0 = int(page.width * 0.28)
    x1 = int(page.width * 0.62)
    y1 = min(y1, page.height - 1)
    x1 = min(x1, page.width - 1)
    if x1 <= x0 or y1 <= y0:
        return None
    return x0, y0, x1, y1


def _enter_button(view, page: OcrPage, title) -> tuple[float, float] | None:
    textual = [
        line
        for line in page.lines
        if line.center_y > title.center_y + 20 and line.normalized() in {"entrar", "sign in"}
    ]
    if len(textual) == 1:
        return textual[0].center_x, textual[0].center_y
    if len(textual) > 1:
        return None
    import cv2

    hsv = cv2.cvtColor(view.bgr, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, (90, 80, 80), (130, 255, 255))
    y0 = int(title.center_y + 20)
    y1 = min(page.height - 1, int(title.center_y + 320))
    x0 = int(page.width * 0.30)
    x1 = min(page.width - 1, int(page.width * 0.85))
    if y1 <= y0 or x1 <= x0:
        return None
    count, _labels, stats, _centroids = cv2.connectedComponentsWithStats(mask[y0:y1, x0:x1], 8)
    centers: list[tuple[float, float]] = []
    from remoteapp_ocr import ocr_lines_from_bgr_crop

    for index in range(1, count):
        x, y, width, height, area = (int(v) for v in stats[index])
        if width < 80 or not 24 <= height <= 70 or area < 1500:
            continue
        left, top = x0 + x, y0 + y
        lines = ocr_lines_from_bgr_crop(
            view.bgr, left, top, left + width, top + height, page.width, page.height, psm=7
        )
        if any(line.normalized() in {"entrar", "sign in"} for line in lines):
            centers.append((left + width / 2.0, top + height / 2.0))
    if len(centers) != 1:
        return None
    return centers[0]
