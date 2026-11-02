"""Região do menu de contexto a partir dos próprios itens, nos dois lados."""

from __future__ import annotations

import re

from remoteapp_ocr import OcrLine, normalize_text

_MENU = (
    "copia",
    "reenviar",
    "classificar",
    "bloquear",
    "limpar cache",
    "limpar cookies",
    "opcoes de cabecalho",
    "copiar resposta",
    "copiar tudo",
    "copiar todos",
)
_SKIP_BASH = ("tudo", "todos", "todas", "cmd", "powershell", "fetch", "node")


def _is_copia_label(text: str) -> bool:
    return re.search(r"^copia\b", text) is not None


def _menu_line(line: OcrLine) -> bool:
    text = normalize_text(line.text)
    if text.startswith("copiar") or text.startswith("copia"):
        return True
    return any(token in text for token in _MENU)


def cluster_menu(lines: list[OcrLine]) -> list[OcrLine] | None:
    """Agrupa só itens de menu que compartilham a borda esquerda. Ignora texto vizinho."""
    seeds = [line for line in lines if _menu_line(line)]
    anchors = [
        line
        for line in seeds
        if _is_copia_label(normalize_text(line.text))
        or "classificar" in normalize_text(line.text)
        or "reenviar" in normalize_text(line.text)
    ]
    if not anchors:
        return None
    anchor = min(
        anchors,
        key=lambda line: (0 if _is_copia_label(normalize_text(line.text)) else 1, line.center_y),
    )
    cluster = [
        line
        for line in seeds
        if abs(line.box_left - anchor.box_left) <= 36
        and abs(line.center_y - anchor.center_y) <= 420
    ]
    return cluster or None


def menu_rect(cluster: list[OcrLine]) -> tuple[float, float, float, float]:
    return (
        min(line.box_left for line in cluster),
        min(line.box_top for line in cluster),
        max(line.box_right for line in cluster),
        max(line.box_bottom for line in cluster),
    )


def copia_line(cluster: list[OcrLine] | None) -> OcrLine | None:
    if not cluster:
        return None
    hits = [line for line in cluster if _is_copia_label(normalize_text(line.text))]
    if not hits:
        return None
    hits.sort(key=lambda line: line.center_y)
    return hits[0]


def copy_step(lines: list[OcrLine]) -> tuple[str, OcrLine | None]:
    """Bash já visível é o clique. Não há dispensa entre abrir o submenu e esse clique."""
    bash = _bash_token(lines)
    if bash is not None:
        return "clicar_bash", bash
    hits = [line for line in lines if _is_copia_label(normalize_text(line.text))]
    if not hits:
        return "ausente", None
    hits.sort(key=lambda line: line.center_y)
    return "abrir_copia", hits[0]


def copy_plan(lines: list[OcrLine]) -> list[str]:
    kind, _line = copy_step(lines)
    if kind == "clicar_bash":
        return ["clicar_bash"]
    if kind == "abrir_copia":
        return ["abrir_copia", "clicar_bash"]
    return ["ausente"]


def arrow_point(cluster: list[OcrLine], copia: OcrLine) -> tuple[float, float]:
    """Ponto na borda direita do próprio menu, na altura de Cópia."""
    left, _top, right, _bottom = menu_rect(cluster)
    x = min(max(right - 6, left + 2), right - 2)
    return x, copia.center_y


def bash_item(lines: list[OcrLine], cluster: list[OcrLine] | None) -> OcrLine | None:
    if not cluster:
        return None
    left, _top, right, _bottom = menu_rect(cluster)
    outside = [
        line
        for line in lines
        if line.center_x < left - 8 or line.center_x > right + 8
    ]
    return _bash_token(outside)


def _bash_token(lines: list[OcrLine]) -> OcrLine | None:
    ordered = sorted(lines, key=lambda line: (line.center_y, line.center_x))
    groups: list[list[OcrLine]] = []
    for line in ordered:
        if groups and abs(line.center_y - groups[-1][0].center_y) <= 14:
            groups[-1].append(line)
        else:
            groups.append([line])
    for group in groups:
        text = normalize_text(" ".join(line.text for line in group))
        if any(word in text for word in _SKIP_BASH):
            continue
        if "curl" in text and "bash" in text:
            bash = [line for line in group if "bash" in normalize_text(line.text)]
            return bash[0] if bash else group[-1]
    return None


def plan_dismiss(*, menu_open: bool, devtools_open: bool, canvas_focused: bool) -> str:
    """Escape só com o canvas focado. Não devolve um clique fora do menu."""
    if not menu_open:
        return "ja_fechado"
    if not devtools_open:
        return "devtools_ausente"
    if not canvas_focused:
        return "focar_canvas"
    return "escape"


def dismiss_outcome(*, menu_open: bool, devtools_open: bool) -> str:
    if not devtools_open:
        return "devtools_fechou"
    if menu_open:
        return "menu_aberto"
    return "fechado"
