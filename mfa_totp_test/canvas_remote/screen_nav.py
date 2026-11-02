"""Menu do módulo: grupo, formulário, identificação e destaque são fatos separados."""

from __future__ import annotations

import re
from dataclasses import dataclass

from remoteapp_ocr import OcrLine, normalize_text


@dataclass(frozen=True)
class ScreenFacts:
    form_present: bool
    identified: str | None
    highlight: str | None
    form_module: str | None = None


def module_confirmed(facts: ScreenFacts, modulo: str) -> bool:
    """Aba ativa e formulário confirmam o módulo. Corpo vazio não é contradição."""
    if not facts.form_present or facts.identified != modulo:
        return False
    if facts.form_module is not None and facts.form_module != modulo:
        return False
    if facts.highlight is not None and facts.highlight != modulo:
        return False
    return True


def choose_active_tab(scores: list[tuple[str, float]]) -> str | None:
    """Entre abas abertas, a mais clara é a ativa. Empate não escolhe."""
    ordered = sorted(scores, key=lambda item: item[1], reverse=True)
    if not ordered:
        return None
    if len(ordered) == 1:
        return ordered[0][0]
    if ordered[0][1] - ordered[1][1] < 6:
        return None
    return ordered[0][0]


def confirmation_block(facts: ScreenFacts, modulo: str) -> str | None:
    """Ausência fica separada de conteúdo ou aba de outro módulo."""
    if module_confirmed(facts, modulo):
        return None
    if not facts.form_present:
        return "formulario ausente"
    if facts.form_module is not None and facts.form_module != modulo:
        return "conteudo de outro modulo"
    if facts.identified is not None and facts.identified != modulo:
        return "aba de outro modulo"
    if facts.highlight is not None and facts.highlight != modulo:
        return "destaque de outro modulo"
    return "modulo nao identificado"


def _short(line: OcrLine, limit: int = 42) -> bool:
    return len(normalize_text(line.text)) <= limit


def module_headers(
    lines: list[OcrLine], patterns: dict[str, re.Pattern[str]]
) -> list[tuple[float, str]]:
    found: list[tuple[float, str]] = []
    for name, pattern in patterns.items():
        hits = [
            line
            for line in lines
            if _short(line, 24) and pattern.search(normalize_text(line.text))
        ]
        if not hits:
            continue
        hits.sort(key=lambda line: line.center_y)
        found.append((hits[0].center_y, name))
    found.sort()
    return found


def group_span(
    lines: list[OcrLine], modulo: str, patterns: dict[str, re.Pattern[str]]
) -> tuple[float, float] | None:
    headers = module_headers(lines, patterns)
    for index, (y, name) in enumerate(headers):
        if name != modulo:
            continue
        nxt = headers[index + 1][0] if index + 1 < len(headers) else float("inf")
        return y, nxt
    return None


def consultas_in_group(
    lines: list[OcrLine],
    modulo: str,
    module_patterns: dict[str, re.Pattern[str]],
    consultas_pattern: re.Pattern[str],
) -> OcrLine | None:
    span = group_span(lines, modulo, module_patterns)
    if span is None:
        return None
    y0, y1 = span
    hits = [
        line
        for line in lines
        if y0 < line.center_y < y1
        and consultas_pattern.search(normalize_text(line.text))
        and _short(line)
    ]
    if not hits:
        return None
    hits.sort(key=lambda line: line.center_y)
    return hits[0]


def child_in_group(
    lines: list[OcrLine],
    modulo: str,
    module_patterns: dict[str, re.Pattern[str]],
    child_pattern: re.Pattern[str],
    consultas_pattern: re.Pattern[str],
) -> OcrLine | None:
    span = group_span(lines, modulo, module_patterns)
    if span is None:
        return None
    consultas = consultas_in_group(lines, modulo, module_patterns, consultas_pattern)
    y0 = consultas.center_y if consultas is not None else span[0]
    y1 = span[1]
    hits = [
        line
        for line in lines
        if y0 < line.center_y < y1
        and child_pattern.search(normalize_text(line.text))
        and _short(line)
    ]
    if not hits:
        return None
    hits.sort(key=lambda line: (len(normalize_text(line.text)), line.center_y))
    return hits[0]


def _matching_tabs(
    tab_lines: list[OcrLine], child_patterns: dict[str, re.Pattern[str]]
) -> list[tuple[str, list[OcrLine]]]:
    found: list[tuple[str, list[OcrLine]]] = []
    for name, pattern in child_patterns.items():
        hits = [
            line
            for line in tab_lines
            if pattern.search(normalize_text(line.text)) and _short(line, 40)
        ]
        if hits:
            found.append((name, hits))
    return found


def identified_from_tabs(
    tab_lines: list[OcrLine],
    child_patterns: dict[str, re.Pattern[str]],
    active_lines: list[OcrLine] | None = None,
) -> str | None:
    """Um título basta. Com os dois, vale a aba ativa, não a mera presença."""
    found = _matching_tabs(tab_lines, child_patterns)
    if len(found) == 1:
        return found[0][0]
    if len(found) < 2 or not active_lines:
        return None
    chosen = [
        name
        for name, hits in found
        if any(hit == active for hit in hits for active in active_lines)
    ]
    if len(chosen) == 1:
        return chosen[0]
    return None


def form_module_from_lines(
    lines: list[OcrLine], child_patterns: dict[str, re.Pattern[str]]
) -> str | None:
    found = [name for name, _hits in _matching_tabs(lines, child_patterns)]
    if len(found) == 1:
        return found[0]
    return None
