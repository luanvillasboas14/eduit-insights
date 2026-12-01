"""Painel da Rede: filtro, cabeçalho e coluna Nome em caixas de palavra."""

from __future__ import annotations

import re
from dataclasses import dataclass

from canvas_remote.context_menu import cluster_menu, menu_rect
from remoteapp_ocr import OcrLine, normalize_text

HEADER_TOKENS = (
    "nome",
    "status",
    "tipo",
    "iniciador",
    "tamanho",
    "hora",
    "tempo",
    "cascata",
)
Box = tuple[float, float, float, float]


@dataclass(frozen=True)
class NetworkLayout:
    panel: Box
    filter_band: Box
    header_top: float
    header_bottom: float
    columns: dict[str, tuple[float, float]]
    data: Box


@dataclass(frozen=True)
class Selection:
    word: OcrLine | None
    reason: str
    table: Box | None = None
    details: Box | None = None
    menu: Box | None = None
    candidate_boxes: tuple = ()
    own: bool = False
    others: int = 0


_DETAIL_TOKENS = (
    "cabecalho",
    "url da solicitacao",
    "status code",
    "request method",
)


def split_header_columns(line: OcrLine) -> dict[str, tuple[float, float]]:
    """Reparte um cabeçalho mesmo quando o OCR junta os tokens numa linha."""
    text = normalize_text(line.text)
    if not text or line.box_right <= line.box_left:
        return {}
    spans: list[tuple[int, int, str]] = []
    cursor = 0
    for token in HEADER_TOKENS:
        idx = text.find(token, cursor)
        if idx < 0:
            continue
        spans.append((idx, idx + len(token), token))
        cursor = idx + len(token)
    if not any(token == "nome" for _start, _end, token in spans):
        return {}
    width = line.box_right - line.box_left
    nchars = max(len(text), 1)
    columns: dict[str, tuple[float, float]] = {}
    for start, end, token in spans:
        columns[token] = (
            line.box_left + width * start / nchars,
            line.box_left + width * end / nchars,
        )
    return columns


def nome_column(columns: dict[str, tuple[float, float]]) -> tuple[float, float] | None:
    if "nome" not in columns:
        return None
    left = columns["nome"][0]
    later = [start for start, _end in columns.values() if start > left + 0.5]
    right = min(later) if later else columns["nome"][1]
    return left, right


def _column_end(columns: dict[str, tuple[float, float]], token: str) -> float:
    left = columns[token][0]
    later = [start for start, _end in columns.values() if start > left + 0.5]
    return min(later) if later else columns[token][1]


def header_item(items: list[OcrLine]) -> OcrLine | None:
    best: OcrLine | None = None
    best_n = 1
    for item in items:
        columns = split_header_columns(item)
        count = len(columns)
        if "nome" not in columns or count < 2:
            continue
        if best is None or count > best_n or (count == best_n and item.center_y < best.center_y):
            best = item
            best_n = count
    return best


def header_word_columns(
    items: list[OcrLine],
) -> tuple[float, float, dict[str, tuple[float, float]]] | None:
    """Limites pelas caixas das palavras do cabeçalho. O vão entre colunas não entra na conta."""
    words: list[tuple[str, OcrLine]] = []
    for item in items:
        token = normalize_text(item.text)
        if token not in HEADER_TOKENS or item.box_right - item.box_left > 180:
            continue
        words.append((token, item))
    best: dict[str, OcrLine] | None = None
    for _token, nome in words:
        if normalize_text(nome.text) != "nome":
            continue
        band: dict[str, OcrLine] = {}
        for token, item in words:
            if abs(item.center_y - nome.center_y) > 12:
                continue
            current = band.get(token)
            if current is None or item.center_x < current.center_x:
                band[token] = item
        if "status" not in band or len(band) < 2:
            continue
        if best is None or len(band) > len(best):
            best = band
    if not best:
        return None
    ordered = sorted(best.items(), key=lambda pair: pair[1].center_x)
    columns: dict[str, tuple[float, float]] = {}
    for index, (token, item) in enumerate(ordered):
        nxt = ordered[index + 1][1].box_left if index + 1 < len(ordered) else item.box_right
        columns[token] = (item.box_left, max(item.box_right, nxt))
    tops = [item.box_top for item in best.values()]
    bottoms = [item.box_bottom for item in best.values()]
    return min(tops), max(bottoms), columns


