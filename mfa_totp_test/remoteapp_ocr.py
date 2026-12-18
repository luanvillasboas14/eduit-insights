"""OCR local da janela capturada (linhas + caixas relativas)."""

from __future__ import annotations

import os
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

@dataclass(frozen=True)
class OcrLine:
    text: str
    center_x: float
    center_y: float
    width: int
    height: int
    box_left: float = 0.0
    box_top: float = 0.0
    box_right: float = 0.0
    box_bottom: float = 0.0

    def normalized(self) -> str:
        return normalize_text(self.text)

    def has_box(self) -> bool:
        return self.box_right > self.box_left and self.box_bottom > self.box_top


@dataclass(frozen=True)
class OcrPage:
    lines: tuple[OcrLine, ...]
    width: int
    height: int

    @property
    def blob(self) -> str:
        return normalize_text(" ".join(ln.text for ln in self.lines))


def normalize_text(value: str) -> str:
    value = unicodedata.normalize("NFKD", value)
    value = "".join(ch for ch in value if not unicodedata.combining(ch))
    value = value.lower()
    value = re.sub(r"[\u200b\u200c\u200d\ufeff]", "", value)
    value = re.sub(r"[^\w\s@.+-]", " ", value, flags=re.UNICODE)
    return re.sub(r"\s+", " ", value).strip()


def map_enlarged_span(
    offset: float, start: float, end: float, coord_scale: float
) -> tuple[float, float, float]:
    """Converte um intervalo do recorte ampliado para a captura. O offset entra uma vez."""
    inv = 1.0 / coord_scale if coord_scale else 1.0
    left = offset + start * inv
    right = offset + end * inv
    center = offset + (start + end) / 2.0 * inv
    return left, center, right


def dedupe_hits(hits: list, min_dist: float = 12.0) -> list:
    kept: list = []
    for h in hits:
        if all(
            (h.center_x - k.center_x) ** 2 + (h.center_y - k.center_y) ** 2 >= min_dist**2
            for k in kept
        ):
            kept.append(h)
    return kept


def _ponto(tipo: str):
    """Medição de tempo (``canvas_remote.metricas_ocr``); sem efeito quando desligada."""
    from canvas_remote.metricas_ocr import ponto

    return ponto(tipo)


def _tesseract_lang() -> str:
    from tesseract_paths import configure_pytesseract

    tess = configure_pytesseract()
    candidates = [
        Path(tess).parent / "tessdata" / "por.traineddata",
        Path(os.environ.get("TESSDATA_PREFIX", "")) / "por.traineddata",
        Path(os.environ.get("LOCALAPPDATA", "")) / "tessdata" / "por.traineddata",
    ]
    return "por+eng" if any(p.is_file() for p in candidates) else "eng"


