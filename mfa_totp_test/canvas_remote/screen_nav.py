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


@dataclass(frozen=True)
class AlvoMenu:
    """Ponto de clique de um rótulo do menu. Sem ponto, nada é clicado."""

    x: float | None
    y: float | None
    motivo: str  # "ok", "ausente" ou "ambiguo"

    @property
    def ponto(self) -> tuple[float, float] | None:
        if self.motivo != "ok" or self.x is None or self.y is None:
            return None
        return self.x, self.y


# A linha OCR do menu pode vir fundida com o texto do painel central. As
# palavras do mesmo rótulo ficam a poucos pixels uma da outra; o painel
# central começa depois de uma lacuna de várias alturas de linha.
_LACUNA_ROTULO = 2.5
_ALCANCE_DECORACAO = 48.0
_PALAVRA = re.compile(r"[a-z]{3}")


def rotulo_da_linha(line: OcrLine, words: list[OcrLine]) -> list[OcrLine]:
    """Palavras iniciais da linha que formam o rótulo, sem o painel central."""
    altura = max(1.0, line.box_bottom - line.box_top)
    na_linha = [
        word
        for word in words
        if line.box_left - 2 <= word.box_left
        and word.box_right <= line.box_right + 2
        and line.box_top - 2 <= word.center_y <= line.box_bottom + 2
    ]
    na_linha.sort(key=lambda word: word.box_left)
    segmentos: list[list[OcrLine]] = [[]]
    for word in na_linha:
        if segmentos[-1] and word.box_left - segmentos[-1][-1].box_right > altura * _LACUNA_ROTULO:
            segmentos.append([])
        segmentos[-1].append(word)
    # Ícone e seta do nó entram na lacuna curta, mas não são texto do rótulo.
    limpos = [[word for word in seg if len(normalize_text(word.text)) >= 2] for seg in segmentos]
    # Numa linha baixa (sem ascendentes) a seta do nó vira um segmento só dela e o ícone,
    # que não é lido, abre a lacuna antes do rótulo. Segmento sem palavra não é o rótulo:
    # vale o seguinte, desde que comece logo depois da seta e do ícone (não no painel central).
    alcance = line.box_left + max(_ALCANCE_DECORACAO, altura * 4)
    for indice, seg in enumerate(limpos):
        if not any(_PALAVRA.search(normalize_text(word.text)) for word in seg):
            continue
        if indice and seg[0].box_left > alcance:
            break
        return seg
    return limpos[0]


# Recuo de um nível da árvore do menu é maior que esta tolerância de OCR.
_TOLERANCIA_RECUO = 8.0


def _grupo_confirmado(
    lines: list[OcrLine],
    modulo: str,
    module_patterns: dict[str, re.Pattern[str]],
) -> tuple[float, float, float] | None:
    """Grupo do módulo: (y do cabeçalho, y do fim, recuo do cabeçalho).

    O fim é o primeiro item do mesmo nível do cabeçalho abaixo dele (por
    exemplo "Administrativo") ou o próximo módulo conhecido, o que vier antes.
    Sem cabeçalho legível o grupo não existe.
    """
    pattern = module_patterns.get(modulo)
    if pattern is None:
        return None
    span = group_span(lines, modulo, module_patterns)
    if span is None:
        return None
    cabecalhos = [
        line
        for line in lines
        if _short(line, 24) and line.has_box() and pattern.search(normalize_text(line.text))
    ]
    if not cabecalhos:
        return None
    cabecalho = min(cabecalhos, key=lambda line: line.center_y)
    fim = span[1]
    for line in lines:
        if (
            cabecalho.center_y < line.center_y < fim
            and line.has_box()
            and abs(line.box_left - cabecalho.box_left) <= _TOLERANCIA_RECUO
        ):
            fim = line.center_y
    return cabecalho.center_y, fim, cabecalho.box_left