def _detail_marker(item: OcrLine) -> bool:
    text = normalize_text(item.text)
    return any(token in text for token in _DETAIL_TOKENS)


def layout_with_covered_status(panel: Box, items: list[OcrLine]) -> NetworkLayout | None:
    """Nome continua visível e o painel de Cabeçalhos marca o fim da lista."""
    nomes = [
        item
        for item in items
        if normalize_text(item.text) == "nome" and item.box_right - item.box_left <= 180
    ]
    if not nomes:
        return None
    nome = min(nomes, key=lambda item: item.center_y)
    drawer_left: float | None = None
    for item in items:
        if not _detail_marker(item) or item.box_left <= nome.box_right:
            continue
        drawer_left = item.box_left if drawer_left is None else min(drawer_left, item.box_left)
    if drawer_left is None:
        return None
    x0, y0, x1, y1 = panel
    return NetworkLayout(
        panel=panel,
        filter_band=(x0, y0, x1, nome.box_top),
        header_top=nome.box_top,
        header_bottom=nome.box_bottom,
        columns={"nome": (nome.box_left, drawer_left)},
        data=(x0, nome.box_bottom, min(x1, drawer_left), y1),
    )


def layout_of(panel: Box, items: list[OcrLine]) -> NetworkLayout | None:
    x0, y0, x1, y1 = panel
    words = header_word_columns(items)
    if words is not None:
        header_top, header_bottom, columns = words
    else:
        header = header_item(items)
        if header is None:
            return layout_with_covered_status(panel, items)
        header_top, header_bottom = header.box_top, header.box_bottom
        columns = split_header_columns(header)
    return NetworkLayout(
        panel=panel,
        filter_band=(x0, y0, x1, header_top),
        header_top=header_top,
        header_bottom=header_bottom,
        columns=columns,
        data=(x0, header_bottom, x1, y1),
    )


def _intersects(line: OcrLine, box: Box) -> bool:
    x0, y0, x1, y1 = box
    return not (
        line.box_right < x0 or line.box_left > x1 or line.box_bottom < y0 or line.box_top > y1
    )


def _inside(line: OcrLine, box: Box) -> bool:
    x0, y0, x1, y1 = box
    return x0 <= line.center_x <= x1 and y0 <= line.center_y <= y1


def _row_has_200(
    words: list[OcrLine],
    layout: NetworkLayout,
    name: OcrLine,
) -> bool:
    status = "status" if "status" in layout.columns else None
    for other in words:
        if other is name or abs(other.center_y - name.center_y) > 12:
            continue
        if not re.search(r"\b200\b", normalize_text(other.text)):
            continue
        if status is None:
            return other.center_x > name.center_x
        left = layout.columns[status][0]
        right = _column_end(layout.columns, status)
        if left <= other.center_x < right:
            return True
    return False


def request_word(
    words: list[OcrLine],
    layout: NetworkLayout,
    name_re: re.Pattern[str],
) -> OcrLine | None:
    hits = request_words(words, layout, name_re)
    return hits[0] if hits else None


def request_words(
    words: list[OcrLine],
    layout: NetworkLayout,
    name_re: re.Pattern[str],
) -> list[OcrLine]:
    """Todas as linhas do módulo com status 200, de cima para baixo."""
    span = nome_column(layout.columns)
    if span is None:
        return []
    left, right = span
    hits: list[OcrLine] = []
    for word in words:
        if _intersects(word, layout.filter_band) or _inside(word, layout.filter_band):
            continue
        if not _inside(word, layout.data) or word.center_y <= layout.header_bottom:
            continue
        if not (left <= word.center_x < right):
            continue
        compact = normalize_text(word.text).replace(" ", "")
        if not name_re.search(compact):
            continue
        if not _row_has_200(words, layout, word):
            continue
        hits.append(word)
    hits.sort(key=lambda word: (word.center_y, word.center_x))
    return hits