def _ocr_from_tesseract_gray(
    gray,
    page_width: int,
    page_height: int,
    *,
    offset_x: float = 0.0,
    offset_y: float = 0.0,
    coord_scale: float = 1.0,
    psm: int = 6,
) -> tuple[list[OcrLine], list[OcrLine]]:
    import pytesseract
    from pytesseract import Output

    from tesseract_paths import configure_pytesseract

    configure_pytesseract()
    lang = _tesseract_lang()
    # DPI declarado evita o redimensionamento interno do Tesseract, que
    # devolveria caixas fora do recorte ampliado. Sem deslocamento extra.
    with _ponto("ocr"):
        data = pytesseract.image_to_data(
            gray,
            lang=lang,
            output_type=Output.DICT,
            config=f"--psm {psm} -c user_defined_dpi=300",
        )

    by_line: dict[tuple[int, int, int, int], list[tuple[str, int, int, int, int, float]]] = {}
    n = len(data["text"])
    for i in range(n):
        txt = (data["text"][i] or "").strip()
        if not txt:
            continue
        try:
            conf = float(data["conf"][i])
        except ValueError:
            conf = -1.0
        if conf < 15:
            continue
        x, y, w, h = data["left"][i], data["top"][i], data["width"][i], data["height"][i]
        line_key = (
            int(data["page_num"][i]),
            int(data["block_num"][i]),
            int(data["par_num"][i]),
            int(data["line_num"][i]),
        )
        by_line.setdefault(line_key, []).append((txt, x, y, w, h, conf))

    lines: list[OcrLine] = []
    word_lines: list[OcrLine] = []
    for words in by_line.values():
        pieces: list[OcrLine] = []
        for txt, x, y, w, h, _conf in words:
            left, center_x, right = map_enlarged_span(offset_x, x, x + w, coord_scale)
            top, center_y, bottom = map_enlarged_span(offset_y, y, y + h, coord_scale)
            pieces.append(
                OcrLine(
                    text=txt,
                    center_x=center_x,
                    center_y=center_y,
                    width=page_width,
                    height=page_height,
                    box_left=left,
                    box_top=top,
                    box_right=right,
                    box_bottom=bottom,
                )
            )
        word_lines.extend(pieces)
        text = " ".join(piece.text for piece in pieces)
        x0 = min(piece.box_left for piece in pieces)
        y0 = min(piece.box_top for piece in pieces)
        x1 = max(piece.box_right for piece in pieces)
        y1 = max(piece.box_bottom for piece in pieces)
        lines.append(
            OcrLine(
                text=text,
                center_x=(x0 + x1) / 2.0,
                center_y=(y0 + y1) / 2.0,
                width=page_width,
                height=page_height,
                box_left=x0,
                box_top=y0,
                box_right=x1,
                box_bottom=y1,
            )
        )
    return lines, word_lines


def ocr_page_from_bgr(bgr, width: int, height: int) -> OcrPage:
    import cv2

    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    gray = cv2.convertScaleAbs(gray, alpha=1.2, beta=0)
    lines, _words = _ocr_from_tesseract_gray(gray, width, height, psm=6)
    return OcrPage(lines=tuple(lines), width=width, height=height)


def ocr_lines_from_bgr_crop(
    bgr,
    x0: int,
    y0: int,
    x1: int,
    y1: int,
    page_width: int,
    page_height: int,
    *,
    scale: float = 2.0,
    psm: int | None = None,
) -> list[OcrLine]:
    """Segunda leitura: recorte ampliado + contraste (coordenadas na captura completa).

    psm=None preserva o comportamento anterior (uma linha, depois bloco se vazio).
    psm explícito lê só nesse modo — use 6 para uma região com várias linhas.
    """
    import cv2

    x0 = max(0, min(x0, page_width - 1))
    y0 = max(0, min(y0, page_height - 1))
    x1 = max(x0 + 1, min(x1, page_width))
    y1 = max(y0 + 1, min(y1, page_height))
    crop = bgr[y0:y1, x0:x1]
    if crop.size == 0:
        return []

    with _ponto("preparo"):
        enlarged = cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
        gray = cv2.cvtColor(enlarged, cv2.COLOR_BGR2GRAY)
        clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
        gray = clahe.apply(gray)
        gray = cv2.convertScaleAbs(gray, alpha=1.35, beta=12)

    lines, _words = _read_crop_gray(
        gray, page_width, page_height, x0, y0, scale, psm
    )
    return lines


