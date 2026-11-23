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

# Linha da árvore, da esquerda para a direita: seta (só nos nós com filhos), ícone, texto.
# O ícone começa na mesma coluna em todos os itens de um nível, com ou sem seta e com ou
# sem seleção (medido nos recortes de 14 e 15/11/2026: 31, 47 e 63 px). A caixa da linha do
# OCR começa ora na seta, ora no ícone, ora no texto, e por isso não serve de recuo.
_SETA_MIN, _SETA_MAX = 3, 10  # largura do aglomerado da seta (medido: 4 a 7 px)
_LACUNA_SETA = 5        # colunas vazias entre a seta e o ícone (medido: 5 e 6 px); os traços do
#                         ícone de folha ficam a 2 ou 3 px um do outro e não são seta
_FUNDO = 215            # abaixo disto, em algum canal, a coluna tem tinta
_ALCANCE_DO_ROTULO = 30  # a caixa da linha lida começa até aqui depois do início do nó


def recuo_do_no(bgr, line: OcrLine, x_inicio: int, x_fim: int) -> float | None:
    """Coluna em que começa o ícone do item desta linha. None quando a linha não é um item.

    Lê só os pixels da faixa de 7 linhas no centro da linha lida, entre x_inicio e x_fim
    (a coluna da árvore). O primeiro aglomerado é a seta quando é estreito, vem separado e
    o seguinte é mais largo; nesse caso o nó começa no seguinte. Texto que começa longe do
    nó encontrado (painel central na mesma altura) não é item da árvore.
    """
    if bgr is None or not line.has_box():
        return None
    altura, largura = bgr.shape[:2]
    cy = int(round(line.center_y))
    y0, y1 = max(0, cy - 3), min(altura, cy + 4)
    x0, x1 = max(0, int(x_inicio)), min(largura, int(x_fim))
    if y1 <= y0 or x1 <= x0:
        return None
    ocupadas = (bgr[y0:y1, x0:x1].min(axis=2) < _FUNDO).any(axis=0)
    aglomerados: list[tuple[int, int]] = []
    coluna, total = 0, len(ocupadas)
    while coluna < total and len(aglomerados) < 2:
        if not ocupadas[coluna]:
            coluna += 1
            continue
        inicio = coluna
        while coluna < total and (ocupadas[coluna] or (coluna + 1 < total and ocupadas[coluna + 1])):
            coluna += 1
        aglomerados.append((inicio, coluna - 1))
    if not aglomerados:
        return None
    no = aglomerados[0]
    if len(aglomerados) == 2:
        seta, seguinte = aglomerados
        largura_seta = seta[1] - seta[0] + 1
        if (
            _SETA_MIN <= largura_seta <= _SETA_MAX
            and seguinte[0] - seta[1] - 1 >= _LACUNA_SETA
            and seguinte[1] - seguinte[0] + 1 > largura_seta
        ):
            no = seguinte
    recuo = float(x0 + no[0])
    if line.box_left > recuo + _ALCANCE_DO_ROTULO:
        return None
    return recuo


def rotulo_do_cabecalho(line: OcrLine, words: list[OcrLine], pattern: re.Pattern[str]) -> OcrLine | None:
    """Texto do cabeçalho do módulo, para o clique. O recuo do nó não entra aqui.

    Uma palavra do rótulo que casa com o módulo dá o ponto. Sem palavras na linha (item
    selecionado, lido à parte), vale a própria linha quando o texto é só o rótulo. Linha
    fundida com outro texto e sem a palavra do módulo não dá ponto.
    """
    casam = [word for word in rotulo_da_linha(line, words) if pattern.search(normalize_text(word.text))]
    if len(casam) == 1:
        return casam[0]
    if casam:
        return None
    tokens = normalize_text(line.text).split()
    if len(tokens) == 1 and pattern.search(tokens[0]) and line.has_box():
        return line
    return None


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


# Largura máxima da faixa azul de item selecionado (mesmo limite de rotulos_selecionados).
_LARGURA_MAX_FAIXA = 320


def _rotulo_isolado(line: OcrLine, rotulo: list[OcrLine], pattern: re.Pattern[str]) -> list[OcrLine]:
    """Item selecionado (texto claro na faixa azul), lido à parte pela faixa.

    O psm 6 lê mal o texto claro sobre azul (21/11/2026: "Consuttas)" no lugar de
    "Consultas"), e essas palavras não casam com o padrão. A linha da faixa vale como
    rótulo só se: o texto dela casa com o padrão, tem no máximo quatro palavras e é
    justa às palavras lidas na mesma caixa (não se estende ao painel central). Linha
    fundida com o painel ("Consultas 1. Jurid") nunca passa por aqui: as palavras dela
    casam e seguem a regra normal.
    """
    texto = normalize_text(line.text)
    if not line.has_box() or not pattern.search(texto) or len(texto.split()) > 4:
        return []
    if rotulo and line.box_right > max(word.box_right for word in rotulo) + 6:
        return []
    if line.box_right - line.box_left > _LARGURA_MAX_FAIXA:
        return []  # sem palavras para medir: só a largura de uma faixa de item selecionado
    return [line]


def _alvo_do_rotulo(
    lines: list[OcrLine],
    words: list[OcrLine],
    pattern: re.Pattern[str],
    y0: float,
    y1: float,
    recuo_minimo: float,
) -> AlvoMenu:
    """Rótulo único entre y0 e y1 e mais recuado que o cabeçalho do módulo.

    Inclui o item selecionado (destacado), que o psm 6 não lê e entra só pela faixa azul."""
    achados: list[tuple[float, float]] = []
    for line in lines:
        if not (y0 < line.center_y < y1) or not line.has_box():
            continue
        if line.box_left <= recuo_minimo + _TOLERANCIA_RECUO:
            continue
        rotulo = rotulo_da_linha(line, words)
        if not pattern.search(normalize_text(" ".join(word.text for word in rotulo))):
            rotulo = _rotulo_isolado(line, rotulo, pattern)
        if not rotulo:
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


def consultas_recolhido(
    lines: list[OcrLine],
    modulo: str,
    module_patterns: dict[str, re.Pattern[str]],
    consultas_pattern: re.Pattern[str],
) -> bool | None:
    """Estado de "Consultas" no grupo do módulo, lido numa captura.

    True: "Consultas" único e nenhum item mais recuado que ele até o fim do grupo
    (recolhido). False: há item mais recuado abaixo dele (aberto). None: grupo ilegível ou
    "Consultas" ausente/ambíguo -- na dúvida não se afirma nada.
    """
    grupo = _grupo_confirmado(lines, modulo, module_patterns)
    if grupo is None:
        return None
    topo, fim, recuo = grupo
    candidatos = [
        line
        for line in lines
        if line.has_box()
        and topo < line.center_y < fim
        and line.box_left > recuo + _TOLERANCIA_RECUO
        and _short(line, 24)
        and consultas_pattern.search(normalize_text(line.text))
    ]
    if len(candidatos) != 1:
        return None
    consultas = candidatos[0]
    return not any(
        line.has_box()
        and consultas.box_bottom + 2 < line.center_y < fim
        and line.box_left > consultas.box_left + _TOLERANCIA_RECUO
        for line in lines
    )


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