def module_rows(
    words: list[OcrLine],
    layout: NetworkLayout,
    name_re: re.Pattern[str],
) -> list[OcrLine]:
    """Todas as linhas do módulo na coluna Nome (qualquer status), de cima para baixo."""
    region = details_region(words, layout)
    names = [
        word
        for word in _column_words(words, layout)
        if name_re.search(_compact(word.text))
        and not (region is not None and _inside_details(word, region))
    ]
    names.sort(key=lambda word: (word.center_y, word.center_x))
    return names


def row_has_type(words: list[OcrLine], layout: NetworkLayout, name: OcrLine, prefixo: str) -> bool:
    """A linha de ``name`` tem, na coluna Tipo, um texto que começa por ``prefixo`` (ex.: "docu").
    Sem coluna Tipo identificada: False (nada é presumido)."""
    if "tipo" not in layout.columns:
        return False
    left = layout.columns["tipo"][0]
    right = _column_end(layout.columns, "tipo")
    for other in words:
        if other is name or abs(other.center_y - name.center_y) > 12:
            continue
        if left <= other.center_x < right and normalize_text(other.text).replace(" ", "").startswith(prefixo):
            return True
    return False


def _compact(text: str) -> str:
    return re.sub(r"[^\w]", "", normalize_text(text))


def _column_words(words: list[OcrLine], layout: NetworkLayout) -> list[OcrLine]:
    span = nome_column(layout.columns)
    if span is None:
        return []
    left, right = span
    found: list[OcrLine] = []
    seen: set[tuple[str, int, int]] = set()
    for word in words:
        if _intersects(word, layout.filter_band) or _inside(word, layout.filter_band):
            continue
        if not _inside(word, layout.data) or word.center_y <= layout.header_bottom:
            continue
        if not (left <= word.center_x < right):
            continue
        if word.box_right - word.box_left > (right - left) + 8:
            continue
        key = (_compact(word.text), round(word.center_x), round(word.center_y))
        if key in seen:
            continue
        seen.add(key)
        found.append(word)
    return found


_FOOTER_TOKENS = ("solicitac", "transferid", "recursos")
_MENU_PREFIXES = ("copia", "copiar", "reenviar", "classificar")


def _menu_text(item: OcrLine) -> bool:
    text = normalize_text(item.text)
    return text.startswith(_MENU_PREFIXES)


def _footer_limit(items: list[OcrLine], layout: NetworkLayout) -> float:
    tops = [
        item.box_top
        for item in items
        if any(token in normalize_text(item.text) for token in _FOOTER_TOKENS)
    ]
    return min(tops) if tops else layout.panel[3]


def _menu_box(items: list[OcrLine]) -> Box | None:
    cluster = cluster_menu(items)
    if not cluster:
        return None
    return menu_rect(cluster)


def details_region(items: list[OcrLine], layout: NetworkLayout) -> Box | None:
    """Painel de detalhes só depois de um marcador próprio. A tabela não o delimita."""
    span = nome_column(layout.columns)
    if span is None:
        return None
    _nome_left, nome_right = span
    footer = _footer_limit(items, layout)
    markers = [
        item
        for item in items
        if _detail_marker(item)
        and not _menu_text(item)
        and item.box_left >= nome_right - 1
        and item.center_y < footer
    ]
    if not markers:
        return None
    left = min(item.box_left for item in markers)
    top = min(item.box_top for item in markers)
    right = max(layout.panel[2], max(item.box_right for item in markers))
    return left, top, right, footer


def _inside_details(item: OcrLine, region: Box) -> bool:
    left, top, right, bottom = region
    if item.box_left < left - 2 or _menu_text(item):
        return False
    return left <= item.center_x <= right and top <= item.center_y < bottom


