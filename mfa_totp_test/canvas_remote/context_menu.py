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


# "cepia" é a leitura do OCR (idioma eng) para "Cópia" observada em 14/11/2026.
# A tolerância vale só aqui, no localizador do menu de contexto da requisição, e
# só passa a valer como menu da requisição pelo conjunto de itens (identificar_menu).
_COPIA = re.compile(r"^(copia|cepia)\b")


def eh_rotulo_copia(text: str) -> bool:
    return _COPIA.search(text) is not None


def _is_copia_label(text: str) -> bool:
    return eh_rotulo_copia(text)


def _menu_line(line: OcrLine) -> bool:
    text = normalize_text(line.text)
    if text.startswith("copiar") or text.startswith("copia") or eh_rotulo_copia(text):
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
    if len(hits) > 1:
        return "ambigua", None
    return "abrir_copia", hits[0]


# Itens que só o menu de uma requisição tem. "Opções de cabeçalho" e "Classificar
# por" aparecem nos dois menus e por isso não identificam nenhum.
_ITENS_REQUISICAO = (
    "abrir no painel de fontes",
    "abrir em uma nova guia",
    "editar e responder",
    "limpar cache do navegador",
    "limpar cookies do navegador",
    "bloquear solicitac",
    "limitar solicitac",
    "reenviar",
    "editar e reenviar",
    "substituir cabecalhos",
)
# Colunas da lista da Rede: o menu do cabeçalho é uma lista delas.
_COLUNAS = frozenset({"nome", "status", "tipo", "iniciador", "tamanho", "hora", "cascata", "dominio", "metodo", "protocolo"})


def identificar_menu(lines: list[OcrLine], click: tuple[float, float]) -> str:
    """"requisicao", "cabecalho", "ambiguo" ou "insuficiente".

    Pelo conjunto de itens na coluna do menu e pela posição em relação ao clique
    que o abriu. "Classificar por" sozinho não conclui nada. Qualquer dúvida
    devolve "ambiguo" ou "insuficiente", e quem chama não clica.
    """
    cluster = cluster_menu(lines)
    if not cluster:
        return "insuficiente"
    esquerda, topo, direita, base = menu_rect(cluster)
    coluna = [
        line
        for line in lines
        if abs(line.box_left - esquerda) <= 36 and topo - 420 <= line.center_y <= base + 420
    ]
    textos = [normalize_text(line.text) for line in coluna]
    itens = {item for item in _ITENS_REQUISICAO if any(item in texto for texto in textos)}
    colunas = {texto for texto in textos if texto in _COLUNAS}
    tem_copia = any(eh_rotulo_copia(texto) for texto in textos)
    if len(itens) >= 3 and tem_copia and len(colunas) < 3:
        x, y = click
        # Retângulo de todos os itens do menu (os que só a requisição tem entram também;
        # o cluster só traz os itens que servem de âncora).
        membros = [
            line
            for line in coluna
            if any(item in normalize_text(line.text) for item in _ITENS_REQUISICAO)
            or eh_rotulo_copia(normalize_text(line.text))
        ]
        topo_menu = min(line.box_top for line in [*cluster, *membros])
        base_menu = max(line.box_bottom for line in [*cluster, *membros])
        perto = x - 10 <= esquerda <= x + 100 and topo_menu - 40 <= y <= base_menu + 40
        return "requisicao" if perto else "ambiguo"
    if len(colunas) >= 3 and len(itens) <= 1:
        return "cabecalho"
    if (len(itens) >= 3 and tem_copia) and len(colunas) >= 3:
        return "ambiguo"
    return "insuficiente"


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


# Leitura do elemento ativo, sem valores. O cliente web do AVD mantém ativo o campo que
# captura o teclado da sessão: `input_<sessao>_primary` (text, readonly), irmão do canvas
# `canvas_<sessao>_primary` (DOM lido em 14/11/2026). O par pelo mesmo identificador de
# sessão e o canvas grande é que ligam o campo à sessão remota.
JS_ELEMENTO_ATIVO = """() => {
  const e = document.activeElement;
  if (!e) return {tag: ''};
  const m = /^input_(.+)_primary$/.exec(e.id || '');
  const par = m ? document.getElementById('canvas_' + m[1] + '_primary') : null;
  return {
    tag: e.tagName || '',
    tipo: e.getAttribute('type') || '',
    campo_do_cliente: !!m,
    somente_leitura: e.hasAttribute('readonly'),
    canvas_da_sessao: !!(par && par.tagName === 'CANVAS' && par.width >= 400 && par.height >= 300),
  };
}"""


def foco_remoto(ativo, plataforma: str) -> bool:
    """O teclado chega à sessão remota com este elemento ativo.

    O canvas vale sempre (comportamento anterior). Fora do Windows vale também o campo de
    captura do próprio cliente AVD, e só ele: INPUT text, readonly, com o identificador do
    cliente e o canvas grande da mesma sessão. Qualquer outro campo de texto não vale.
    """
    if isinstance(ativo, str):
        ativo = {"tag": ativo}
    if not isinstance(ativo, dict):
        return False
    tag = str(ativo.get("tag") or "").upper()
    if tag == "CANVAS":
        return True
    return (
        plataforma != "win32"
        and tag == "INPUT"
        and str(ativo.get("tipo") or "").lower() == "text"
        and ativo.get("campo_do_cliente") is True
        and ativo.get("somente_leitura") is True
        and ativo.get("canvas_da_sessao") is True
    )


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