def grupo_expandido(
    lines: list[OcrLine],
    modulo: str,
    module_patterns: dict[str, re.Pattern[str]],
) -> bool:
    """Há item mais recuado que o cabeçalho dentro do grupo: o módulo já está aberto."""
    grupo = _grupo_confirmado(lines, modulo, module_patterns)
    if grupo is None:
        return False
    topo, fim, recuo = grupo
    # Filho fica numa linha abaixo da do cabeçalho. Um resto do painel central lido na
    # mesma linha do cabeçalho (15/11/2026: "4. Jurid" ao lado de "Financeiro" recolhido)
    # não é filho.
    pattern = module_patterns[modulo]
    bases = [
        line.box_bottom
        for line in lines
        if line.has_box() and _short(line, 24) and line.center_y == topo and pattern.search(normalize_text(line.text))
    ]
    base = max(bases) if bases else topo
    return any(
        line.has_box()
        and base + 2 < line.center_y < fim
        and line.box_left > recuo + _TOLERANCIA_RECUO
        for line in lines
    )


def _alvo_do_rotulo(
    lines: list[OcrLine],
    words: list[OcrLine],
    pattern: re.Pattern[str],
    y0: float,
    y1: float,
    recuo_minimo: float,
) -> AlvoMenu:
    """Rótulo único entre y0 e y1 e mais recuado que o cabeçalho do módulo."""
    achados: list[tuple[float, float]] = []
    for line in lines:
        if not (y0 < line.center_y < y1) or not line.has_box():
            continue
        if line.box_left <= recuo_minimo + _TOLERANCIA_RECUO:
            continue
        rotulo = rotulo_da_linha(line, words)
        if not rotulo:
            continue
        texto = normalize_text(" ".join(word.text for word in rotulo))
        if not pattern.search(texto):
            continue
        esquerda = min(word.box_left for word in rotulo)
        direita = max(word.box_right for word in rotulo)
        topo = min(word.box_top for word in rotulo)
        base = max(word.box_bottom for word in rotulo)
        achados.append(((esquerda + direita) / 2, (topo + base) / 2))
    if not achados:
        return AlvoMenu(None, None, "ausente")
    if len(achados) > 1:
        return AlvoMenu(None, None, "ambiguo")
    return AlvoMenu(achados[0][0], achados[0][1], "ok")


def alvo_consultas(
    lines: list[OcrLine],
    words: list[OcrLine],
    modulo: str,
    module_patterns: dict[str, re.Pattern[str]],
    consultas_pattern: re.Pattern[str],
) -> AlvoMenu:
    """"Consultas" dentro do grupo do módulo, pelas palavras do rótulo."""
    grupo = _grupo_confirmado(lines, modulo, module_patterns)
    if grupo is None:
        return AlvoMenu(None, None, "ausente")
    return _alvo_do_rotulo(lines, words, consultas_pattern, grupo[0], grupo[1], grupo[2])


def alvo_filho(
    lines: list[OcrLine],
    words: list[OcrLine],
    modulo: str,
    module_patterns: dict[str, re.Pattern[str]],
    child_pattern: re.Pattern[str],
    consultas_pattern: re.Pattern[str],
) -> AlvoMenu:
    """Filho de "Consultas" dentro do grupo confirmado do módulo.

    "Consultas" ambíguo não clica em nada. "Consultas" ausente (por exemplo,
    ilegível quando selecionado) não amplia a busca: o filho continua restrito
    ao grupo (do cabeçalho do módulo até o próximo item do mesmo nível),
    mais recuado que o cabeçalho e com correspondência única.
    """
    grupo = _grupo_confirmado(lines, modulo, module_patterns)
    if grupo is None:
        return AlvoMenu(None, None, "ausente")
    pai = _alvo_do_rotulo(lines, words, consultas_pattern, grupo[0], grupo[1], grupo[2])
    if pai.motivo == "ambiguo":
        return AlvoMenu(None, None, "ambiguo")
    y0 = pai.y if pai.y is not None else grupo[0]
    return _alvo_do_rotulo(lines, words, child_pattern, y0, grupo[1], grupo[2])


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