def selected_request(
    words: list[OcrLine],
    layout: NetworkLayout,
    name_re: re.Pattern[str],
    details: list[OcrLine] | None = None,
) -> Selection:
    """Confirma a linha selecionada. Texto à direita de Nome não é o painel de detalhes."""
    column = _column_words(words, layout)
    names = [word for word in column if name_re.search(_compact(word.text))]
    boxes = tuple((word.box_left, word.box_top, word.box_right, word.box_bottom) for word in names)
    evidence = words if details is None else details
    region = details_region(evidence, layout)
    menu = _menu_box(evidence)
    base = dict(
        table=layout.data,
        details=region,
        menu=menu,
        candidate_boxes=boxes,
        own=False,
        others=0,
    )
    if not names:
        return Selection(None, "linha_selecionada_ausente", **base)
    if region is None:
        return Selection(None, "painel_detalhes_ausente", **base)
    parts = [_compact(item.text) for item in evidence if _inside_details(item, region)]
    detail = "".join(parts)
    own = name_re.search(detail) is not None
    others = [
        word
        for word in column
        if not name_re.search(_compact(word.text))
        and len(_compact(word.text)) >= 6
        and _compact(word.text) in detail
    ]
    base.update(own=own, others=len(others))
    if others and not own:
        return Selection(None, "outra_requisicao_selecionada", **base)
    if own and len(names) == 1 and not others:
        names.sort(key=lambda word: (word.center_y, word.center_x))
        return Selection(names[0], "ok", **base)
    if own and len(names) > 1:
        return Selection(None, "selecao_ambigua", **base)
    if own and others:
        return Selection(None, "detalhe_com_mais_de_uma_requisicao", **base)
    return Selection(None, "detalhe_sem_a_requisicao", **base)


def list_target(
    words: list[OcrLine],
    layout: NetworkLayout,
    name_re: re.Pattern[str],
) -> tuple[OcrLine | None, str]:
    """Primeira linha do módulo na lista, de cima para baixo."""
    region = details_region(words, layout)
    names = [
        word
        for word in _column_words(words, layout)
        if name_re.search(_compact(word.text))
        and not (region is not None and _inside_details(word, region))
    ]
    if not names:
        return None, "linha_ausente"
    names.sort(key=lambda word: (word.center_y, word.center_x))
    chosen = names[0]
    if len(names) > 1:
        return chosen, "primeira_lista"
    listed = request_word(words, layout, name_re)
    if listed is not None and abs(listed.center_y - chosen.center_y) <= 12:
        return chosen, "tabela_200"
    return chosen, "lista"


def url_ocr_note(items: list[OcrLine], layout: NetworkLayout, name_re: re.Pattern[str]) -> str:
    """Diagnóstico da URL no painel. Não autoriza nem impede a cópia."""
    region = details_region(items, layout)
    if region is None:
        return "ocr_url painel_ausente"
    inside = [item for item in items if _inside_details(item, region)]
    joined = "".join(_compact(item.text) for item in inside)
    per_line = any(name_re.search(_compact(item.text)) for item in inside)
    if name_re.search(joined):
        return "ocr_url reconhecida" if per_line else "ocr_url quebrada_reconhecida_no_conjunto"
    return "ocr_url nao_reconhecida"


def _more_filters(line: OcrLine) -> bool:
    text = normalize_text(line.text)
    return "mais filtro" in text or "more filter" in text


def _filter_compact(line: OcrLine) -> str:
    return normalize_text(line.text).replace(" ", "")


def filter_field_line(lines: list[OcrLine], *, list_top: float | None = None) -> OcrLine | None:
    """Campo da barra de filtro. Uma linha da lista não serve."""
    pool = [line for line in lines if list_top is None or line.center_y < list_top - 8]
    anchors = [line for line in pool if _more_filters(line)]
    if not anchors:
        if list_top is None:
            return None
        placeholders = [
            line for line in pool if normalize_text(line.text) in {"filtro", "filter"}
        ]
        return placeholders[0] if len(placeholders) == 1 else None
    anchor = min(anchors, key=lambda line: line.center_y)
    row: list[OcrLine] = []
    for line in pool:
        if abs(line.center_y - anchor.center_y) > 18:
            continue
        if line.box_right > anchor.box_left - 12:
            continue
        text = normalize_text(line.text)
        if "inverter" in text or text in {"invert", "invertido"}:
            continue
        row.append(line)
    if not row:
        return None

    def rank(line: OcrLine) -> tuple[int, int, float]:
        compact = _filter_compact(line)
        valued = int(
            any(token in compact for token in ("consultatesouraria", "consultaacademico", "wsvcon01", "jsf", "filtro"))
        )
        return (-valued, len(compact), line.center_x)

    row.sort(key=rank)
    return row[0]