def ocr_account_line_plain(
    bgr,
    x0: int,
    y0: int,
    x1: int,
    y1: int,
    page_width: int,
    page_height: int,
    *,
    scale: float = 3.0,
) -> list[OcrLine]:
    """Recorte da conta em cinza, ampliado, PSM 13, sem CLAHE nem contraste.

    O texto sai direto do PSM 13. O filtro de confiança das outras leituras
    descartava esta linha.
    """
    import cv2
    import pytesseract

    from tesseract_paths import configure_pytesseract

    configure_pytesseract()
    x0 = max(0, min(x0, page_width - 1))
    y0 = max(0, min(y0, page_height - 1))
    x1 = max(x0 + 1, min(x1, page_width))
    y1 = max(y0 + 1, min(y1, page_height))
    crop = bgr[y0:y1, x0:x1]
    if crop.size == 0:
        return []
    enlarged = cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    gray = cv2.cvtColor(enlarged, cv2.COLOR_BGR2GRAY)
    with _ponto("ocr"):
        text = pytesseract.image_to_string(
            gray, config="--psm 13 -c user_defined_dpi=300"
        ).strip()
    if not text:
        return []
    return [
        OcrLine(
            text=text,
            center_x=(x0 + x1) / 2.0,
            center_y=(y0 + y1) / 2.0,
            width=page_width,
            height=page_height,
            box_left=float(x0),
            box_top=float(y0),
            box_right=float(x1),
            box_bottom=float(y1),
        )
    ]


def ocr_region_from_bgr_crop(
    bgr,
    x0: int,
    y0: int,
    x1: int,
    y1: int,
    page_width: int,
    page_height: int,
    *,
    scale: float = 2.0,
    psm: int | None = None,
) -> tuple[list[OcrLine], list[OcrLine]]:
    """Uma leitura do recorte: linhas agrupadas e caixas de cada palavra."""
    import cv2

    x0 = max(0, min(x0, page_width - 1))
    y0 = max(0, min(y0, page_height - 1))
    x1 = max(x0 + 1, min(x1, page_width))
    y1 = max(y0 + 1, min(y1, page_height))
    crop = bgr[y0:y1, x0:x1]
    if crop.size == 0:
        return [], []
    with _ponto("preparo"):
        enlarged = cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
        gray = cv2.cvtColor(enlarged, cv2.COLOR_BGR2GRAY)
        clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
        gray = clahe.apply(gray)
        gray = cv2.convertScaleAbs(gray, alpha=1.35, beta=12)
    return _read_crop_gray(gray, page_width, page_height, x0, y0, scale, psm)


def _read_crop_gray(gray, page_width, page_height, x0, y0, scale, psm):
    primary = 7 if psm is None else psm
    lines, words = _ocr_from_tesseract_gray(
        gray,
        page_width,
        page_height,
        offset_x=float(x0),
        offset_y=float(y0),
        coord_scale=scale,
        psm=primary,
    )
    if psm is None and not lines:
        lines, words = _ocr_from_tesseract_gray(
            gray,
            page_width,
            page_height,
            offset_x=float(x0),
            offset_y=float(y0),
            coord_scale=scale,
            psm=6,
        )
    return lines, words


def line_to_hit(
    line: OcrLine,
    method: str = "ocr",
    label: str = "",
    ctx=None,
):
    from remoteapp_window import RelativeHit

    return RelativeHit(
        center_x=line.center_x,
        center_y=line.center_y,
        width=line.width,
        height=line.height,
        method=method,
        label=label or line.text[:40],
        capture_rect=ctx.rect if ctx else (0, 0, 0, 0),
        monitor_scale=ctx.monitor_scale if ctx else 1.0,
    )


def find_lines_matching(page: OcrPage, *substrings: str) -> list[OcrLine]:
    need = [normalize_text(s) for s in substrings]
    out: list[OcrLine] = []
    for line in page.lines:
        norm = line.normalized()
        if all(part in norm for part in need):
            out.append(line)
    return out


def find_lines_regex(page: OcrPage, pattern: str) -> list[OcrLine]:
    rx = re.compile(pattern, re.IGNORECASE)
    return [ln for ln in page.lines if rx.search(normalize_text(ln.text))]


def unique_hit_from_lines(
    lines: list[OcrLine], label: str
) -> tuple[object | None, str | None]:
    if not lines:
        return None, "texto alvo não encontrado"
    if len(lines) > 1:
        return None, "múltiplas correspondências de texto"
    return line_to_hit(lines[0], label=label), None