def filter_line_ok(line: OcrLine | None, *, list_top: float | None = None) -> bool:
    """A linha é o campo do filtro, acima da lista (sem olhar o texto digitado)."""
    if line is None or _more_filters(line):
        return False
    if list_top is not None and line.center_y >= list_top - 4:
        return False
    compact = _filter_compact(line)
    return "maisfiltro" not in compact and "morefilter" not in compact


def filter_confirmed(line: OcrLine | None, stem: str, *, list_top: float | None = None) -> bool:
    """O texto precisa estar na linha do campo, acima da lista."""
    return filter_line_ok(line, list_top=list_top) and stem in _filter_compact(line)


def sanitize_filter_text(text: str) -> str:
    folded = normalize_text(text)
    if "@" in folded or "jsession" in folded or "cookie" in folded:
        return "omitido"
    compact = folded.replace(" ", "")
    return compact[:40]


def devtools_note(lines: list[OcrLine]) -> str:
    """O que a captura mostrou. Não inclui o texto longo nem cookie."""
    tokens = (
        "rede",
        "elemento",
        "console",
        "aplicativo",
        "seguranca",
        "mais filtro",
        "inverter",
    )
    found = [
        token.replace(" ", "_")
        for token in tokens
        if any(token in normalize_text(line.text) for line in lines)
    ]
    flags = " ".join(f"{token}=1" for token in found) or "nenhum"
    return f"localizado {flags}"


_CHIPS = ("tudo", "fetch", "xhr", "css", "js", "fonte", "img", "midia", "manifesto", "socket", "wasm")
_BANNERS = (
    ("localizacao", ("nao e possivel atualizar", "cant update your location")),
    ("restaurar", ("restaurar paginas", "restore pages")),
)


def network_panel_open(lines: list[OcrLine]) -> bool:
    """Controles e grade da Rede. A palavra Fonte, sozinha, é um tipo de recurso."""
    folded = [
        normalize_text(line.text)
        for line in lines
        if len(normalize_text(line.text)) <= 48
    ]
    hits = [
        token
        for token in _CHIPS
        if any(re.search(rf"\b{token}\b", text) for text in folded)
    ]
    grid = any(
        re.search(r"\bnome\b|\bstatus\b|mais filtro|\bjsf\b", text) for text in folded
    )
    return len(hits) >= 3 and grid


def should_press_f12(*, panel_open: bool, tab_found: bool) -> bool:
    """DevTools já aberto não recebe F12."""
    return not panel_open and not tab_found


def _close_mark(line: OcrLine) -> bool:
    text = normalize_text(line.text).replace(" ", "")
    return text in {"x", "xx", "xxx"} and (line.box_right - line.box_left) <= 48


def banner_targets(lines: list[OcrLine]) -> list[tuple[str, OcrLine, OcrLine | None]]:
    """Avisos visíveis e o X à direita. Não devolve o texto Restaurar."""
    found: list[tuple[str, OcrLine, OcrLine | None]] = []
    for kind, phrases in _BANNERS:
        warnings = [
            line
            for line in lines
            if any(phrase in normalize_text(line.text) for phrase in phrases)
        ]
        if not warnings:
            continue
        warning = min(warnings, key=lambda line: line.center_y)
        marks = [
            line
            for line in lines
            if _close_mark(line)
            and line.center_x > warning.box_right - 8
            and abs(line.center_y - warning.center_y) <= 28
        ]
        mark = max(marks, key=lambda line: line.center_x) if marks else None
        found.append((kind, warning, mark))
    found.sort(key=lambda item: item[1].center_y)
    return found


def compact_mark(gray) -> tuple[float, float] | None:
    """Centro de um X pequeno numa faixa. Uma barra escura inteira não serve."""
    import numpy as np

    dark = np.asarray(gray)
    if dark.ndim == 3:
        dark = dark.max(axis=2)
    if dark.dtype != bool:
        dark = dark < 90
    height, width = dark.shape[:2]
    if height < 8 or width < 12 or float(dark.mean()) > 0.45:
        return None
    best = None
    for y in range(0, height - 8, 4):
        for x in range(0, width - 8, 4):
            count = int(dark[y : y + 12, x : x + 12].sum())
            if 6 <= count <= 36 and (best is None or x > best[0]):
                best = (x, count, y)
    if best is None:
        return None
    return float(best[0] + 6), float(best[2] + 6)
