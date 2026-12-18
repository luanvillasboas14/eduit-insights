"""Coleta Acadêmico e Financeiro no canvas, sem aluno e sem Consulta Financeira.

Ponto de partida: SIAA autenticado, aba Início, DevTools fechado.
Cada módulo: menu → DevTools/Rede → Buscar vazio → cURL (bash) → probe Edge 156.
"""

from __future__ import annotations

import argparse
import re
import sys
import time

import requests
from pathlib import Path

from canvas_remote.canvas_actions import (
    RunLog,
    ShotTarget,
    View,
    clear_clipboard,
    click_shot,
    click_target,
    connect_avd,
    ensure_deadline,
    matching,
    read_clipboard,
    read_ocr,
    bounded_seconds,
    read_region,
    read_words,
    refresh,
    validate_curl,
    wait_refresh,
)
from canvas_remote.context_menu import (
    arrow_point,
    cluster_menu,
    copia_line,
    copy_step,
    eh_rotulo_copia,
    identificar_menu,
    dismiss_outcome,
    JS_ELEMENTO_ATIVO,
    foco_remoto,
    plan_dismiss,
)
from canvas_remote.network_panel import (
    _column_words,
    banner_targets,
    compact_mark,
    devtools_note,
    filter_confirmed,
    filter_line_ok,
    filter_field_line,
    layout_of,
    list_target,
    network_panel_open,
    nome_column,
    request_word,
    sanitize_filter_text,
    selected_request,
    should_press_f12,
    url_ocr_note,
)
from canvas_remote.screen_nav import (
    ScreenFacts,
    recuo_do_no,
    form_module_from_lines,
    identified_from_tabs,
    choose_active_tab,
    confirmation_block,
    module_confirmed,
)
from canvas_remote import inscricoes_flow as _inscricoes
from canvas_remote import menu_arvore as _menu_arvore
from canvas_remote import recuperacao as _recuperacao
from canvas_remote.session_publish import (
    PublishConfig,
    candidatos_publicaveis,
    capture_publish_config,
    cookie_para_publicar,
    linha_publicacao,
    publish_validated,
)
from remoteapp_ocr import OcrLine, normalize_text, ocr_region_from_bgr_crop

_CONSULTAS = re.compile(r"\bconsultas\b")
_BUSCAR = re.compile(r"\bbuscar\b")
_LIMPAR = re.compile(r"\blimpar\b")
_REDE = re.compile(r"\brede\b")
_INICIO = re.compile(r"\binicio\b")
_EXPIRADA = re.compile(r"access_denied|sessao expir|my.policy|faca o login")
_DEVTOOLS_NEIGHBOR = ("elemento", "console", "fonte", "aplicativo", "seguranca")

_MODULES = (
    {
        "modulo": "academico",
        "menu": re.compile(r"\bacademico\b"),
        "child": re.compile(r"consulta acad"),
        "filtro": "consultaAcademico.jsf",
        "nome": re.compile(r"consultaacademico"),
        "needles": ("/siaa_academico/", "consultaacademico.jsf"),
        "url_parts": ("siaa_academico", "consultaacademico"),
    },
    {
        "modulo": "financeiro",
        "menu": re.compile(r"\bfinanceiro\b"),
        "child": re.compile(r"consulta alunos"),
        "filtro": "consultaTesouraria.jsf",
        "nome": re.compile(r"consultatesouraria"),
        "needles": ("/siaa_financeiro/", "consultatesouraria.jsf"),
        "url_parts": ("siaa_financeiro", "consultatesouraria"),
    },
    # Inscrições (renovação seletiva, só quando a API pede): GET de abertura, sem CPF.
    _inscricoes.SPEC,
)
# Sem ``modulos`` (prova manual, API antiga): os dois de sempre. Inscrições só entra pedida.
MODULOS_PADRAO = ("academico", "financeiro")


class SessionExpired(RuntimeError):
    pass


class FlowStopped(RuntimeError):
    """Menu ou prazo sem estado conhecido. O módulo seguinte não começa."""


def _blank(modulo: str, classe: str) -> dict[str, str]:
    return {
        "modulo": modulo,
        "cookie": "nao",
        "http": "-",
        "classe": classe,
        "autenticado": "nao",
    }


class ModuloIndisponivel(RuntimeError):
    """A página do módulo mostra "Funcionalidade indisponível no momento" (07/12/2026, rn-385482d9).

    Distinto de sessão expirada (login/access_denied na página) e de falha de leitura da Rede."""


# 07/12/2026 (rn-385482d9): depois do Buscar, a aba Consulta Acadêmica mostrou "Funcionalidade
# indisponível no momento. Ao persistir, realizar o logoff e logon no SIAA." O "i" pode vir lido
# como "l" ou "1".
_INDISPONIVEL = re.compile(r"funcionalidade indispon[il1]vel")
AVISO_SESSAO_EXPIRADA = "sessao_expirada"
AVISO_MODULO_INDISPONIVEL = "modulo_indisponivel"
AVISO_NENHUM = "sem_aviso"


def _texto_da_pagina(view: View) -> str:
    lines = read_region(view, (int(view.shot_w * 0.15), int(view.shot_h * 0.08), view.shot_w - 2, int(view.shot_h * 0.7)))
    return normalize_text(" ".join(line.text for line in lines))


def classificar_aviso(texto: str) -> str:
    """Função pura sobre o texto normalizado da página. Sessão expirada tem precedência: se as
    duas coisas aparecerem, a sessão caída é a explicação mais forte e já tem tratamento."""
    if _EXPIRADA.search(texto):
        return AVISO_SESSAO_EXPIRADA
    if _INDISPONIVEL.search(texto):
        return AVISO_MODULO_INDISPONIVEL
    return AVISO_NENHUM


def aviso_da_pagina(view: View) -> str:
    """Classe do aviso na página (uma leitura OCR da mesma região de ``_raise_if_expired``). Só a
    classe sai daqui: nenhum texto da tela é registrado."""
    return classificar_aviso(_texto_da_pagina(view))


def _raise_if_expired(view: View) -> None:
    if _EXPIRADA.search(_texto_da_pagina(view)):
        raise SessionExpired("sessao expirada")


def _rede_no_topo(view: View, lines) -> OcrLine | None:
    """Rótulo "Rede" único no topo da metade direita (aba do DevTools). Dois ou mais: nenhum."""
    candidatos = [
        line
        for line in matching(lines, _REDE)
        if len(normalize_text(line.text)) <= 18
        and line.center_y < view.shot_h * 0.30
        and line.center_x > view.shot_w * 0.40
    ]
    return candidatos[0] if len(candidatos) == 1 else None


def _rede(view: View):
    """Aba "Rede" do DevTools.

    15/11/2026 (prova p4): com a Rede do acadêmico aberta sobre a Consulta Alunos - Caf, o
    OCR deste recorte leu só "X +" no lugar da aba selecionada, e o recorte da tela inteira
    leu "Rede". Só quando os controles da Rede estão na tela, a tela inteira é relida com a
    mesma posição e um único rótulo.
    """
    achado = _rede_no_recorte(view)
    if achado is not None:
        return achado
    todas = read_region(view, _full_box(view), psm=11)
    if not network_panel_open(todas):
        return None
    no_topo = _rede_no_topo(view, todas)
    if no_topo is not None:
        return no_topo
    return _rede_na_barra(view, todas)


# Faixa da barra de abas do DevTools, logo acima da linha "Manter log": altura em px da captura e
# escalas da releitura ampliada. 10/12/2026 (rn-b9a8346a): o Financeiro parou em "lista ilegivel"
# porque nenhuma das duas leituras normais (escala 2) leu o rótulo "Rede" (a aba saiu "x +"); a
# mesma faixa ampliada 3x/4x leu "rede" (fixture rede_financeiro_aba_rede_nao_lida.png).
_BARRA_ABAS_ALTURA = 36
_BARRA_ABAS_ESCALAS = (3.0, 4.0)
_CONTROLES_REDE = re.compile(r"manter log|desabilitar cache")


def _rede_na_barra(view: View, todas) -> OcrLine | None:
    """Rótulo "Rede" relido na barra de abas, só com o painel da Rede já confirmado.

    Âncora: uma única linha de controles da Rede ("Manter log"/"Desabilitar cache") na metade
    direita. A faixa fica imediatamente acima dela; vale só a PALAVRA "rede" (caixa da própria
    palavra, coordenadas da captura inteira), uma única vez, na mesma escala. Nada disso muda a
    leitura da lista: as verificações da requisição continuam as mesmas.
    """
    controles = [
        line for line in todas
        if _CONTROLES_REDE.search(normalize_text(line.text)) and line.center_x > view.shot_w * 0.40
    ]
    if len(controles) != 1 or not controles[0].has_box():
        return None
    y1 = int(controles[0].box_top) - 2
    y0 = max(0, y1 - _BARRA_ABAS_ALTURA)
    if y1 <= y0 or y1 > view.shot_h * 0.30:
        return None
    x0, x1 = int(view.shot_w * 0.40), view.shot_w - 2
    for escala in _BARRA_ABAS_ESCALAS:
        chave = ((x0, y0, x1, y1), ("barra_abas", escala))
        lidas = view.ocr_cache.get(chave)
        nova = lidas is None
        if nova:
            lidas = ocr_region_from_bgr_crop(
                view.bgr, x0, y0, x1, y1, view.shot_w, view.shot_h, scale=escala, psm=11
            )
            view.ocr_cache[chave] = lidas
        _linhas, palavras = lidas
        redes = [w for w in palavras if normalize_text(w.text).strip(" .,:;|") == "rede"]
        if len(redes) == 1:
            if nova:  # uma linha por captura: registra que a releitura da barra foi exercitada
                print(f"rede rotulo releitura_barra captura={view.capture_id} escala={escala:g} "
                      f"y={redes[0].center_y:.0f}", flush=True)
            return redes[0]
        if len(redes) > 1:
            return None
    return None


def _rede_no_recorte(view: View):
    lines = read_region(view, (0, int(view.shot_h * 0.02), view.shot_w - 2, int(view.shot_h * 0.96)), psm=11)
    redes = [line for line in matching(lines, _REDE) if len(normalize_text(line.text)) <= 18]
    top = [
        line
        for line in redes
        if line.center_y < view.shot_h * 0.30 and line.center_x > view.shot_w * 0.40
    ]
    if top:
        top.sort(key=lambda line: (len(normalize_text(line.text)), line.center_y))
        return top[0]
    neighbors = [
        line
        for line in lines
        if len(normalize_text(line.text)) <= 22
        and any(token in normalize_text(line.text) for token in _DEVTOOLS_NEIGHBOR)
    ]
    if not neighbors:
        return None
    redes.sort(key=lambda line: min(abs(line.center_y - other.center_y) for other in neighbors))
    if redes and min(abs(redes[0].center_y - other.center_y) for other in neighbors) < 36:
        return redes[0]
    return None


def _focus(view: View) -> None:
    click_shot(view, view.shot_w * 0.42, view.shot_h * 0.55)


def _menu_box(view: View):
    return (0, int(view.shot_h * 0.20), int(view.shot_w * 0.22), int(view.shot_h * 0.92))


def rotulos_selecionados(bgr, box, shot_w: int, shot_h: int) -> list[OcrLine]:
    """Item selecionado do menu: texto claro numa faixa azul, lido invertido dentro da faixa.

    No canvas Linux de 14/11/2026 o psm 6 não leu "Financeiro" depois do clique que o
    expandiu e selecionou. A linha devolvida tem as coordenadas do texto lido; o recuo do
    item é medido depois, como o de qualquer outra linha (recuo_do_no).
    """
    import cv2
    import numpy as np
    from remoteapp_ocr import ocr_lines_from_bgr_crop

    x0, y0, x1, y1 = box
    recorte = bgr[y0:y1, x0:x1].astype(int)
    if not recorte.size:
        return []
    azul = ((recorte[:, :, 0] - recorte[:, :, 2]) > 50) & (recorte[:, :, 0] > 120)
    _total, _rotulos, estatisticas, _centros = cv2.connectedComponentsWithStats(azul.astype(np.uint8))
    achados: list[OcrLine] = []
    for x, y, w, h, area in estatisticas[1:]:
        x, y, w, h = int(x), int(y), int(w), int(h)
        if not (30 <= w <= 320 and 10 <= h <= 28 and area / (w * h) > 0.45):
            continue
        esquerda, topo = x0 + x, y0 + y
        invertida = cv2.bitwise_not(bgr)
        # 1ª leitura: a de sempre (faixa exata, 4x). "Vestibular" selecionado (prova de
        # 29/11/2026) sai como "|" ou vazio nela; com 2 px de margem ou em escala menor sai o
        # rótulo. As alternativas só entram quando a anterior não devolve um rótulo com letras.
        for margem, escala in ((0, 4.0), (2, 4.0), (0, 3.0), (0, 2.0)):
            lidas = [
                linha
                for linha in ocr_lines_from_bgr_crop(
                    invertida, max(0, esquerda - margem), max(0, topo - margem),
                    min(shot_w, esquerda + w + margem), min(shot_h, topo + h + margem),
                    shot_w, shot_h, scale=escala, psm=7,
                )
                if normalize_text(linha.text) and linha.has_box()
            ]
            if len(lidas) == 1 and _rotulo_com_letras(lidas[0].text):
                achados.append(lidas[0])
                break
    return achados


def _rotulo_com_letras(texto: str) -> bool:
    """Leitura que serve como rótulo: pelo menos três letras (``|`` ou ``)`` não servem)."""
    return sum(ch.isalpha() for ch in normalize_text(texto)) >= 3


def _coluna_da_arvore(view: View, box) -> tuple[int, int]:
    """Faixa horizontal em que ficam seta e ícone dos itens (até cinco níveis)."""
    return box[0] + 10, box[0] + int(view.shot_w * 0.07)


def _mesma_faixa(line: OcrLine, extra: OcrLine) -> bool:
    """Linha do psm 6 sobre o rótulo lido invertido: centro dentro da altura do rótulo e
    sobreposição horizontal. Itens vizinhos (outra linha da árvore, ~17 px acima ou abaixo)
    têm o centro fora dessa altura e não entram."""
    return (
        line.has_box()
        and extra.has_box()
        and extra.box_top <= line.center_y <= extra.box_bottom
        and line.box_top <= extra.center_y <= line.box_bottom
        and line.box_left < extra.box_right
        and extra.box_left < line.box_right
    )


def _menu(view: View):
    """Linhas do menu que são itens da árvore, com `box_left` = início do nó nos pixels.

    Texto, centro e as demais bordas continuam os do OCR (o clique usa as palavras do
    rótulo). Linha cujo nó não é encontrado não entra: sem hierarquia não há clique.
    """
    box = _menu_box(view)
    lidas = [
        line
        for line in read_region(view, box, psm=6)
        if line.box_left < view.shot_w * 0.20 and len(normalize_text(line.text)) <= 42
    ]
    for extra in rotulos_selecionados(view.bgr, box, view.shot_w, view.shot_h):
        if extra.box_left >= view.shot_w * 0.20 or len(normalize_text(extra.text)) > 42:
            continue
        rotulo = normalize_text(extra.text)
        if any(
            line.has_box()
            and line.box_top - 2 <= extra.center_y <= line.box_bottom + 2
            and line.box_left < extra.box_right
            and extra.box_left < line.box_right
            and rotulo in normalize_text(line.text)
            for line in lidas
        ):
            continue  # o psm 6 já leu o mesmo rótulo nessa linha
        mesma_faixa = [line for line in lidas if _mesma_faixa(line, extra)]
        # O psm 6 leu outra coisa sobre a faixa azul (26/11/2026: "OGD" no lugar de
        # "Financeiro"). Essa leitura é o mesmo rótulo, não um item: fica só a invertida.
        # Sem isso a linha falsa, 1 px abaixo e com o mesmo recuo, fecha o grupo do módulo.
        lidas = [line for line in lidas if not any(line is outra for outra in mesma_faixa)]
        lidas.append(extra)
    x_inicio, x_fim = _coluna_da_arvore(view, box)
    lines: list[OcrLine] = []
    for line in lidas:
        recuo = recuo_do_no(view.bgr, line, x_inicio, x_fim)
        if recuo is None:
            continue
        lines.append(
            OcrLine(
                line.text,
                line.center_x,
                line.center_y,
                line.width,
                line.height,
                recuo,
                line.box_top,
                max(line.box_right, recuo + 1),
                line.box_bottom,
            )
        )
    return box, lines


def _closest(lines, pattern: re.Pattern[str], y0: float, y1: float):
    hits = [line for line in matching(lines, pattern) if y0 <= line.center_y <= y1]
    if not hits:
        return None
    hits.sort(key=lambda line: (len(normalize_text(line.text)), line.center_y))
    return hits[0]


def _content_box(view: View):
    rede = _rede(view)
    right = view.shot_w - 2
    if rede and rede.center_x > view.shot_w * 0.55:
        right = max(int(view.shot_w * 0.42), int(rede.box_left) - 24)
    return (int(view.shot_w * 0.16), int(view.shot_h * 0.16), right, int(view.shot_h * 0.78))


def _button(view: View, pattern: re.Pattern[str]):
    box = _content_box(view)
    hits = [
        line
        for line in matching(read_region(view, box, psm=11), pattern)
        if len(normalize_text(line.text)) <= 36
    ]
    if not hits:
        return None
    hits.sort(key=lambda line: (len(normalize_text(line.text)), line.center_y))
    return hits[0]


def _form_ready(view: View) -> bool:
    return _button(view, _BUSCAR) is not None or _button(view, _LIMPAR) is not None


def _row_selected(view: View, line) -> bool:
    y = int(line.center_y)
    samples = (
        int(line.box_left + 10),
        int((line.box_left + line.box_right) / 2),
        int(line.box_right - 10),
    )
    hits = 0
    for x in samples:
        if not (0 <= x < view.shot_w and 0 <= y < view.shot_h):
            continue
        blue, _green, red = (int(channel) for channel in view.bgr[y, x])
        if blue > 230 and red < 215 and blue - red > 40:
            hits += 1
    return hits >= 1


def _form_body_box(view: View):
    x0, _y0, x1, y1 = _content_box(view)
    y0 = int(view.shot_h * 0.40)
    if y0 >= y1 - 8:
        y0 = _y0
    return x0, y0, x1, y1


def _tab_fill(view: View, line) -> float | None:
    """Clareza do miolo da aba, acima do texto. Não usa o destaque azul do menu."""
    samples: list[float] = []
    width = line.box_right - line.box_left
    for dy in (2, 4, 6):
        y = int(line.box_top) - dy
        if y < 0 or y >= view.shot_h:
            continue
        for fraction in (0.35, 0.5, 0.65):
            x = int(line.box_left + width * fraction)
            if not (0 <= x < view.shot_w):
                continue
            blue, green, red = (int(channel) for channel in view.bgr[y, x])
            if max(blue, green, red) - min(blue, green, red) > 12:
                continue
            if min(blue, green, red) < 220:
                continue
            samples.append((blue + green + red) / 3)
    if len(samples) < 3:
        return None
    samples.sort()
    return samples[len(samples) // 2]


def _title_lines(tabs, patterns: dict[str, re.Pattern[str]]):
    found = []
    for name, pattern in patterns.items():
        hits = [
            line
            for line in tabs
            if pattern.search(normalize_text(line.text)) and len(normalize_text(line.text)) <= 40
        ]
        if not hits:
            continue
        hits.sort(key=lambda line: (len(normalize_text(line.text)), line.center_y))
        found.append((name, hits[0]))
    return found


def _facts(view: View) -> ScreenFacts:
    tab_box = (
        int(view.shot_w * 0.14),
        int(view.shot_h * 0.16),
        int(view.shot_w * 0.78),
        int(view.shot_h * 0.36),
    )
    patterns = {item["modulo"]: item["child"] for item in _MODULES}
    tabs = read_region(view, tab_box, psm=11)
    titles = _title_lines(tabs, patterns)
    active = [line for line in tabs if _row_selected(view, line)]
    if len(titles) >= 2:
        scores = []
        for name, line in titles:
            fill = _tab_fill(view, line)
            if fill is not None:
                scores.append((name, fill, line))
        chosen = choose_active_tab([(name, fill) for name, fill, _line in scores])
        if chosen is not None:
            active = [line for name, _fill, line in scores if name == chosen]
    identified = identified_from_tabs(tabs, patterns, active)
    form_module = form_module_from_lines(read_region(view, _form_body_box(view), psm=6), patterns)
    return ScreenFacts(_form_ready(view), identified, _screen_module(view), form_module)


def _form_matches(view: View, modulo: str) -> bool:
    return module_confirmed(_facts(view), modulo)


def _pause(seconds: float, deadline: float | None) -> None:
    ensure_deadline(deadline)
    if deadline is not None:
        seconds = min(seconds, max(0.0, deadline - time.perf_counter()))
    if seconds > 0:
        time.sleep(seconds)
    ensure_deadline(deadline)


def _module_tabs(view: View, spec: dict) -> list:
    box = (
        int(view.shot_w * 0.14),
        int(view.shot_h * 0.16),
        int(view.shot_w * 0.78),
        int(view.shot_h * 0.36),
    )
    hits = [
        line
        for line in matching(read_region(view, box, psm=11), spec["child"])
        if len(normalize_text(line.text)) <= 34
    ]
    hits.sort(key=lambda line: (len(normalize_text(line.text)), line.center_y))
    return hits


def _module_tab(view: View, spec: dict):
    hits = _module_tabs(view, spec)
    return hits[0] if hits else None


def _click_button(view: View, line) -> None:
    text = normalize_text(line.text)
    if "rgm" in text or "cpf" in text or "aluno" in text:
        click_shot(view, line.box_right - 14, line.center_y)
    else:
        click_shot(view, line.center_x, line.center_y)


def _notice_lines(view: View):
    return read_region(
        view,
        (int(view.shot_w * 0.40), 0, view.shot_w - 2, int(view.shot_h * 0.46)),
        psm=11,
    )


def _hits_banner_text(lines, x: float, y: float) -> bool:
    for line in lines:
        if line.box_right <= line.box_left:
            continue
        if not (
            line.box_left - 4 <= x <= line.box_right + 4
            and line.box_top - 4 <= y <= line.box_bottom + 4
        ):
            continue
        text = normalize_text(line.text)
        if any(token in text for token in ("restaurar", "permiss", "atualizar", "localizacao", "restore")):
            return True
    return False


def _mark_beside(view: View, warning) -> tuple[float, float] | None:
    y0 = max(0, int(warning.box_top) - 10)
    y1 = min(view.shot_h, int(max(warning.box_bottom, warning.center_y + 8)) + 14)
    x0 = min(view.shot_w - 2, int(max(warning.box_right, warning.center_x + 8)) + 6)
    x1 = view.shot_w - 2
    if x1 - x0 < 12 or y1 - y0 < 8:
        return None
    local = compact_mark(view.bgr[y0:y1, x0:x1])
    if local is None:
        return None
    return x0 + local[0], y0 + local[1]


def dismiss_edge_banners(page, log: RunLog, deadline: float | None = None):
    """Fecha os avisos do Edge pelo X. Não clica em Restaurar nem em permissões."""
    view = refresh(page)
    for _ in range(2):
        ensure_deadline(deadline)
        lines = _notice_lines(view)
        found = banner_targets(lines)
        if not found:
            return view
        kind, warning, mark = found[0]
        point = (mark.center_x, mark.center_y) if mark is not None else _mark_beside(view, warning)
        if point is None or _hits_banner_text(lines, point[0], point[1]):
            log.diagnostics.append(f"aviso {kind} sem alvo")
            print(f"aviso {kind} sem alvo", flush=True)
            raise RuntimeError(f"aviso sem alvo {kind}")
        click_shot(view, point[0], point[1])
        _pause(0.45, deadline)
        view = refresh(page)
        if any(item[0] == kind for item in banner_targets(_notice_lines(view))):
            log.diagnostics.append(f"aviso {kind} permaneceu")
            print(f"aviso {kind} permaneceu", flush=True)
            raise RuntimeError(f"aviso permaneceu {kind}")
        log.recoveries.append(f"aviso fechado {kind}")
        print(f"aviso fechado {kind} clique=({point[0]:.0f},{point[1]:.0f})", flush=True)
    return view


def _control_anchor(lines) -> OcrLine | None:
    picked = [
        line
        for line in lines
        if any(token in normalize_text(line.text) for token in ("jsf", "mais filtro", "tudo", "fetch"))
    ]
    if not picked:
        return None
    top = min(picked, key=lambda line: line.box_top or line.center_y)
    bottom = (top.box_top or top.center_y) - 2
    return OcrLine(
        "rede",
        top.center_x,
        bottom - 8,
        40,
        16,
        top.center_x - 30,
        bottom - 16,
        top.center_x + 30,
        bottom,
    )


def prepare_start(page, log: RunLog, deadline: float | None = None) -> None:
    ensure_deadline(deadline)
    view = refresh(page)
    print(
        f"canvas shot={view.shot_w}x{view.shot_h} css={view.css_w:.0f}x{view.css_h:.0f}",
        flush=True,
    )
    _raise_if_expired(view)
    if _rede(view) is not None and cluster_menu(_menu_lines(view)) is not None:
        # Menu de contexto deixado aberto por uma parada anterior (visto em 14/11/2026).
        _dismiss_menu(page, deadline)
        log.recoveries.append("menu de contexto fechado no inicio")
    dismiss_edge_banners(page, log, deadline)
    view = refresh(page)
    box, _lines = _menu(view)
    inicio = _closest(read_region(view, (int(view.shot_w * 0.12), int(view.shot_h * 0.08), int(view.shot_w * 0.7), int(view.shot_h * 0.32)), psm=11), _INICIO, 0, view.shot_h)
    if inicio is not None and (box[0] <= inicio.center_x <= int(view.shot_w * 0.7)):
        click_shot(view, inicio.center_x, inicio.center_y)
        _pause(0.4, deadline)


# Espera pelo formulário depois do clique no item do menu: 20 s para todos os módulos. Lê a
# tela durante a espera, sai ao reconhecer e não clica de novo. Inscrições foi recusado com 8 s
# em 30/11/2026 (rn-b9190142) e passou a 20 s. Acadêmico foi recusado com 8 s em 02/12/2026
# (rn-643e1b9e) e a captura posterior mostrou a aba e o formulário abertos: o clique tinha
# funcionado, só demorou mais que a espera.
_ESPERA_FORMULARIO_S = 20.0


def _aguardar_formulario(page, modulo: str, deadline: float | None) -> View:
    """Releituras até o formulário do módulo ser reconhecido ou o tempo acabar. Não clica."""
    agora = time.perf_counter()
    limite = agora + bounded_seconds(_ESPERA_FORMULARIO_S, deadline, agora)
    view = refresh(page)
    while not _form_matches(view, modulo) and time.perf_counter() < limite:
        _pause(min(0.7, max(0.0, limite - time.perf_counter())), deadline)
        view = refresh(page)
    return view


# Barra do usuário do SIAA ("<login> (sair)") e números de documento/registro: cobertos na captura.
_SENSIVEL_TELA = re.compile(r"\(?\s*sair\s*\)?|\d{3}[.\s]?\d{3}[.\s]?\d{3}", re.IGNORECASE)


def _preservar_recusa(view: View, tab_box, texto: str, modulo: str) -> str | None:
    """Recorte da área das abas no instante da recusa, sanitizado, em <estado>/diagnostics/paradas.

    Cobre as linhas sensíveis lidas por OCR (DevTools, barra do usuário, números) e passa pela
    sanitização das paradas (`login_actions._ocultar_captura`). Sem sanitização garantida, só o texto
    é gravado. Falha de gravação não muda a recusa."""
    from canvas_remote import paradas

    png = None
    try:
        import cv2

        x0, y0, x1, y1 = tab_box
        recorte = view.bgr[y0:y1, x0:x1].copy()
        if recorte.size and int(recorte.max()) >= 8:
            for line in read_region(view, tab_box, psm=11):
                if line.has_box() and (_SENSIVEL_DEVTOOLS.search(line.text) or _SENSIVEL_TELA.search(line.text)):
                    cv2.rectangle(recorte, (int(line.box_left) - x0 - 3, int(line.box_top) - y0 - 3),
                                  (int(line.box_right) - x0 + 3, int(line.box_bottom) - y0 + 3), (0, 0, 0), -1)
            ok, codificada = cv2.imencode(".png", recorte)
            if ok:
                from canvas_remote.login_actions import _ocultar_captura

                png = _ocultar_captura(codificada.tobytes())
    except Exception:
        png = None  # sanitização não garantida: fica só o texto
    return paradas.preservar(png, texto, origem=f"recusa-{modulo}")


def _refuse_screen(view: View, facts: ScreenFacts, modulo: str) -> None:
    reason = confirmation_block(facts, modulo) or "modulo nao identificado"
    tab_box = (
        int(view.shot_w * 0.14),
        int(view.shot_h * 0.16),
        int(view.shot_w * 0.78),
        int(view.shot_h * 0.36),
    )
    linha = (
        f"fatos captura {view.capture_id} "
        f"formulario={'sim' if facts.form_present else 'nao'} "
        f"aba={facts.identified or 'ausente'} "
        f"destaque={facts.highlight or 'ausente'} "
        f"corpo={facts.form_module or 'ausente'} "
        f"motivo={reason.replace('_', ' ')}"
    )
    print(linha, flush=True)
    nome = _preservar_recusa(view, tab_box, linha, modulo)
    print(f"recusa preservada {nome}" if nome else "recusa nao preservada", flush=True)
    raise RuntimeError(reason.replace("_", " "))


def _gravar_diagnostico(log: RunLog, crop, nome: str) -> None:
    """Grava um recorte sanitizado em <estado>/diagnostics.

    Falha de escrita não muda o resultado do fluxo: vira nota no relatório.
    """
    from canvas_remote.trava_executor import diretorio_estado

    if crop is None or not crop.size:
        return
    try:
        import cv2

        pasta = diretorio_estado() / "diagnostics"
        pasta.mkdir(parents=True, exist_ok=True)
        if not cv2.imwrite(str(pasta / nome), crop):
            raise OSError("gravacao recusada")
        log.diagnostics.append(f"recorte gravado {nome}")
    except Exception as exc:
        log.diagnostics.append(f"recorte nao gravado {type(exc).__name__}")


def _salvar_menu(view: View, log: RunLog, motivo: str) -> None:
    """Recorte do menu (sem a barra do usuário) na parada do menu, com o painel central apagado."""
    x0, y0, x1, y1 = _menu_box(view)
    recorte = view.bgr[y0:y1, x0:x1].copy()
    recorte[:, max(0, _fim_da_arvore(view, (x0, y0, x1, y1)) - x0):] = 255
    nome = f"menu-captura-{view.capture_id}-{motivo.replace(' ', '-')}.png"
    _gravar_diagnostico(log, recorte, nome)


def _parar_menu(view: View, log: RunLog, spec: dict, motivo: str) -> None:
    _salvar_menu(view, log, motivo)
    log.no_effect.append(f"{motivo} {spec['modulo']}")
    raise RuntimeError(motivo)


def _clicar_alvo(view: View, alvo, box) -> None:
    ponto = alvo.ponto
    if ponto is None:
        raise RuntimeError("alvo de menu sem ponto")
    x0, y0, x1, y1 = box
    if not (x0 <= ponto[0] <= x1 and y0 <= ponto[1] <= y1):
        raise RuntimeError("alvo de OCR fora da regiao lida")
    click_shot(view, ponto[0], ponto[1])


def _FIM_DA_ARVORE_X(view: View) -> int:
    """Borda direita do painel do menu (o painel central começa logo depois, x ~330 em 1919)."""
    return int(view.shot_w * 0.168)


def _fim_da_arvore(view: View, box) -> int:
    """Coluna da borda vertical do painel do menu, medida na captura (24/24 capturas com painel:
    x 324 em 1919). Sem borda visível (recorte já sanitizado), a proporção de sempre."""
    x0, y0, x1, y1 = box
    inicio = x0 + int(view.shot_w * 0.12)
    regiao = view.bgr[y0:y1, inicio:x1]
    if regiao.size:
        cheias = ((regiao.min(axis=2) < 235).mean(axis=0) >= 0.8).nonzero()[0]
        if len(cheias):
            return inicio + int(cheias[0])
    return _FIM_DA_ARVORE_X(view)


def _regiao_da_arvore(view: View) -> tuple[int, int, int, int]:
    box = _menu_box(view)
    x_inicio, _x = _coluna_da_arvore(view, box)
    return x_inicio, box[1], _fim_da_arvore(view, box), box[3]


# Abertura do menu pela árvore estrutural (menu_arvore): uma ação por captura estável.
_MAX_CLIQUES_CABECALHO = 1
_MAX_CLIQUES_CONSULTAS = 2  # o 2º só com captura estável nova mostrando "Consultas" ainda recolhido
_MAX_ESPERAS_MENU = 3
_ESTABILIZACAO_LEITURAS = 5
_ESTABILIZACAO_INTERVALO_S = 0.35


def _menu_estavel(page, deadline: float | None) -> tuple[View, bool]:
    """Relê só até a árvore ficar igual em duas capturas seguidas (sem o painel central)."""
    view = refresh(page)
    anterior = _menu_arvore.assinatura(view.bgr, _regiao_da_arvore(view))
    for _ in range(_ESTABILIZACAO_LEITURAS - 1):
        _pause(_ESTABILIZACAO_INTERVALO_S, deadline)
        view = refresh(page)
        atual = _menu_arvore.assinatura(view.bgr, _regiao_da_arvore(view))
        if atual == anterior:
            return view, True
        anterior = atual
    return view, False


def _arvore_inalterada(page, view: View) -> bool:
    """Captura nova logo antes do clique: a árvore (só pixels, sem OCR) tem de ser a mesma da
    captura em que a decisão foi tomada. O OCR da árvore leva alguns segundos; nesse intervalo o
    menu pode ter terminado de abrir ou fechar, e o ponto decidido não vale mais."""
    atual = refresh(page)
    return _menu_arvore.assinatura(atual.bgr, _regiao_da_arvore(atual)) == _menu_arvore.assinatura(
        view.bgr, _regiao_da_arvore(view))


def _arvore_do_menu(view: View):
    return _menu_arvore.arvore(view.bgr, _regiao_da_arvore(view), shot_w=view.shot_w, shot_h=view.shot_h)


def _decisao_do_menu(view: View, spec: dict):
    """(árvore, decisão) da captura: só a coluna da árvore, rótulo por linha."""
    arv = _arvore_do_menu(view)
    patterns = {item["modulo"]: item["menu"] for item in _MODULES}
    return arv, _menu_arvore.decidir(arv, spec["modulo"], patterns, spec["child"], _CONSULTAS)


def _observar_menu(view: View, log: RunLog, spec: dict, arv, decisao) -> None:
    """Observação inicial do menu: estado estrutural (sem texto de tela além dos rótulos do menu)
    e recorte sanitizado da árvore."""
    r = decisao.resumo
    log.diagnostics.append(
        f"menu inicial modulo={spec['modulo']} cabecalho={r.get('cabecalho', 'ausente')} "
        f"consultas={r.get('consultas', 'ausente')} consultas_no_grupo={r.get('consultas_no_grupo', 0)} "
        f"decisao={decisao.acao}:{decisao.motivo.replace(' ', '_')} itens={r.get('itens', 0)}"
    )
    log.diagnostics.append(f"menu arvore {_menu_arvore.descrever(arv)}")
    # Nome fixo por módulo: a última observação sobrescreve a anterior (sem acumular arquivos).
    x0, y0, x1, y1 = _menu_box(view)
    recorte = view.bgr[y0:y1, x0:x1].copy()
    recorte[:, max(0, _fim_da_arvore(view, (x0, y0, x1, y1)) - x0):] = 255
    _gravar_diagnostico(log, recorte, f"menu-observacao-inicial-{spec['modulo']}.png")


def open_consulta(page, spec: dict, log: RunLog, deadline: float | None = None) -> None:
    """Abre a consulta do módulo pelo menu, pela árvore estrutural (menu_arvore).

    Cada passo: captura estável da árvore → decisão única → limite de cliques → captura nova
    com a árvore igual → no máximo um clique. Cabeçalho até 1 clique, "Consultas" até 2 (cada
    um decidido sobre captura estável nova), filho 1. Árvore incerta, em transição, com rótulo
    ilegível ou que mudou antes do clique espera e relê (até _MAX_ESPERAS_MENU, somadas)."""
    cliques = {"abrir_cabecalho": 0, "abrir_consultas": 0}
    limites = {"abrir_cabecalho": _MAX_CLIQUES_CABECALHO, "abrir_consultas": _MAX_CLIQUES_CONSULTAS}
    esperas = 0
    observou = False
    for _ in range(_MAX_CLIQUES_CABECALHO + _MAX_CLIQUES_CONSULTAS + _MAX_ESPERAS_MENU + 2):
        ensure_deadline(deadline)
        view, estavel = _menu_estavel(page, deadline)
        _raise_if_expired(view)
        if _form_matches(view, spec["modulo"]):
            return
        arv, decisao = _decisao_do_menu(view, spec)
        if not estavel and decisao.acao != "parar":
            decisao = _menu_arvore.Decisao("aguardar", "menu em movimento", resumo=decisao.resumo)
        if not observou:
            observou = True
            _observar_menu(view, log, spec, arv, decisao)
        if decisao.acao == "parar":
            _parar_menu(view, log, spec, decisao.motivo)
        if decisao.acao in cliques and cliques[decisao.acao] >= limites[decisao.acao]:
            motivo = "cabecalho do modulo nao abriu" if decisao.acao == "abrir_cabecalho" else "consultas nao abriu"
            _parar_menu(view, log, spec, motivo)
        if decisao.acao != "aguardar" and not _arvore_inalterada(page, view):
            decisao = _menu_arvore.Decisao("aguardar", "menu mudou antes do clique", resumo=decisao.resumo)
        if decisao.acao == "aguardar":
            esperas += 1
            if esperas > _MAX_ESPERAS_MENU:
                _parar_menu(view, log, spec, decisao.motivo)
            log.recoveries.append(f"menu releitura {spec['modulo']} {decisao.motivo}")
            continue
        ensure_deadline(deadline)
        regiao = _regiao_da_arvore(view)
        if decisao.acao in cliques:
            _clicar_alvo(view, decisao, regiao)
            cliques[decisao.acao] += 1
            if decisao.acao == "abrir_consultas" and cliques[decisao.acao] == 2:
                log.recoveries.append(f"consultas reaberto {spec['modulo']}")
            continue
        # clicar_filho
        _clicar_alvo(view, decisao, regiao)
        view = _aguardar_formulario(page, spec["modulo"], deadline)
        if _form_matches(view, spec["modulo"]):
            return
        for _tab_try in range(2):
            ensure_deadline(deadline)
            _raise_if_expired(view)
            if _form_matches(view, spec["modulo"]):
                return
            tab = _module_tab(view, spec)
            if tab is None:
                break
            click_shot(view, tab.box_left + 28, tab.center_y)
            _pause(0.9, deadline)
            view = refresh(page)
        if _form_matches(view, spec["modulo"]):
            log.recoveries.append(f"aba do modulo selecionada {spec['modulo']}")
            return
        _aviso_depois_do_menu(view, spec["modulo"])
        _refuse_screen(view, _facts(view), spec["modulo"])
    _parar_menu(view, log, spec, "abertura do menu sem conclusao")


def _aviso_depois_do_menu(view: View, modulo: str) -> None:
    """Formulário ausente depois do clique no item: a página pode mostrar o aviso do SIAA
    "Funcionalidade indisponível no momento" (rn-58fdeaab 14/12, rn-9beb54ba 15/12; recortes em
    fixtures/paradas_linux). Até aqui isso virava "formulario ausente", sem a reabertura única que o
    mesmo aviso já recebe no Buscar (``_reabrir_uma_vez``). Leitura que falha não muda a recusa."""
    try:
        aviso = aviso_da_pagina(view)
    except Exception:  # noqa: BLE001 - OCR indisponível: segue a recusa de sempre
        return
    if aviso == AVISO_MODULO_INDISPONIVEL:
        print(f"menu aviso modulo_indisponivel modulo={modulo}", flush=True)
        raise ModuloIndisponivel("modulo indisponivel")


def _toolbar_box(view: View, rede, height: int):
    y0 = int(rede.box_bottom) + 2
    y1 = min(view.shot_h - 2, y0 + height)
    if rede.center_x > view.shot_w * 0.45:
        x0 = int(view.shot_w * 0.38)
        x1 = view.shot_w - 2
    else:
        x0 = 0
        x1 = int(view.shot_w * 0.55)
    return x0, y0, x1, y1


def _recording(view: View, rede) -> bool:
    x0, y0, x1, y1 = _toolbar_box(view, rede, 46)
    band = view.bgr[y0:y1, x0:x1]
    if band.size == 0:
        return False
    red = (band[:, :, 2] > 170) & (band[:, :, 1] < 100) & (band[:, :, 0] < 100)
    return int(red.sum()) > 18


def _ensure_recording(page, view: View, rede, log: RunLog, deadline: float | None = None) -> View:
    if _recording(view, rede):
        return view
    import cv2

    x0, y0, x1, y1 = _toolbar_box(view, rede, 46)
    gray = cv2.cvtColor(view.bgr[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY)
    circles = cv2.HoughCircles(
        gray, cv2.HOUGH_GRADIENT, 1, 18, param1=80, param2=16, minRadius=5, maxRadius=14
    )
    if circles is None:
        raise RuntimeError("rede sem gravacao")
    left = min(circles[0], key=lambda circle: circle[0])
    click_shot(view, x0 + float(left[0]), y0 + float(left[1]))
    _pause(0.3, deadline)
    view = refresh(page)
    rede = _rede(view)
    if rede is None or not _recording(view, rede):
        raise RuntimeError("rede sem gravacao")
    log.recoveries.append("gravacao da rede religada")
    return view


def _record_point(view: View, rede):
    import numpy as np

    x0, y0, x1, y1 = _toolbar_box(view, rede, 56)
    band = view.bgr[y0:y1, x0:x1]
    red = (band[:, :, 2] > 150) & (band[:, :, 1] < 120) & (band[:, :, 0] < 120)
    ys, xs = np.where(red)
    if len(xs) < 18:
        return None
    return float(x0 + xs.mean()), float(y0 + ys.mean())


def _filter_line(view: View, rede):
    box = _toolbar_box(view, rede, 180)
    hits = []
    for line in read_region(view, box, psm=11):
        text = normalize_text(line.text)
        if len(text) > 36:
            continue
        if (
            text == "filtro"
            or text.startswith("filtro")
            or "consultaacademico" in text.replace(" ", "")
            or "consultatesouraria" in text.replace(" ", "")
            or "wsvcon01" in text.replace(" ", "")
        ):
            hits.append(line)
    if not hits:
        return None
    hits.sort(key=lambda line: (len(normalize_text(line.text)), line.center_y))
    return hits[0]


def _screen_module(view: View) -> str | None:
    _box, lines = _menu(view)
    selected = [
        spec["modulo"]
        for spec in _MODULES
        if (line := _closest(lines, spec["child"], 0, view.shot_h)) is not None
        and _row_selected(view, line)
    ]
    if len(selected) == 1:
        return selected[0]
    return None


def _filter_stem(filtro: str) -> str:
    """Texto esperado na caixa de filtro: o nome da página, sem ``.jsf`` e em minúsculas."""
    return re.sub(r"\.jsf$", "", filtro.strip().lower())


def _read_filter(view: View, rede):
    panel = _panel_box(view, rede)
    lines = read_region(view, panel, psm=11)
    layout = layout_of(panel, lines)
    list_top = None if layout is None else layout.header_top
    campo = _campo_por_estrutura(view, lines)
    if campo is None:
        field = filter_field_line(lines, list_top=list_top)
        if field is not None:
            _exigir_dentro_do_devtools(view, lines, field)
        return panel, lines, list_top, field
    # Na fileira do campo, só vale o que está dentro da caixa estrutural: um glifo à esquerda (a seta
    # da barra de rolagem da página, fora do DevTools) nunca é o campo.
    x0, y0, x1, y1 = campo
    meio = (y0 + y1) / 2
    candidatas = [l for l in lines if abs(l.center_y - meio) > 18 or x0 <= l.center_x <= x1
                  or _mais_filtros(l) or _inverter(l)]
    field = filter_field_line(candidatas, list_top=list_top)
    if field is None or not (x0 <= field.center_x <= x1):
        # Nenhuma leitura dentro do campo: a caixa estrutural é o campo (texto vazio; a confirmação
        # sai só da releitura exata da caixa inteira).
        field = OcrLine("", (x0 + x1) / 2, (y0 + y1) / 2, view.shot_w, view.shot_h, x0, y0, x1, y1)
        origem = "estrutural"
    else:
        origem = "lida"
    # Só caixas (nunca o texto lido): registra que o localizador estrutural foi exercitado.
    print(f"filtro estrutura captura={view.capture_id} caixa=({x0},{y0})-({x1},{y1}) campo={origem} "
          f"({field.box_left:.0f},{field.box_top:.0f})-({field.box_right:.0f},{field.box_bottom:.0f})", flush=True)
    return panel, lines, list_top, field


# Campo do filtro pela estrutura da barra da Rede (10/12/2026, rn-85f99088, Financeiro). O painel
# lido começa em 36% da tela (dentro da página do SIAA); na fileira de "Mais filtros", o OCR juntou a
# seta da barra de rolagem da página (x 1436–1444, fora do DevTools) ao começo do campo e leu "acc"
# (caixa 1436–1490). Essa linha virou o "campo", embora o campo tivesse "consultaTesouraria.jsf"
# (recorte da falha e captura 36 s depois). Geometria, medida nessa captura (1919x838):
# - esquerda: borda esquerda da fileira de tipos (Tudo, Fetch/XHR, ...; x 1459), que é a borda
#   interna do DevTools; o contorno do campo começa em ~1455, por isso 4 px antes;
# - direita: 2 px antes da linha de "Inverter": ela começa na caixinha do Inverter (x 1739) ou,
#   quando o OCR junta os dois, no botão de limpar do campo (x 1702); nos dois casos o texto do
#   campo (até x 1595) fica dentro e "Mais filtros" fica fora;
# - altura: a linha de "Mais filtros" (y 174–183) ± 8 px cobre o contorno do campo (y 168–190).
# A fileira de tipos precisa estar logo abaixo (até 60 px) e haver um único "Mais filtros" e um único
# "Inverter" na fileira; senão nada muda.
_CAMPO_FOLGA_X = 4
_CAMPO_FOLGA_Y = 8
_CAMPO_TIPOS_ABAIXO = 60
# Sem a caixa estrutural, a linha escolhida pelo caminho antigo só vale com evidência independente de
# que está dentro do DevTools: a borda esquerda da fileira de tipos (x 1459 nas capturas Linux) ou,
# sem ela, a de "Nenhuma limitação" (x 1461). O contorno do campo começa ~4 px antes dessa borda e o
# ícone/texto depois dela; 8 px de tolerância aceitam o contorno e recusam a seta da página (x 1436).
_BORDA_TOLERANCIA = 8


class CampoForaDoDevtools(RuntimeError):
    """A linha tomada como campo do filtro não tem evidência de estar dentro do DevTools."""


def _borda_devtools(view: View, lines) -> tuple[float | None, str]:
    """Borda esquerda do DevTools por âncoras independentes do texto do campo."""
    from canvas_remote.rede_limpa import _fileira_de_tipos

    fileira = _fileira_de_tipos(view)
    if fileira is not None:
        return float(fileira[0]), "tipos"
    limitacao = [l for l in lines if "limita" in normalize_text(l.text) and l.has_box()]
    if len(limitacao) == 1:
        return float(limitacao[0].box_left), "limitacao"
    return None, "sem_evidencia"


def _exigir_dentro_do_devtools(view: View, lines, field) -> None:
    borda, fonte = _borda_devtools(view, lines)
    if borda is None or field.box_left < borda - _BORDA_TOLERANCIA:
        # Só caixas e a fonte da borda (nunca o texto lido): vai para o diagnóstico.
        raise CampoForaDoDevtools(
            f"captura={view.capture_id} campo=({field.box_left:.0f},{field.box_top:.0f})-({field.box_right:.0f},{field.box_bottom:.0f}) "
            f"borda={'-' if borda is None else f'{borda:.0f}'} fonte={fonte}"
        )


def _diagnostico_filtro_fora(view: View, log: RunLog, exc: CampoForaDoDevtools, *, preservar=None) -> None:
    """Parada sem tocar no campo: grava só dados técnicos (motivo, captura, tamanho e caixas)."""
    try:
        from canvas_remote import paradas

        texto = "\n".join([
            "motivo=filtro_campo_fora_do_devtools",
            f"tela={view.shot_w}x{view.shot_h}", str(exc),
        ])
        nome = (preservar or paradas.preservar)(None, texto, origem="filtro-fora-devtools")
        nota = f"diagnostico filtro_fora_do_devtools {str(exc)} " + (f"gravado {nome}" if nome else "nao gravado")
    except Exception as erro:
        nota = f"diagnostico filtro_fora_do_devtools nao gravado {type(erro).__name__}"
    log.diagnostics.append(nota)
    print(nota, flush=True)


def _mais_filtros(line) -> bool:
    texto = normalize_text(line.text)
    return "mais filtro" in texto or "more filter" in texto


def _inverter(line) -> bool:
    texto = normalize_text(line.text)
    return "inverter" in texto or texto == "invert"


def _campo_por_estrutura(view: View, lines):
    """Caixa (x0, y0, x1, y1) do campo de filtro pela estrutura do DevTools, sem usar o texto do campo."""
    from canvas_remote.rede_limpa import _fileira_de_tipos

    ancoras = [l for l in lines if _mais_filtros(l) and l.has_box()]
    if len(ancoras) != 1:
        return None
    a = ancoras[0]
    inverter = [l for l in lines if _inverter(l) and l.has_box() and abs(l.center_y - a.center_y) <= 18
                and l.box_right <= a.box_left]
    if len(inverter) != 1:
        return None
    fileira = _fileira_de_tipos(view)
    if fileira is None:
        return None
    fx0, fy0 = fileira[0], fileira[1]
    if not (a.box_bottom < fy0 <= a.box_bottom + _CAMPO_TIPOS_ABAIXO):
        return None
    x0, x1 = int(fx0) - _CAMPO_FOLGA_X, int(inverter[0].box_left) - 2
    y0, y1 = int(a.box_top) - _CAMPO_FOLGA_Y, int(a.box_bottom) + _CAMPO_FOLGA_Y
    if x1 - x0 < 80 or x0 < 0:
        return None
    return x0, y0, x1, y1


def _rede_ou_ancora(view: View, ancora):
    """Aba Rede desta captura ou, se o OCR não a achar, a âncora da captura do clique.

    19/11/2026 (rn-fb3935cc): logo depois da digitação no filtro o OCR perdeu o rótulo
    "Rede" com o painel visível, e a verificação parou sem ler o campo. A âncora só é
    reaproveitada com o mesmo tamanho de captura (mesma janela, mesma geometria); a
    confirmação do texto continua exigindo a linha do campo (``filter_confirmed``).
    """
    rede = _rede(view)
    if rede is not None or ancora is None:
        return rede, False
    anterior, tamanho = ancora
    if tamanho != (view.shot_w, view.shot_h):
        return None, False
    return anterior, True


def _filter_evidence(view: View, stem: str, ancora=None) -> tuple[bool, str]:
    rede, reaproveitada = _rede_ou_ancora(view, ancora)
    if rede is None:
        lines = read_region(view, _full_box(view), psm=11)
        return False, devtools_note(lines)
    try:
        panel, _lines, list_top, field = _read_filter(view, rede)
    except CampoForaDoDevtools as exc:
        return False, f"campo_fora_do_devtools {exc}"
    panel_text = f"painel=({panel[0]},{panel[1]})-({panel[2]},{panel[3]})"
    if field is None:
        return False, f"{panel_text} campo=ausente {devtools_note(_lines)}"
    text = sanitize_filter_text(field.text)
    evidence = (
        ("ancora=anterior " if reaproveitada else "")
        + f"{panel_text} "
        f"campo=({field.box_left:.0f},{field.box_top:.0f})-({field.box_right:.0f},{field.box_bottom:.0f}) "
        f"clique=({field.center_x:.0f},{field.center_y:.0f}) texto={text}"
    )
    ok = filter_confirmed(field, stem, list_top=list_top)
    if not ok and filter_line_ok(field, list_top=list_top):
        relido = _reler_campo(view, field, stem)
        if relido is not None:
            ok = True
            evidence += f" releitura={sanitize_filter_text(relido)}"
    if not ok:
        campo = _campo_por_estrutura(view, _lines)
        if campo is not None:
            evidence += " estrutura=({},{})-({},{})".format(*campo)
            relido = releitura_do_filtro(view.bgr, campo, view.shot_w, view.shot_h, stem)
            if relido is not None:
                ok = True
                evidence += f" releitura_estrutura={sanitize_filter_text(relido)}"
    return ok, evidence


# Releitura do próprio campo do filtro quando a leitura do painel não traz o nome exato.
# 30/11/2026 (prova do #54): o campo tinha "wsvcon01.jsf" (recorte conferido) e a leitura do
# painel deu "c_wsveon01jsf" duas vezes. No mesmo recorte, psm 7 sobre a caixa do campo, sem
# margem, leu "wsvcon01" em 4x e em 2x; 3x leu "wsveondl" e margens maiores perderam o texto.
# 10/12/2026 (rn-6969fd81, Financeiro; mesmo padrão de rn-2214d359 em 03/12): o campo tinha
# "consultaTesouraria.jsf" (recorte conferido), mas a caixa da linha do campo começava depois do "c"
# encostado no ícone, e o painel e a releitura sem margem leram "onsultatesouraria". No mesmo recorte,
# a caixa estendida 12 px só para a esquerda, em 2x, leu "consultatesouraria.jsf". A terceira variante
# estende só a borda esquerda; a comparação continua exata e a regra de ambiguidade vale para todas.
_RELEITURA_FILTRO = ((0, 4.0, 0), (0, 2.0, 0), (0, 2.0, 12))  # (margem, escala, extra à esquerda)


def _reler_campo(view: View, field, stem: str) -> str | None:
    caixa = (int(field.box_left), int(field.box_top), int(field.box_right), int(field.box_bottom))
    return releitura_do_filtro(view.bgr, caixa, view.shot_w, view.shot_h, stem)


def releitura_do_filtro(bgr, caixa, shot_w: int, shot_h: int, stem: str) -> str | None:
    """Texto do campo relido que confirma ``stem``, ou ``None``.

    Comparação exata (sem tolerância de letra). Todas as leituras são feitas: se alguma trouxer o
    nome de outro filtro conhecido (ou de outro módulo), o resultado é ambíguo e nada confirma."""
    from remoteapp_ocr import ocr_lines_from_bgr_crop

    x0, y0, x1, y1 = caixa
    outros = {_filter_stem(f) for f in _FILTRO_REDE.values()} - {stem}
    confirmou = None
    for margem, escala, esquerda in _RELEITURA_FILTRO:
        texto = "".join(
            normalize_text(linha.text).replace(" ", "")
            for linha in ocr_lines_from_bgr_crop(
                bgr, max(0, x0 - margem - esquerda), max(0, y0 - margem), min(shot_w, x1 + margem),
                min(shot_h, y1 + margem), shot_w, shot_h, scale=escala, psm=7,
            )
        )
        if any(outro in texto for outro in outros) or "maisfiltro" in texto or "morefilter" in texto:
            return None
        if stem and stem in texto and confirmou is None:
            confirmou = texto
    return confirmou


def _recorte_do_filtro(view: View, ancora, log: RunLog) -> None:
    """Recorte só da linha do campo de filtro da Rede, na recusa do filtro.

    03/12/2026 (rn-2214d359, Financeiro): o painel leu ``onsultatesourariajsf`` (sem o "c") duas vezes,
    com a caixa do campo começando 34 px à direita das leituras aceitas; sem imagem, não dá para
    separar perda de letra no OCR de perda na digitação. O recorte vai da borda esquerda do painel até
    20 px depois do campo e cobre só a altura do campo: ícone, o texto que a própria coleta digitou e
    os botões da barra, sem lista, cabeçalhos, cookie nem cURL."""
    try:
        rede, _reaproveitada = _rede_ou_ancora(view, ancora)
        if rede is None:
            return
        panel, _lines, _top, field = _read_filter(view, rede)
        if field is None:
            return
        # O painel lido pode começar dentro da página do SIAA (p60b: painel em x=690, DevTools em 1448):
        # o recorte começa 40 px antes do campo (ícone do filtro), nunca na borda do painel.
        x0 = max(0, int(panel[0]), int(field.box_left) - 40)
        x1 = min(view.shot_w, int(field.box_right) + 20)
        y0 = max(0, int(field.box_top) - 6)
        y1 = min(view.shot_h, int(field.box_bottom) + 6)
        _gravar_diagnostico(log, view.bgr[y0:y1, x0:x1], f"rede-captura-{view.capture_id}-filtro-recusado.png")
    except Exception as exc:
        log.diagnostics.append(f"recorte do filtro incompleto={type(exc).__name__}")


def _replace_filter_text(page, view: View, field, filtro: str, deadline: float | None) -> None:
    click_shot(view, field.center_x, field.center_y)
    _pause(0.15, deadline)
    page.keyboard.press("Control+A")
    page.keyboard.type(filtro, delay=20)


def _apply_network_filter(page, view: View, rede, filtro: str, log: RunLog, deadline: float | None) -> View:
    """Preenche o campo e só segue com o texto confirmado nessa linha.

    Um campo sem evidência de estar dentro do DevTools (``CampoForaDoDevtools``) para a etapa antes de
    qualquer clique ou digitação nele, com diagnóstico só de dados técnicos."""
    try:
        return _aplicar_filtro(page, view, rede, filtro, log, deadline)
    except CampoForaDoDevtools as exc:
        _diagnostico_filtro_fora(view, log, exc)
        raise RuntimeError("filtro da rede fora do devtools") from None


def _aplicar_filtro(page, view: View, rede, filtro: str, log: RunLog, deadline: float | None) -> View:
    stem = _filter_stem(filtro)
    panel, _lines, list_top, field = _read_filter(view, rede)
    if field is None:
        point = _record_point(view, rede)
        if point is None:
            note = f"painel=({panel[0]},{panel[1]})-({panel[2]},{panel[3]}) {devtools_note(_lines)}"
            log.diagnostics.append(note)
            print(f"filtro {note}", flush=True)
            raise RuntimeError("filtro da rede ausente")
        click_shot(view, point[0] + 76, point[1])
        _pause(0.4, deadline)
        view = refresh(page)
        rede = _rede(view)
        if rede is None:
            note = devtools_note(read_region(view, _full_box(view), psm=11))
            log.diagnostics.append(note)
            print(f"filtro {note}", flush=True)
            raise RuntimeError("rede ausente")
        _panel, _lines, list_top, field = _read_filter(view, rede)
        if field is None:
            note = f"campo=ausente {devtools_note(_lines)}"
            log.diagnostics.append(note)
            print(f"filtro {note}", flush=True)
            raise RuntimeError("filtro da rede ausente")
        log.recoveries.append("caixa de filtro aberta")
    ancora = (rede, (view.shot_w, view.shot_h))
    _replace_filter_text(page, view, field, filtro, deadline)
    _pause(0.4, deadline)
    view = refresh(page)
    ok, evidence = _filter_evidence(view, stem, ancora)
    ancorada = evidence.startswith("ancora=anterior")
    if not ok:
        rede, reaproveitada = _rede_ou_ancora(view, ancora)
        if reaproveitada and not network_panel_open(read_region(view, _full_box(view), psm=11)):
            # Reescrita guiada pela âncora só com os controles da Rede visíveis nesta captura:
            # sem eles (painel fechado ou outro painel no lugar), para sem clicar nem digitar.
            rede = None
            log.diagnostics.append("ancora sem controles da rede: sem reescrita")
        field = None if rede is None else _read_filter(view, rede)[3]
        if field is not None:
            _replace_filter_text(page, view, field, filtro, deadline)
            _pause(0.4, deadline)
            view = refresh(page)
            ok, evidence = _filter_evidence(view, stem, ancora)
            ancorada = ancorada or evidence.startswith("ancora=anterior")
            log.recoveries.append("filtro reescrito uma vez")
    if ancorada:
        log.recoveries.append("rede ancorada na captura do clique")
    print(f"filtro {evidence}", flush=True)
    log.diagnostics.append(evidence)
    if not ok:
        _recorte_do_filtro(view, ancora, log)
        raise RuntimeError("filtro da rede nao recebeu o texto")
    form = "".join(
        normalize_text(line.text).replace(" ", "")
        for line in read_region(
            view,
            (
                int(view.shot_w * 0.18),
                int(view.shot_h * 0.28),
                int(view.shot_w * 0.58),
                int(view.shot_h * 0.55),
            ),
            psm=11,
        )
    )
    if stem in form:
        raise RuntimeError("filtro foi parar no formulario")
    return view


def _aguardar_sinal(ler, *, agora=time.monotonic, dormir=time.sleep, prazo: float = 10.0):
    """Relê até o sinal ou o prazo. Não aperta tecla nenhuma."""
    inicio = agora()
    while True:
        sinal = ler()
        if sinal[0] or sinal[1] or agora() - inicio >= prazo:
            return sinal
        dormir(0.8)


def classificar_devtools(lines, *, aba: bool, painel: bool) -> str:
    """Fecha, outra ferramenta ou Rede já confirmada pelos controles de filtro."""
    if painel:
        return "rede_selecionada"
    texto = " ".join(normalize_text(line.text) for line in lines)
    if aba or any(
        token in texto
        for token in (
            "bem-vindo",
            "bem vindo",
            "welcome",
            "elemento",
            "console",
            "aplicativo",
            "seguranca",
            "mais ferramentas",
        )
    ):
        return "outra_ferramenta"
    return "fechado"


def _linha_exata(lines, palavra: str):
    hits = [line for line in lines if normalize_text(line.text).strip() == palavra]
    if len(hits) != 1:
        return None
    return hits[0]


def _linha_menu(lines):
    for line in lines:
        cru = line.text.strip()
        if cru in {">", ">>", "»", "..."} or cru.count(">") >= 2:
            return line
        texto = normalize_text(line.text).strip()
        if texto in {"mais ferramentas", "personalizar"}:
            return line
    return None


def plano_rede(lines, *, aba: bool, painel: bool) -> str:
    """Não escolhe coordenada. Só o nome do próximo controle identificado."""
    estado = classificar_devtools(lines, aba=aba, painel=painel)
    if estado == "rede_selecionada":
        return "ja_selecionada"
    if estado == "fechado":
        return "fechado"
    if _linha_exata(lines, "rede") is not None:
        return "clicar_rotulo"
    if _linha_menu(lines) is not None:
        return "abrir_menu"
    return "sem_menu"


def acionar_f12(*, painel_aberto: bool, aba: bool, press, aguardar) -> str:
    """Uma vez, só com o painel fechado. A releitura fica com quem aguarda."""
    if not should_press_f12(panel_open=painel_aberto, tab_found=aba):
        return "ja_aberto"
    press()
    achou_aba, achou_painel = aguardar()
    if not achou_aba and not achou_painel:
        raise RuntimeError("rede ausente")
    return "aberto"


# Espera por um plano acionável da Rede depois do F12 (ou com o DevTools já aberto).
# 08/12/2026 (rn-86c582e9): o F12 abriu o DevTools, a espera anterior saiu ao ver só a aba Rede e
# a única decisão seguinte foi ``sem_menu`` ("menu da rede ausente"); minutos depois o painel da
# Rede estava pronto. Nenhuma tecla durante a espera: um segundo F12 fecharia o painel.
ESPERA_PLANO_REDE_S = 12.0
_PLANOS_ACIONAVEIS = ("ja_selecionada", "clicar_rotulo", "abrir_menu")


def aguardar_plano_rede(ler, *, dormir, prazo: float, agora=time.perf_counter) -> tuple[str, int]:
    """Relê até um plano acionável ou o prazo. Devolve o último plano e o número de leituras."""
    inicio = agora()
    leituras = 0
    while True:
        plano = ler()
        leituras += 1
        if plano in _PLANOS_ACIONAVEIS or agora() - inicio >= prazo:
            return plano, leituras
        dormir(0.8)


_SENSIVEL_DEVTOOLS = re.compile(
    r"cookie|jsession|ts01|f5_|bigip|authoriz|bearer|curl|token|@|\d{4,}", re.IGNORECASE
)


_INICIO_DOS_TIPOS = ("tudo", "fetch")


def _recorte_devtools(view: View, lines):
    """Barra do DevTools (abas, filtro, tipos, linha do tempo), ou None.

    Só com a Rede confirmada pelos controles (`network_panel_open`). Começa no primeiro tipo
    ("Tudo"/"Fetch"), que fica na borda esquerda do DevTools, e nunca antes de 70 % da
    largura: a página do SIAA (usuário) fica fora. Termina antes do cabeçalho da lista: sem
    linhas de requisição e sem detalhes (cabeçalhos, cookies). Texto lido que pareça dado
    (dígitos, e-mail, cookie, token) é coberto.
    """
    import cv2

    if not network_panel_open(lines):
        return None
    tipos = [
        line
        for line in lines
        if line.has_box()
        and line.center_x > view.shot_w * 0.40
        and (normalize_text(line.text).split() or [""])[0].startswith(_INICIO_DOS_TIPOS)
    ]
    if not tipos:
        return None
    x0 = max(int(view.shot_w * 0.70), int(min(line.box_left for line in tipos)) - 12)
    y0 = int(view.shot_h * 0.10)
    x1, y1 = view.shot_w, int(view.shot_h * 0.35)
    recorte = view.bgr[y0:y1, x0:x1].copy()
    for line in lines:
        if not line.has_box() or not _SENSIVEL_DEVTOOLS.search(line.text):
            continue
        cv2.rectangle(
            recorte,
            (int(line.box_left) - x0 - 3, int(line.box_top) - y0 - 3),
            (int(line.box_right) - x0 + 3, int(line.box_bottom) - y0 + 3),
            (40, 40, 40),
            -1,
        )
    return recorte


def _parar_rede(view: View, log: RunLog, lines, motivo: str) -> None:
    """Parada de open_rede com nota e recorte sanitizado. Nenhum clique depois disso."""
    note = f"{motivo.replace(' ', '_')} {devtools_note(lines)}"
    log.diagnostics.append(note)
    print(f"filtro {note}", flush=True)
    _gravar_diagnostico(
        log,
        _recorte_devtools(view, lines),
        f"rede-captura-{view.capture_id}-{motivo.replace(' ', '-')}.png",
    )
    raise RuntimeError("rede ausente")


# Filtro da Rede de cada módulo e telas do SIAA (aba ativa / item destacado) aceitas antes de
# abrir a Rede. ``None`` (nenhum módulo identificado, ex.: só "Início") continua aceito como antes.
# Acadêmico e Financeiro exigem a própria tela (o filtro é aplicado sobre o formulário já aberto).
# Inscrições recarrega o portal e abre o item pelo menu depois da Rede, e a confirmação do módulo
# vem depois disso; então qualquer um dos três módulos reconhecidos serve de ponto de partida.
# 30/11/2026 (rn-133e0333): o módulo era deduzido do filtro, ``wsvcon01.jsf`` virava "financeiro"
# e a tela de Inscrições deixada pela execução anterior foi recusada como "tela academica".
_FILTRO_REDE = {
    "academico": "consultaAcademico.jsf",
    "financeiro": "consultaTesouraria.jsf",
    "inscricoes": _inscricoes.SPEC["filtro"],
}
_TELAS_ANTES_DA_REDE = {
    "academico": frozenset({"academico"}),
    "financeiro": frozenset({"financeiro"}),
    "inscricoes": frozenset({"academico", "financeiro", "inscricoes"}),
}
_RECUSA_TELA = {"academico": "tela caf", "financeiro": "tela academica", "inscricoes": "tela fora do siaa"}


def filtro_do_modulo(modulo: str, filtro: str) -> bool:
    esperado = _FILTRO_REDE.get(modulo)
    return esperado is not None and (filtro or "").strip().lower() == esperado.lower()


def tela_para_rede(facts: ScreenFacts, modulo: str, filtro: str) -> str | None:
    """Motivo da recusa antes de abrir a Rede, ou ``None`` se a tela serve. Módulo explícito:
    filtro que não é o do módulo é recusado sem olhar a tela."""
    if not filtro_do_modulo(modulo, filtro):
        return "filtro desconhecido"
    aceitas = _TELAS_ANTES_DA_REDE[modulo]
    for valor in (facts.identified, facts.highlight):
        if valor is not None and valor not in aceitas:
            return _RECUSA_TELA[modulo]
    return None


def open_rede(page, filtro: str, log: RunLog, deadline: float | None = None, *, modulo: str) -> View:
    ensure_deadline(deadline)
    if not filtro_do_modulo(modulo, filtro):
        raise RuntimeError("filtro desconhecido")
    dismiss_edge_banners(page, log, deadline)
    view = refresh(page)
    facts = _facts(view)
    recusa = tela_para_rede(facts, modulo, filtro)
    if recusa is not None:
        print(
            f"rede recusada modulo={modulo} aba={facts.identified or 'ausente'} "
            f"destaque={facts.highlight or 'ausente'} motivo={recusa}",
            flush=True,
        )
        raise RuntimeError(recusa)
    page_lines = read_region(view, _full_box(view), psm=11)
    rede = _rede(view)
    panel_open = network_panel_open(page_lines)
    plano = plano_rede(page_lines, aba=rede is not None, painel=panel_open)

    def _ler_devtools():
        nonlocal view, page_lines, rede, panel_open
        view = refresh(page)
        page_lines = read_region(view, _full_box(view), psm=11)
        rede = _rede(view)
        panel_open = network_panel_open(page_lines)
        return rede is not None, panel_open

    if plano == "fechado":
        note = devtools_note(page_lines)
        log.diagnostics.append(note)
        print(f"filtro {note}", flush=True)

        def _apertar():
            _focus(view)
            page.keyboard.press("F12")

        try:
            acionar_f12(
                painel_aberto=False,
                aba=False,
                press=_apertar,
                aguardar=lambda: _aguardar_sinal(
                    _ler_devtools,
                    dormir=lambda segundos: _pause(segundos, deadline),
                ),
            )
        except RuntimeError:
            note = devtools_note(page_lines)
            log.diagnostics.append(note)
            print(f"filtro {note}", flush=True)
            raise
        plano = plano_rede(page_lines, aba=rede is not None, painel=panel_open)
    if plano not in _PLANOS_ACIONAVEIS:
        # DevTools aberto (pelo F12 acima ou antes) sem controle da Rede ainda: relê, sem tecla.
        plano_inicial = plano
        comeco = time.perf_counter()

        def _ler_plano() -> str:
            _ler_devtools()
            return plano_rede(page_lines, aba=rede is not None, painel=panel_open)

        plano, leituras = aguardar_plano_rede(
            _ler_plano,
            dormir=lambda segundos: _pause(segundos, deadline),
            prazo=bounded_seconds(ESPERA_PLANO_REDE_S, deadline, comeco),
        )
        nota = (
            f"rede_espera modulo={modulo} inicial={plano_inicial} final={plano} "
            f"leituras={leituras} duracao={time.perf_counter() - comeco:.1f}s"
        )
        log.diagnostics.append(nota)
        print(f"filtro {nota}", flush=True)
    if plano not in _PLANOS_ACIONAVEIS:
        note = f"menu_da_rede_ausente {devtools_note(page_lines)}"
        log.diagnostics.append(note)
        print(f"filtro {note}", flush=True)
        _gravar_diagnostico(
            log,
            _recorte_devtools(view, page_lines),
            f"rede-captura-{view.capture_id}-menu-da-rede-ausente.png",
        )
        raise RuntimeError("menu da rede ausente")
    if plano == "clicar_rotulo":
        alvo = _linha_exata(page_lines, "rede")
        click_shot(view, alvo.center_x, alvo.center_y)
        _pause(0.4, deadline)
    elif plano == "abrir_menu":
        menu = _linha_menu(page_lines)
        click_shot(view, menu.center_x, menu.center_y)
        _pause(0.4, deadline)
        view = refresh(page)
        page_lines = read_region(view, _full_box(view), psm=11)
        alvo = _linha_exata(page_lines, "rede")
        if alvo is None:
            _parar_rede(view, log, page_lines, "menu sem rede")
        click_shot(view, alvo.center_x, alvo.center_y)
        _pause(0.4, deadline)
    if plano != "ja_selecionada":
        def _ler_painel():
            nonlocal view, page_lines, rede, panel_open
            view = refresh(page)
            page_lines = read_region(view, _full_box(view), psm=11)
            rede = _rede(view)
            panel_open = network_panel_open(page_lines)
            return rede is not None, panel_open

        _aguardar_sinal(_ler_painel, dormir=lambda segundos: _pause(segundos, deadline))
    if not panel_open:
        _parar_rede(view, log, page_lines, "painel ausente")
    if rede is None:
        rede = _rede(view)
    if rede is None:
        _parar_rede(view, log, page_lines, "rotulo ausente")
    view = _ensure_recording(page, view, rede, log, deadline)
    rede = _rede(view)
    if rede is None:
        note = devtools_note(read_region(view, _full_box(view), psm=11))
        log.diagnostics.append(note)
        print(f"filtro {note}", flush=True)
        raise RuntimeError("rede ausente")
    return _apply_network_filter(page, view, rede, filtro, log, deadline)


def _panel_box(view: View, rede):
    top = int(rede.box_bottom) + 4
    if rede.center_x > view.shot_w * 0.5:
        return (int(view.shot_w * 0.36), top, view.shot_w - 2, view.shot_h - 4)
    return (2, top, int(view.shot_w * 0.64), view.shot_h - 4)


def _full_box(view: View):
    return (0, 0, view.shot_w - 2, view.shot_h - 2)


def _locate_request(view: View, spec: dict) -> ShotTarget | None:
    rede = _rede(view)
    if rede is None:
        return None
    panel = _panel_box(view, rede)
    lines, words = read_ocr(view, panel, psm=6)
    layout = layout_of(panel, [*lines, *words])
    if layout is None:
        return None
    word = request_word(words, layout, spec["nome"])
    if word is None:
        return None
    return ShotTarget(view.capture_id, panel, word.center_x, word.center_y, word.text)


def _locate_selected(view: View, spec: dict, log: RunLog) -> ShotTarget:
    """Confirma, na captura atual, a linha já selecionada ou com detalhes abertos."""
    rede = _rede(view)
    if rede is None:
        raise RuntimeError("rede ausente")
    panel = _panel_box(view, rede)
    lines, words = read_ocr(view, panel, psm=6)
    items = [*lines, *words]
    layout = layout_of(panel, items)
    if layout is None:
        raise RuntimeError("lista sem coluna nome")
    found = selected_request(words, layout, spec["nome"], items)
    if found.word is None:
        _record_selection(view, layout, found, log)
        raise RuntimeError(found.reason.replace("_", " "))
    word = found.word
    return ShotTarget(view.capture_id, panel, word.center_x, word.center_y, word.text)


def _record_selection(view: View, layout, found, log: RunLog) -> None:
    """Números da mesma captura. O recorte fica só na coluna Nome."""
    boxes = " ".join(
        f"({box[0]:.0f},{box[1]:.0f})-({box[2]:.0f},{box[3]:.0f})" for box in found.candidate_boxes
    ) or "nenhum"
    table = tuple(round(value) for value in layout.data)
    details = None if found.details is None else tuple(round(value) for value in found.details)
    menu = None if found.menu is None else tuple(round(value) for value in found.menu)
    log.diagnostics.append(
        f"captura {view.capture_id} motivo {found.reason} tabela {table} "
        f"detalhes {details} menu {menu} candidatos {len(found.candidate_boxes)} {boxes} "
        f"own {found.own} outros {found.others}"
    )
    _save_selection_crop(view, layout, found)


def _save_selection_crop(view: View, layout, found) -> None:
    span = nome_column(layout.columns)
    if span is None or view.bgr.size == 0 or int(view.bgr.max()) < 8:
        return
    import cv2

    boxes = found.candidate_boxes or ((span[0], layout.header_top, span[1], layout.header_bottom),)
    x0 = max(0, int(span[0]) - 8)
    x1 = min(view.shot_w, int(span[1]) + 8)
    y0 = max(0, int(min(layout.header_top, *(box[1] for box in boxes))) - 8)
    y1 = min(view.shot_h, int(max(layout.header_bottom, *(box[3] for box in boxes))) + 12)
    if x1 <= x0 or y1 <= y0:
        return
    crop = view.bgr[y0:y1, x0:x1].copy()
    for index, box in enumerate(found.candidate_boxes, start=1):
        left = int(box[0] - x0)
        top = int(box[1] - y0)
        right = int(box[2] - x0)
        bottom = int(box[3] - y0)
        cv2.rectangle(crop, (left, top), (right, bottom), (0, 0, 255), 2)
        cv2.putText(
            crop,
            str(index),
            (left, max(12, top - 2)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.5,
            (0, 0, 255),
            1,
            cv2.LINE_AA,
        )
    folder = Path(__file__).resolve().parent / "diagnostics"
    folder.mkdir(exist_ok=True)
    cv2.imwrite(str(folder / f"captura-{view.capture_id}-{found.reason}.png"), crop)


def _menu_lines(view: View):
    return read_region(view, _full_box(view), psm=11)


def _canvas_focused(page) -> bool:
    try:
        ativo = page.evaluate(JS_ELEMENTO_ATIVO)
    except Exception:
        return False
    return foco_remoto(ativo, sys.platform)


_NIVEIS_DO_MENU = 2


def _dismiss_menu(page, deadline: float | None) -> None:
    """Fecha o menu com Escape depois de confirmar o foco. Não clica fora dele."""
    ensure_deadline(deadline)
    view = refresh(page)
    menu_open = cluster_menu(_menu_lines(view)) is not None
    devtools_open = _rede(view) is not None
    action = plan_dismiss(
        menu_open=menu_open,
        devtools_open=devtools_open,
        canvas_focused=_canvas_focused(page),
    )
    if action == "ja_fechado":
        return
    if action == "devtools_ausente":
        raise FlowStopped("devtools ausente ao dispensar o menu")
    if action == "focar_canvas":
        view.loc.focus()
        _pause(0.15, deadline)
        if not _canvas_focused(page):
            raise FlowStopped("foco do canvas nao confirmado")
    # Um Escape por nível (submenu e menu), cada um só com o menu ainda lido como aberto.
    for _nivel in range(_NIVEIS_DO_MENU):
        page.keyboard.press("Escape")
        _pause(0.35, deadline)
        view = refresh(page)
        outcome = dismiss_outcome(
            menu_open=cluster_menu(_menu_lines(view)) is not None,
            devtools_open=_rede(view) is not None,
        )
        if outcome == "devtools_fechou":
            raise FlowStopped("devtools fechou ao dispensar o menu")
        if outcome == "fechado":
            return
    raise FlowStopped("menu de contexto nao fechou")


def _click_bash(view: View, bash) -> None:
    click_target(
        view,
        ShotTarget(view.capture_id, _full_box(view), bash.center_x, bash.center_y, bash.text),
    )


def _locate_list(view: View, spec: dict, log: RunLog, linha_nova=None) -> ShotTarget:
    """Alvo da cópia: a linha do módulo na lista desta captura.

    ``linha_nova`` (Inscrições, Rede limpa): só a requisição nova, reconferida nesta captura
    (``rede_limpa.alvo_da_copia``); nunca ``primeira_lista``."""
    if linha_nova is not None:
        from canvas_remote import rede_limpa

        return rede_limpa.alvo_da_copia(view, spec, log, linha_nova)
    rede = _rede(view)
    if rede is None:
        raise RuntimeError("rede ausente")
    panel = _panel_box(view, rede)
    lines, words = read_ocr(view, panel, psm=6)
    items = [*lines, *words]
    layout = layout_of(panel, items)
    if layout is None:
        raise RuntimeError("lista sem coluna nome")
    word, how = list_target(words, layout, spec["nome"])
    note = url_ocr_note(items, layout, spec["nome"])
    if word is None:
        found = selected_request(words, layout, spec["nome"], items)
        found = type(found)(
            None,
            how,
            found.table,
            found.details,
            found.menu,
            found.candidate_boxes,
            found.own,
            found.others,
        )
        _record_selection(view, layout, found, log)
        log.diagnostics.append(f"captura {view.capture_id} {note}")
        raise RuntimeError(how.replace("_", " "))
    log.diagnostics.append(
        f"captura {view.capture_id} linha {how} "
        f"caixa ({word.box_left:.0f},{word.box_top:.0f})-({word.box_right:.0f},{word.box_bottom:.0f}) {note}"
    )
    return ShotTarget(view.capture_id, panel, word.center_x, word.center_y, word.text)


def _exigir_menu_da_requisicao(lines, click) -> None:
    """Só abre "Cópia" num menu identificado como o da requisição clicada."""
    tipo = identificar_menu(lines, click)
    if tipo == "requisicao":
        return
    if tipo == "cabecalho":
        raise RuntimeError("clique no cabecalho nome")
    raise RuntimeError("menu da requisicao ambiguo" if tipo == "ambiguo" else "menu da requisicao nao identificado")


_LEITURAS_SUBMENU = 6

# Espera da área de transferência depois do ÚNICO clique em "cURL (bash)": a cópia do
# Windows App pode chegar depois de 0,7 s (19/11/2026: "clipboard nao mudou"). Releituras
# limitadas, somando 3 s, sem novo clique. O conteúdo só é aceito pelo validador existente
# (``validate_curl``), chamado uma única vez depois da espera (ele faz uma sonda de leitura).
_ESPERAS_CLIPBOARD = (0.7, 0.45, 0.45, 0.45, 0.45, 0.5)


def _aguardar_clipboard(before: str, deadline: float | None) -> tuple[str, int]:
    """Conteúdo novo da área de transferência e o número de leituras feitas ("" se não mudou)."""
    for leitura, espera in enumerate(_ESPERAS_CLIPBOARD, start=1):
        _pause(espera, deadline)
        after = read_clipboard()
        if after and after != before and after.strip() != "limpo":
            return after, leitura
    return "", len(_ESPERAS_CLIPBOARD)


def copy_request_bash(page, spec: dict, log: RunLog, deadline: float | None,
                      linha_nova=None) -> dict[str, str]:
    """Clica com o direito na linha da lista e copia só cURL (bash). ``linha_nova``: só a linha nova."""
    ensure_deadline(deadline)
    view = refresh(page)
    target = _locate_list(view, spec, log, linha_nova)
    click_target(view, target, button="right")
    _pause(0.45, deadline)
    view = refresh(page)
    lines = _menu_lines(view)
    kind, chosen = copy_step(lines)
    if kind == "clicar_bash":
        log.recoveries.append(f"submenu bash ja aberto {spec['modulo']}")
    if kind == "abrir_copia":
        _exigir_menu_da_requisicao(lines, (target.shot_x, target.shot_y))
    if kind == "abrir_copia" and chosen is not None:
        cluster = cluster_menu(lines)
        copia = copia_line(cluster) if cluster else None
        if copia is not None:
            point = arrow_point(cluster, copia)
        else:
            point = (chosen.box_right - 4, chosen.center_y)
        click_shot(view, point[0], point[1])
        # O submenu pode levar mais que uma pausa para ser desenhado (14/11/2026: a leitura
        # única o perdeu). Relê sem clicar de novo; o clique em "Cópia" continua único.
        for _leitura in range(_LEITURAS_SUBMENU):
            _pause(0.45, deadline)
            view = refresh(page)
            lines = _menu_lines(view)
            kind, chosen = copy_step(lines)
            if kind == "clicar_bash":
                break
    if kind != "clicar_bash" or chosen is None:
        if kind == "ambigua":
            raise RuntimeError("menu copia ambigua")
        if kind == "ausente" and identificar_menu(lines, (target.shot_x, target.shot_y)) == "cabecalho":
            raise RuntimeError("clique no cabecalho nome")
        raise RuntimeError("submenu bash ausente" if kind != "ausente" else "menu copia ausente")
    clear_clipboard()
    before = read_clipboard()
    _click_bash(view, chosen)
    after, leituras = _aguardar_clipboard(before, deadline)
    if not after:
        clear_clipboard()
        raise RuntimeError("clipboard nao mudou")
    if leituras > 1:
        log.recoveries.append(f"clipboard atrasado {spec['modulo']} leituras={leituras}")
    from src.session_service import extract_cookie_header

    if spec["modulo"] == _inscricoes.MODULO:
        item, log.held_cookie = _validar_copia_inscricoes(after, extract_cookie_header)
        clear_clipboard()
        return item
    item = validate_curl(after, spec["modulo"], spec["needles"])
    log.held_cookie = extract_cookie_header(after) or ""
    clear_clipboard()
    return item


def _validar_copia_inscricoes(raw: str, extrair) -> tuple[dict[str, str], str]:
    """URL exata e JSESSIONID (curl_guard), cookie normalizado como a API e validação JSF."""
    from canvas_remote.curl_guard import assess_curl

    verdict = assess_curl(raw or "", _inscricoes.MODULO)
    if not verdict.ok:
        return {"modulo": _inscricoes.MODULO, "cookie": "sim" if verdict.cookie_name_ok else "nao",
                "http": "-", "classe": verdict.reason, "autenticado": "nao"}, ""
    header = _inscricoes.normalizar_cookie(extrair(raw or "") or "")
    item = _inscricoes.validar(header)
    return {k: item[k] for k in ("modulo", "cookie", "http", "classe", "autenticado")}, header


def _line_is_copia(line) -> bool:
    return eh_rotulo_copia(normalize_text(line.text))


def copy_listed_request(
    page,
    spec: dict,
    log: RunLog,
    *,
    attempts: int = 2,
    deadline: float | None = None,
) -> dict[str, str]:
    """Copia uma requisição 200 já visível. Não navega e não clica em Buscar."""
    if deadline is None:
        deadline = time.perf_counter() + 300
    last = "linha_200_ausente"
    for attempt in range(1, attempts + 1):
        ensure_deadline(deadline)
        view = refresh(page)
        if _rede(view) is None:
            return _blank(spec["modulo"], "rede_ausente")
        try:
            return copy_request_bash(page, spec, log, deadline)
        except FlowStopped:
            raise
        except RuntimeError as exc:
            if "tempo esgotado" in str(exc):
                raise
            last = str(exc).replace(" ", "_")
            log.no_effect.append(f"copia {attempt} {last}")
            _dismiss_menu(page, deadline)
    return _blank(spec["modulo"], last)


def _listed_word(view: View, spec: dict):
    """Primeira requisição do módulo na lista. O OCR da URL não entra na escolha."""
    rede = _rede(view)
    if rede is None:
        return None
    panel = _panel_box(view, rede)
    lines, words = read_ocr(view, panel, psm=6)
    layout = layout_of(panel, [*lines, *words])
    if layout is None:
        return None
    word, _how = list_target(words, layout, spec["nome"])
    return word


def _finished_word(view: View, spec: dict):
    """Linha do módulo com status 200 na mesma captura. Não escolhe o clique da cópia."""
    rede = _rede(view)
    if rede is None:
        return None
    panel = _panel_box(view, rede)
    lines, words = read_ocr(view, panel, psm=6)
    layout = layout_of(panel, [*lines, *words])
    if layout is None:
        return None
    return request_word(words, layout, spec["nome"])


_AREA_VAZIA = (60, 24)  # largura e altura mínimas, em pixels, de uma área branca da lista


def _caixa_dados(layout) -> tuple[int, int, int, int]:
    x0, y0, x1, y1 = layout.data
    return int(x0), int(y0), int(x1), int(y1)


def _regioes_selecionadas(bgr, box) -> int:
    """Fundos azuis densos de texto selecionado na caixa. Só cor, sem OCR.

    Texto azul de link e controles pequenos não contam (área e densidade).
    """
    import cv2
    import numpy as np

    x0, y0, x1, y1 = box
    recorte = bgr[max(0, y0):y1, max(0, x0):x1]
    if not recorte.size:
        return 0
    azul = (recorte[:, :, 0].astype(int) - recorte[:, :, 2].astype(int) > 80) & (recorte[:, :, 0] > 120)
    if not azul.any():
        return 0
    fechado = cv2.morphologyEx(azul.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((5, 9), np.uint8))
    total, _rotulos, estatisticas, _ = cv2.connectedComponentsWithStats(fechado)
    regioes = 0
    for indice in range(1, total):
        x, y, largura, altura, area = (int(valor) for valor in estatisticas[indice])
        if area >= 300 and float(azul[y:y + altura, x:x + largura].mean()) >= 0.5:
            regioes += 1
    return regioes


def _ponto_vazio(view: View, layout) -> tuple[float, float] | None:
    """Ponto numa área branca da lista, abaixo das linhas. Sem área vazia, nenhum ponto."""
    import numpy as np

    x0, y0, x1, y1 = _caixa_dados(layout)
    largura, altura = _AREA_VAZIA
    esquerda = int(layout.columns["nome"][0]) if "nome" in layout.columns else x0
    for topo in range(y1 - altura - 6, y0 + 90, -altura):
        for inicio in range(esquerda, x1 - largura, largura):
            bloco = view.bgr[topo:topo + altura, inicio:inicio + largura]
            if bloco.shape[:2] == (altura, largura) and int(np.min(bloco)) >= 235:
                return inicio + largura / 2, topo + altura / 2
    return None


def _remover_selecao(page, view: View, spec: dict, log: RunLog, deadline: float | None,
                     confirmar_antes: bool = False) -> View | None:
    """Um clique numa área vazia da lista, só se o texto da lista estiver selecionado.

    Devolve a nova captura, ou None se não houve seleção, área vazia segura ou
    clique. Não fecha a Rede, não muda o filtro e não aperta tecla.

    ``confirmar_antes``: imediatamente antes do clique, uma captura nova (só pixels, sem OCR) precisa
    mostrar a mesma seleção azul na caixa da lista e o bloco do clique ainda inteiramente branco;
    senão, nenhum clique (uma linha nova pode ter chegado ali e o clique abriria os detalhes).
    """
    rede = _rede(view)
    if rede is None:
        return None
    panel = _panel_box(view, rede)
    lines, words = read_ocr(view, panel, psm=6)
    layout = layout_of(panel, [*lines, *words])
    if layout is None:
        return None
    caixa = _caixa_dados(layout)
    antes = _regioes_selecionadas(view.bgr, caixa)
    if not antes:
        return None
    ponto = _ponto_vazio(view, layout)
    if ponto is None:
        log.diagnostics.append(f"selecao na lista ({antes}) sem area vazia para desselecionar")
        return None
    if confirmar_antes:
        import numpy as np

        fresca = refresh(page)
        largura, altura = _AREA_VAZIA
        x0, y0 = int(ponto[0] - largura / 2), int(ponto[1] - altura / 2)
        bloco = fresca.bgr[y0:y0 + altura, x0:x0 + largura]
        branco = bloco.shape[:2] == (altura, largura) and int(np.min(bloco)) >= 235
        ainda = _regioes_selecionadas(fresca.bgr, caixa)
        if not branco or not ainda or (fresca.shot_w, fresca.shot_h) != (view.shot_w, view.shot_h):
            log.diagnostics.append(f"desselecao cancelada antes do clique branco={'sim' if branco else 'nao'} "
                                   f"selecao={ainda}")
            return None
        view = fresca
    click_shot(view, ponto[0], ponto[1])
    _pause(0.4, deadline)
    nova = refresh(page)
    rede = _rede(nova)
    depois = None
    if rede is not None:
        lines2, words2 = read_ocr(nova, _panel_box(nova, rede), psm=6)
        layout2 = layout_of(_panel_box(nova, rede), [*lines2, *words2])
        depois = None if layout2 is None else _regioes_selecionadas(nova.bgr, _caixa_dados(layout2))
    log.recoveries.append(f"selecao do texto da lista removida {antes}->{'?' if depois is None else depois}")
    return nova


def _diagnostico_200(
    view: View,
    log: RunLog,
    spec: dict,
    tentativas: int,
    duracoes: list[float],
    restante: float,
    desselecao: bool,
) -> None:
    """Nota e recorte sanitizados da parada de `_gerar_consulta_200`.

    O recorte cobre só as colunas Nome a Hora das primeiras linhas da lista,
    sem painel de detalhes, cabeçalhos HTTP, cookies ou cURL.
    """
    media = sum(duracoes) / len(duracoes) if duracoes else 0.0
    maior = max(duracoes) if duracoes else 0.0
    nota = (
        f"requisicao_200 tentativas={tentativas} leitura_media={media:.1f}s leitura_max={maior:.1f}s "
        f"prazo_restante_na_entrada={restante:.0f}s encerramento=prazo desselecao_tentada={'sim' if desselecao else 'nao'}"
    )
    try:
        rede = _rede(view)
        if rede is None:
            log.diagnostics.append(nota + " rede=ausente")
            return
        panel = _panel_box(view, rede)
        lines, words = read_ocr(view, panel, psm=6)
        layout = layout_of(panel, [*lines, *words])
        if layout is None:
            log.diagnostics.append(nota + " layout=ausente")
            return
        nomes = [
            word
            for word in _column_words(words, layout)
            if spec["nome"].search(re.sub(r"[^\w]", "", normalize_text(word.text)))
        ]
        selecoes = _regioes_selecionadas(view.bgr, _caixa_dados(layout))
        log.diagnostics.append(
            nota
            + f" nome_lido={len(nomes)} coluna_status={'sim' if 'status' in layout.columns else 'nao'}"
            + f" selecoes_azuis={selecoes}"
        )
        esquerda = int(layout.columns["nome"][0]) - 6
        direita = int(max(fim for _inicio, fim in layout.columns.values())) + 6
        topo = int(layout.header_top) - 4
        base = min(view.shot_h, int(layout.header_bottom) + 120)
        _gravar_diagnostico(
            log,
            view.bgr[max(0, topo):base, max(0, esquerda):min(view.shot_w, direita)],
            f"rede-captura-{view.capture_id}-requisicao-200-ausente.png",
        )
    except Exception as exc:
        log.diagnostics.append(nota + f" diagnostico_incompleto={type(exc).__name__}")


def _gerar_consulta_200(page, spec: dict, log: RunLog, deadline: float | None = None) -> None:
    """Um Buscar vazio e espera o 200. Não abre menu e não copia."""
    ensure_deadline(deadline)
    view = refresh(page)
    if _finished_word(view, spec) is not None:
        log.recoveries.append(f"requisicao 200 ja visivel {spec['modulo']}")
        return
    buscar = _button(view, _BUSCAR)
    if buscar is None:
        raise RuntimeError("buscar ausente")
    _click_button(view, buscar)
    tentativas = 0
    duracoes: list[float] = []
    desselecao = False
    restante = float("inf") if deadline is None else deadline - time.perf_counter()
    while True:
        ensure_deadline(deadline)
        inicio = time.perf_counter()
        view = refresh(page)
        achou = _finished_word(view, spec) is not None
        if not achou and not desselecao:
            nova = _remover_selecao(page, view, spec, log, deadline)
            if nova is not None:
                desselecao = True
                view = nova
                achou = _finished_word(view, spec) is not None
        duracoes.append(time.perf_counter() - inicio)
        tentativas += 1
        if achou:
            return
        if deadline is not None and time.perf_counter() + 0.5 >= deadline:
            break
        _pause(0.5, deadline)
    _diagnostico_200(view, log, spec, tentativas, duracoes, restante, desselecao)
    raise RuntimeError("requisicao 200 ausente")


def link_open_academic(cdp_url: str, timeout: float) -> int:
    """Consulta Acadêmica já aberta → Rede → um Buscar → cópia validada."""
    spec = next(item for item in _MODULES if item["modulo"] == "academico")
    log = RunLog()
    deadline = time.perf_counter() + timeout
    pw = None
    item = None
    failed_stage = None
    failed_reason = None
    try:
        pw, page = connect_avd(cdp_url)
        try:
            with log.stage("confirmacao"):
                view = refresh(page)
                print(
                    f"canvas shot={view.shot_w}x{view.shot_h} css={view.css_w:.0f}x{view.css_h:.0f}",
                    flush=True,
                )
                facts = _facts(view)
                print(
                    "confirmacao "
                    f"formulario={'sim' if facts.form_present else 'nao'} "
                    f"aba={facts.identified or 'ausente'} "
                    f"destaque={facts.highlight or 'ausente'} "
                    f"corpo={facts.form_module or 'ausente'}",
                    flush=True,
                )
                if not module_confirmed(facts, spec["modulo"]):
                    _refuse_screen(view, facts, spec["modulo"])
            with log.stage("rede"):
                open_rede(page, spec["filtro"], log, deadline, modulo=spec["modulo"])
            with log.stage("busca"):
                _gerar_consulta_200(page, spec, log, deadline)
            with log.stage("copia"):
                item = copy_request_bash(page, spec, log, deadline)
        except FlowStopped as exc:
            failed_stage = log.stages[-1][0] if log.stages else "inicio"
            failed_reason = _safe_failure(exc)
        except RuntimeError as exc:
            failed_stage = log.stages[-1][0] if log.stages else "inicio"
            failed_reason = _safe_failure(exc)
    except Exception as exc:
        failed_stage = failed_stage or "conexao"
        failed_reason = _safe_failure(exc)
    finally:
        clear_clipboard()
        if pw is not None:
            pw.stop()
    print(log.report(), flush=True)
    print("diagnostico " + ("; ".join(log.diagnostics) or "nenhum"), flush=True)
    if item is None:
        print(f"etapa_interrompida {failed_stage} {failed_reason}", flush=True)
        return 1
    print(
        f"cookie={item['cookie']} | http={item['http']} | {item['classe']} | autenticado={item['autenticado']}",
        flush=True,
    )
    return 0 if item["autenticado"] == "sim" else 1


def _buscar_uma_vez(page, spec: dict, log: RunLog, deadline: float | None = None) -> None:
    ensure_deadline(deadline)
    view = refresh(page)
    if _listed_word(view, spec) is not None:
        log.recoveries.append(f"requisicao reutilizada {spec['modulo']}")
        return
    buscar = _button(view, _BUSCAR)
    if buscar is None:
        raise RuntimeError("buscar ausente")
    _click_button(view, buscar)
    end = time.perf_counter() + 8
    if deadline is not None:
        end = min(end, deadline)
    while time.perf_counter() < end:
        view = refresh(page)
        if _listed_word(view, spec) is not None:
            return
        _pause(0.5, deadline)
    ensure_deadline(deadline)
    raise RuntimeError("requisicao ausente")


def _rgm_autorizado() -> str:
    import os

    from src.env_loader import load_project_env

    load_project_env()
    value = os.environ.get("SIAA_TEST_RGM", "").strip()
    if value:
        return value
    return "39982564"


def _sessao_expirada_na_resposta(html: str) -> bool:
    """Login confirmado no corpo HTTP. Não inclui 403 nem access_denied isolado."""
    lower = (html or "").lower()
    return any(
        marker in lower
        for marker in ("j_username", "j_password", "my.policy", "faca o login", "sessao expir")
    )


def _recusar_sessao_http(html: str) -> None:
    if _sessao_expirada_na_resposta(html):
        raise SessionExpired("sessao expirada")


def _pagina_de_login(html: str) -> bool:
    lower = (html or "").lower()
    return any(
        marker in lower
        for marker in (
            "j_username",
            "j_password",
            "my.policy",
            "access_denied",
            "faca o login",
            "realizar o logoff",
        )
    )


def _tela_titulos(html: str) -> bool:
    if not html or _pagina_de_login(html):
        return False
    folded = normalize_text(html)
    compact = folded.replace(" ", "")
    return "vencimento" in folded or "tipotitulo" in compact or "valorpago" in compact


def _linhas_tabela(html: str) -> int:
    if not html or _pagina_de_login(html):
        return 0
    return len(re.findall(r'data-ri="\d+"', html))


def _consulta_funcional(modulo: str, header: str) -> str:
    """Consulta de leitura com o cookie em memória. Não grava arquivo nem produção."""
    import logging

    from src.session_store import jsessionid_value

    if not jsessionid_value(header):
        raise RuntimeError("cookie em memoria ausente")
    if modulo == _inscricoes.MODULO:
        # Consulta de leitura de Inscrições: um novo GET + ping JSF, sem CPF.
        item = _inscricoes.validar(header)
        if item["classe"] == "sessao_expirada":
            raise SessionExpired("sessao expirada")
        if item["autenticado"] != "sim":
            raise RuntimeError("consulta inscricoes nao autenticada")
        return _inscricoes.linha_consulta(item)
    logging.getLogger("siaa_http").disabled = True
    rgm = _rgm_autorizado()
    try:
        if modulo == "academico":
            from src.siaa_http_client import buscar_aluno

            result = buscar_aluno(
                rgm,
                cookie_header=header,
                incluir_financeiro=False,
                gravar=False,
            )
            html = f"{result.get('search_html') or ''}{result.get('load_html') or ''}"
            _recusar_sessao_http(html)
            if _pagina_de_login(html):
                raise RuntimeError("pagina de login")
            if result.get("status_code") != 200 or not result.get("found"):
                raise RuntimeError("aluno nao encontrado")
            if not result.get("loaded"):
                raise RuntimeError("detalhe nao carregado")
            return (
                "consulta buscar_aluno found=sim loaded=sim "
                f"http={result.get('status_code')} login=nao "
                f"iframes={len(result.get('iframes') or [])}"
            )
        import requests

        from src.siaa_http_client import DEFAULT_HEADERS, buscar_financeiro_aluno

        session = requests.Session()
        session.headers.update(DEFAULT_HEADERS)
        financeiro = buscar_financeiro_aluno(session, rgm, cookie_header=header).get("financeiro") or {}
    finally:
        logging.getLogger("siaa_http").disabled = False
    for campo in ("consulta_html", "vencidos_html", "avencer_html", "pagos_html"):
        _recusar_sessao_http(str(financeiro.get(campo) or ""))
    if financeiro.get("error"):
        erro = str(financeiro.get("error")).lower()
        if "acesso negado" in erro or "access_denied" in erro:
            raise RuntimeError("acesso negado")
        raise RuntimeError("erro da consulta")
    telas = (
        ("vencidos", financeiro.get("vencidos_status"), financeiro.get("vencidos_html")),
        ("a_vencer", financeiro.get("avencer_status"), financeiro.get("avencer_html")),
        ("pagos", financeiro.get("pagos_status"), financeiro.get("pagos_html")),
    )
    if financeiro.get("consulta_status") != 200:
        raise RuntimeError("consulta financeira sem a tela")
    partes = []
    for nome, status, html in telas:
        if status != 200 or not _tela_titulos(str(html or "")):
            raise RuntimeError(f"tela de titulos ausente {nome}")
        partes.append(f"{nome}={_linhas_tabela(str(html or ''))}")
    return "consulta buscar_financeiro_aluno http=200 login=nao " + " ".join(partes)


def _confirmar_modulo(page, modulo: str) -> None:
    view = refresh(page)
    facts = _facts(view)
    print(
        "confirmacao "
        f"modulo={modulo} "
        f"formulario={'sim' if facts.form_present else 'nao'} "
        f"aba={facts.identified or 'ausente'} "
        f"destaque={facts.highlight or 'ausente'} "
        f"corpo={facts.form_module or 'ausente'}",
        flush=True,
    )
    if not module_confirmed(facts, modulo):
        _refuse_screen(view, facts, modulo)


def _selecionar_bem_vindo(page, deadline: float | None = None) -> str:
    """Abre Bem-vindo por um rótulo lido. Sem o controle, não escolhe ponto."""
    ensure_deadline(deadline)
    view = refresh(page)
    lines = read_region(view, _full_box(view), psm=11)
    estado = classificar_devtools(lines, aba=_rede(view) is not None, painel=network_panel_open(lines))
    if estado == "fechado":
        _focus(view)
        page.keyboard.press("F12")

        def _ler():
            atual = refresh(page)
            lidas = read_region(atual, _full_box(atual), psm=11)
            aberto = classificar_devtools(
                lidas, aba=_rede(atual) is not None, painel=network_panel_open(lidas)
            )
            return aberto != "fechado", False

        _aguardar_sinal(_ler, dormir=lambda segundos: _pause(segundos, deadline))
        view = refresh(page)
        lines = read_region(view, _full_box(view), psm=11)
        if classificar_devtools(lines, aba=_rede(view) is not None, painel=network_panel_open(lines)) == "fechado":
            raise RuntimeError("devtools fechado")
    alvo = _linha_exata(lines, "bem-vindo") or _linha_exata(lines, "bem vindo") or _linha_exata(lines, "welcome")
    if alvo is None:
        menu = _linha_menu(lines)
        if menu is None:
            return "ausente"
        click_shot(view, menu.center_x, menu.center_y)
        _pause(0.5, deadline)
        view = refresh(page)
        lines = read_region(view, _full_box(view), psm=11)
        alvo = _linha_exata(lines, "bem-vindo") or _linha_exata(lines, "bem vindo") or _linha_exata(lines, "welcome")
        if alvo is None:
            page.keyboard.press("Escape")
            return "ausente"
    click_shot(view, alvo.center_x, alvo.center_y)
    _pause(0.6, deadline)
    view = refresh(page)
    lines = read_region(view, _full_box(view), psm=11)
    texto = " ".join(normalize_text(line.text) for line in lines)
    if "bem-vindo" not in texto and "bem vindo" not in texto and "welcome" not in texto:
        raise RuntimeError("bem vindo nao confirmado")
    if network_panel_open(lines):
        raise RuntimeError("bem vindo nao confirmado")
    return "selecionado"


def _coletar_modulo(
    page,
    spec: dict,
    log: RunLog,
    deadline: float,
    *,
    ate: str | None = None,
) -> tuple[dict[str, str], str]:
    modulo = spec["modulo"]
    if modulo == _inscricoes.MODULO and ate is None:
        return _coletar_inscricoes(page, spec, log, deadline)
    if ate == "rede":
        with log.stage(f"{modulo}_menu"):
            open_consulta(page, spec, log, deadline)
        with log.stage(f"{modulo}_confirmacao"):
            _confirmar_modulo(page, modulo)
        with log.stage(f"{modulo}_bem_vindo"):
            resultado = _selecionar_bem_vindo(page, deadline)
            print(f"bem_vindo {resultado}", flush=True)
        with log.stage(f"{modulo}_rede"):
            open_rede(page, spec["filtro"], log, deadline, modulo=spec["modulo"])
        view = refresh(page)
        lines = read_region(view, _full_box(view), psm=11)
        painel = network_panel_open(lines)
        print("rede", "confirmada" if painel else "nao", flush=True)
        if not painel:
            raise RuntimeError("rede ausente")
        return {}, ""
    try:
        linha_nova = _abrir_e_buscar(page, spec, log, deadline)
    except ModuloIndisponivel:
        linha_nova = _reabrir_uma_vez(page, spec, log, deadline)
    with log.stage(f"{modulo}_copia"):
        item = copy_request_bash(page, spec, log, deadline, linha_nova=linha_nova)
    header = log.held_cookie
    log.held_cookie = ""
    return item, header


# 07/12/2026 (prova p64 e rn-b6a08018): a aba do módulo mostrava um aluno carregado (a consulta
# funcional faz busca e carga com o mesmo cookie); nesse estado o formulário tem "Limpar" e não tem
# "Buscar", e a coleta parava em "buscar ausente". Um clique no "Limpar" DA PÁGINA, antes da limpeza
# da Rede, para a requisição dele não entrar na contagem do Buscar.
ESPERA_BUSCAR_APOS_LIMPAR_S = 10.0


def _caixa_da_pagina(view: View):
    """Área dos botões da página do SIAA: a de ``_content_box`` cortada na borda esquerda do DevTools.

    ``_content_box`` corta à esquerda do rótulo "Rede" (~x 1651), que ainda inclui a barra do DevTools
    (desde ~x 1448), onde há outro "Limpar". Sem Rede ou sem borda identificada: None (nada é clicado)."""
    from canvas_remote import rede_limpa

    x0, y0, x1, y1 = _content_box(view)
    rede = _rede(view)
    if rede is None:
        return None
    borda = rede_limpa.borda_esquerda_devtools(view, rede)
    if borda is None or borda <= x0 + 40:
        return None
    return x0, y0, min(x1, borda), y1


def _botao_na_caixa(view: View, caixa, pattern: re.Pattern[str]):
    hits = [
        line
        for line in matching(read_region(view, caixa, psm=11), pattern)
        if len(normalize_text(line.text)) <= 36 and line.box_right <= caixa[2]
    ]
    if not hits:
        return None
    hits.sort(key=lambda line: (len(normalize_text(line.text)), line.center_y))
    return hits[0]


def _nota_formulario(log: RunLog, modulo: str, **campos) -> None:
    nota = f"formulario modulo={modulo} " + " ".join(f"{k}={v}" for k, v in campos.items())
    log.diagnostics.append(nota)
    print(nota, flush=True)


def _abrir_e_buscar(page, spec: dict, log: RunLog, deadline: float):
    """Menu, confirmação, Rede, formulário, limpeza e um Buscar. Devolve a ``LinhaNova`` da cópia."""
    modulo = spec["modulo"]
    with log.stage(f"{modulo}_menu"):
        open_consulta(page, spec, log, deadline)
    with log.stage(f"{modulo}_confirmacao"):
        _confirmar_modulo(page, modulo)
    with log.stage(f"{modulo}_rede"):
        open_rede(page, spec["filtro"], log, deadline, modulo=spec["modulo"])
    with log.stage(f"{modulo}_formulario"):
        _garantir_buscar(page, spec, log, deadline)
    with log.stage(f"{modulo}_limpeza"):
        _limpar_antes_do_buscar(page, spec, log, deadline)
    with log.stage(f"{modulo}_busca"):
        return _buscar_requisicao_nova(page, spec, log, deadline)


# Recuperação limitada do aviso "Funcionalidade indisponível" (07/12/2026, ciclo controlado e
# rn-06c7b5cf): fechar só a aba do módulo e reabrir pelo menu recuperou o Acadêmico sem logoff,
# sem login e sem afetar o Financeiro. Uma vez por módulo e por execução, dentro do prazo da prova.
RESERVA_REABERTURA_S = 120.0
_SIMBOLOS_FECHAR = frozenset({"*", "x", "X", "×", "✕", "%"})


def botao_fechar_da_aba(palavras, rotulo) -> tuple[float, float] | None:
    """Função pura. ``palavras``: OCR por palavra da linha da aba; ``rotulo``: a linha da aba do
    módulo (``_module_tab``). O "×" é a única palavra-símbolo 4–30 px à direita da última palavra
    do nome, na mesma linha. 07/12: o rótulo lido já incluía o "×" (lido "*"). Na dúvida, None."""
    nome = [
        w for w in palavras
        if any(c.isalnum() for c in w.text) and w.text.strip() not in _SIMBOLOS_FECHAR
        and w.box_left >= rotulo.box_left - 4 and abs(w.center_y - rotulo.center_y) <= 6
    ]
    if not nome:
        return None
    fim = max(w.box_right for w in nome)
    candidatos = [
        w for w in palavras
        if w.text.strip() in _SIMBOLOS_FECHAR and 4 <= w.box_left - fim <= 30
        and abs(w.center_y - rotulo.center_y) <= 6
    ]
    if len(candidatos) != 1:
        return None
    c = candidatos[0]
    return (c.box_left + c.box_right) / 2, c.center_y


def _traco_escuro(view: View, x: float, y: float) -> bool:
    """Há traço escuro (o "×") em volta do ponto: nunca clicar num ponto vazio."""
    import cv2

    xi, yi = int(x), int(y)
    caixa = view.bgr[max(0, yi - 6):yi + 7, max(0, xi - 6):xi + 7]
    if caixa.size == 0:
        return False
    return int((cv2.cvtColor(caixa, cv2.COLOR_BGR2GRAY) < 110).sum()) >= 6


def _fechar_aba_modulo(page, spec: dict, deadline: float | None) -> None:
    """Um clique no "×" da aba do módulo. Para (FlowStopped) se a aba ou o botão não forem
    identificados sem dúvida, ou se a aba continuar aberta. Login na tela → SessionExpired."""
    view = refresh(page)
    _raise_if_expired(view)
    abas = _module_tabs(view, spec)
    if not abas:
        raise FlowStopped("aba do modulo ausente")
    if len(abas) > 1:
        # Duas abas do mesmo módulo: não há como saber qual tem o aviso. Nada é clicado.
        raise FlowStopped("aba do modulo ambigua")
    tab = abas[0]
    caixa = (int(tab.box_left) - 4, int(tab.box_top) - 8, int(tab.box_right) + 40, int(tab.box_bottom) + 8)
    ponto = botao_fechar_da_aba(read_words(view, caixa, psm=11), tab)
    if ponto is None or not _traco_escuro(view, *ponto):
        raise FlowStopped("fechar aba nao identificado")
    click_shot(view, *ponto)
    _pause(2.0, deadline)
    view = refresh(page)
    _raise_if_expired(view)
    if _module_tab(view, spec) is not None:
        raise FlowStopped("aba do modulo nao fechou")


def _nota_reabertura(log: RunLog, modulo: str, resultado: str) -> None:
    nota = f"recuperacao modulo_indisponivel modulo={modulo} resultado={resultado}"
    log.diagnostics.append(nota)
    print(nota, flush=True)


def _garantir_buscar(page, spec: dict, log: RunLog, deadline: float | None) -> None:
    """Formulário pronto para um Buscar. Com "Buscar" visível, nada muda. Sem "Buscar" e com o
    "Limpar" da página (fora do DevTools): um clique e espera curta (dentro do prazo global) pelo
    "Buscar". Se ele não reaparecer: para (``formulario carregado``), sem segundo clique. Sem
    "Limpar" na página ou sem borda do DevTools: nada é clicado (o Buscar para como antes)."""
    modulo = spec["modulo"]
    ensure_deadline(deadline)
    view = refresh(page)
    if _button(view, _BUSCAR) is not None:
        _nota_formulario(log, modulo, estado="buscar_disponivel")
        return
    caixa = _caixa_da_pagina(view)
    if caixa is None:
        _nota_formulario(log, modulo, estado="sem_buscar", limpar="borda_devtools_indefinida")
        return
    limpar = _botao_na_caixa(view, caixa, _LIMPAR)
    if limpar is None:
        _nota_formulario(log, modulo, estado="sem_buscar", limpar="ausente_na_pagina")
        return
    _nota_formulario(log, modulo, estado="carregado", limpar="pagina")
    _click_button(view, limpar)
    view = wait_refresh(page, lambda v: _button(v, _BUSCAR) is not None,
                        timeout=ESPERA_BUSCAR_APOS_LIMPAR_S, deadline=deadline)
    if _button(view, _BUSCAR) is None:
        # 07/12/2026 (ciclo controlado, 18:22): com a sessão do módulo morta, o Limpar falou com o
        # servidor e a página passou a mostrar "Funcionalidade indisponível". Esse aviso, lido na
        # página, entrega o caso à reabertura única da aba (``_reabrir_uma_vez``).
        try:
            aviso = aviso_da_pagina(view)
        except Exception as exc:  # noqa: BLE001 — leitura falhou: a parada continua a de antes
            aviso = f"ilegivel_{type(exc).__name__}"
        _nota_formulario(log, modulo, resultado="buscar_nao_reapareceu", pagina=aviso)
        if aviso == AVISO_MODULO_INDISPONIVEL:
            raise ModuloIndisponivel("modulo indisponivel")
        if aviso == AVISO_SESSAO_EXPIRADA:
            raise SessionExpired("sessao expirada")
        raise RuntimeError("formulario carregado")
    _nota_formulario(log, modulo, resultado="buscar_disponivel")
    log.recoveries.append(f"formulario {modulo} limpo")


def _reabrir_uma_vez(page, spec: dict, log: RunLog, deadline: float):
    """Só depois de ``ModuloIndisponivel`` (aviso reconhecido na página): fecha a aba do módulo,
    reabre pelo menu, limpa a Rede e faz um Buscar. Uma única vez; aviso de novo → para. Sem
    logoff, sem login e sem execução nova (o orçamento da API não muda)."""
    modulo = spec["modulo"]
    if deadline is not None and deadline - time.perf_counter() < RESERVA_REABERTURA_S:
        _nota_reabertura(log, modulo, "sem_tempo")
        raise ModuloIndisponivel("modulo indisponivel")
    _nota_reabertura(log, modulo, "inicio")
    try:
        with log.stage(f"{modulo}_reabertura"):
            _fechar_aba_modulo(page, spec, deadline)
    except FlowStopped as exc:
        _nota_reabertura(log, modulo, "aba_nao_fechada")
        raise ModuloIndisponivel("modulo indisponivel") from exc
    try:
        linha_nova = _abrir_e_buscar(page, spec, log, deadline)
    except ModuloIndisponivel:
        _nota_reabertura(log, modulo, "aviso_persistiu")
        raise
    _nota_reabertura(log, modulo, "requisicao_nova")
    log.recoveries.append(f"aba {modulo} reaberta apos modulo indisponivel")
    return linha_nova


def _limpar_antes_do_buscar(page, spec: dict, log: RunLog, deadline: float | None) -> None:
    """Rede limpa antes do Buscar (Acadêmico e Financeiro).

    02/12/2026 (rn-0afbe92d, rn-abe8fc2b): com o DevTools de uma coleta anterior aberto, a lista
    já tinha uma linha 200 do módulo; o atalho "requisicao 200 ja visivel" copiou essa linha sem
    Buscar e a sonda deu 302. Agora: um clique em Limpar, lista vazia positiva em duas capturas e a
    mesma reconferência imediatamente antes do Buscar (``rede_limpa``)."""
    from canvas_remote import rede_limpa

    rede_limpa.limpar_rede(page, spec, log, deadline)
    rede_limpa.confirmar_vazia(page, spec, log, "antes_do_buscar", deadline)


def _buscar_requisicao_nova(page, spec: dict, log: RunLog, deadline: float | None):
    """Um Buscar (sem reaproveitar linha nenhuma) e exatamente uma requisição nova do módulo, xhr
    200, na mesma posição em duas capturas. Devolve a ``LinhaNova`` que a cópia reconfere."""
    from canvas_remote import rede_limpa

    ensure_deadline(deadline)
    view = refresh(page)
    buscar = _button(view, _BUSCAR)
    if buscar is None:
        raise RuntimeError("buscar ausente")
    _click_button(view, buscar)
    return rede_limpa.aguardar_requisicao_nova(page, spec, log, deadline)


def _recarregar_portal(page, log: RunLog, deadline: float | None) -> None:
    """F5 no portal (home.jsf) com a Rede aberta: o quadro de Inscrições, depois de aberto uma
    vez, é reaproveitado e não gera GET novo. Foco num ponto neutro do cabeçalho, nunca num link."""
    ensure_deadline(deadline)
    view = refresh(page)
    click_shot(view, view.shot_w * 0.42, view.shot_h * 0.15)
    _pause(0.3, deadline)
    page.keyboard.press("F5")
    log.recoveries.append("portal recarregado para inscricoes")
    _pause(2.0, deadline)

    def _pronto(current: View) -> bool:
        _box, lines = _menu(current)
        return _closest(lines, _inscricoes.SPEC["menu"], 0, current.shot_h) is not None

    view = wait_refresh(page, _pronto, timeout=30, deadline=deadline)
    _raise_if_expired(view)
    if not _pronto(view):
        raise RuntimeError("portal nao recarregou")


def _coletar_inscricoes(page, spec: dict, log: RunLog, deadline: float) -> tuple[dict[str, str], str]:
    """Rede aberta e filtrada; Rede LIMPA (vazia confirmada) antes da recarga do portal; item pelo
    menu; cópia só do GET de abertura gerado agora (nome exato, documento, 200, linha única,
    reconferida na captura da cópia). Sem CPF e sem POST de consulta. Ver ``rede_limpa``."""
    from canvas_remote import rede_limpa

    modulo = spec["modulo"]
    with log.stage(f"{modulo}_rede"):
        open_rede(page, spec["filtro"], log, deadline, modulo=spec["modulo"])
    with log.stage(f"{modulo}_limpeza"):
        rede_limpa.limpar_rede(page, spec, log, deadline)
    with log.stage(f"{modulo}_recarga"):
        _recarregar_portal(page, log, deadline)
        rede_limpa.confirmar_vazia(page, spec, log, "do_menu", deadline)
    with log.stage(f"{modulo}_menu"):
        open_consulta(page, spec, log, deadline)
    with log.stage(f"{modulo}_confirmacao"):
        _confirmar_modulo(page, modulo)
    with log.stage(f"{modulo}_abertura"):
        linha_nova = rede_limpa.aguardar_requisicao_nova(page, spec, log, deadline)
    with log.stage(f"{modulo}_copia"):
        item = copy_request_bash(page, spec, log, deadline, linha_nova=linha_nova)
    header = log.held_cookie
    log.held_cookie = ""
    print(f"{modulo} copia {rede_limpa.impressao_digital(header)}", flush=True)
    return item, header


MODULOS_VALIDOS = tuple(item["modulo"] for item in _MODULES)


def modulos_pedidos(modulos) -> tuple[str, ...]:
    """Módulos a coletar, na ordem do fluxo. ``None`` = os dois de sempre (prova manual
    inalterada); Inscrições só quando pedida."""
    if modulos is None:
        return MODULOS_PADRAO
    pedidos = tuple(m for m in MODULOS_VALIDOS if m in set(modulos))
    if not pedidos or set(modulos) - set(MODULOS_VALIDOS):
        raise RuntimeError("modulos invalidos")
    return pedidos


def _seguir_depois_da_falha(page, log: RunLog, deadline: float, alvo, spec: dict, falha: str | None,
                            etapa: str | None, independencia: bool) -> bool:
    """Registra a falha para a API e decide se o módulo seguinte pode começar. Na dúvida, não."""
    rec, modulo = _recuperacao, spec["modulo"]
    restantes = alvo[alvo.index(spec) + 1:]
    classe, _motivo = rec.classificar(falha or "")
    estado = rec.Estado(False, False, "nao_observado")
    if classe in rec.RECONSTRUTIVEIS | {rec.MODULO_INDISPONIVEL}:
        try:
            if independencia and restantes:
                estado = rec.reconstruir(page, restantes[0], log, deadline)
            else:
                estado = rec.observar_estado(refresh(page), spec)
        except Exception as exc:  # noqa: BLE001 - observar não pode mudar a falha relatada
            estado = rec.Estado(False, False, f"erro_{type(exc).__name__}")
    rec.nota(log, rec.linha_da_falha(modulo, etapa, falha or "", estado.autenticado))
    if not restantes:
        return False
    seguir, motivo = rec.pode_seguir(classe, deadline - time.perf_counter(), estado.conhecido, estado.autenticado,
                                     independencia)
    if motivo == "estado_desconhecido":
        motivo = f"estado_{estado.motivo}"
    rec.nota(log, f"independencia depois_de={modulo} proximo={restantes[0]['modulo']} "
                  f"seguir={'sim' if seguir else 'nao'} motivo={motivo}")
    return seguir


def run(
    cdp_url: str,
    *,
    timeout_sec: float = 300,
    publish_config: PublishConfig | None = None,
    ate: str | None = None,
    modulos=None,
) -> int:
    """Coleta e valida os módulos pedidos, na ordem do fluxo, e para na primeira falha.

    Com ``modulos`` (renovação seletiva), cada módulo é publicado assim que validado:
    publicação confirmada nunca é desfeita nem repetida. Sem ``modulos`` (prova manual,
    API antiga): os dois, publicados no fim, como sempre.
    """
    config = publish_config or capture_publish_config()
    if config.erro:
        print(f"parado {config.erro}", flush=True)
        return 1
    try:
        pedidos = modulos_pedidos(modulos)
    except RuntimeError as exc:
        print(f"parado {exc}", flush=True)
        return 1
    alvo = [spec for spec in _MODULES if spec["modulo"] in pedidos]
    # Sem ``modulos`` (prova manual, API antiga): publica no fim, como sempre. Com
    # ``modulos`` (renovação seletiva): publica cada módulo ao validar.
    seletiva = modulos is not None
    aceitos: dict[str, str] = {}
    print("modulos solicitados " + ",".join(pedidos), flush=True)
    log = RunLog()
    validations: list[dict[str, str]] = []
    consultas: list[str] = []
    publicados: dict[str, str] = {}
    pw = None
    failed: str | None = None
    stop_stage: str | None = None
    deadline = time.perf_counter() + timeout_sec
    recuperar = _recuperacao.ligada()  # desligado por padrão: para na primeira falha, como sempre
    maquina = _recuperacao.Maquina()

    def publicar(modulo: str, guardado: str) -> None:
        if not config.enabled:
            return
        lote = {modulo: guardado}
        try:
            for result in publish_validated(lote, config=config):
                print(linha_publicacao(result), flush=True)
                publicados[result.module] = result.status
        finally:
            lote.clear()

    try:
        pw, page = connect_avd(cdp_url)
        with log.stage("inicio"):
            prepare_start(page, log, deadline)
        for spec in alvo:
            modulo = spec["modulo"]
            started = time.perf_counter()
            if started > deadline:
                validations.append(_blank(modulo, "tempo_esgotado"))
                stop_stage = modulo
                failed = failed or "tempo esgotado"
                print(f"{modulo} | 0.0s | tempo_esgotado", flush=True)
                break
            header = ""
            try:
                if recuperar and ate is None:
                    item, header = _recuperacao.coletar_com_recuperacao(
                        page, spec, log, deadline,
                        lambda spec=spec: _coletar_modulo(page, spec, log, deadline), maquina)
                else:
                    item, header = _coletar_modulo(page, spec, log, deadline, ate=ate)
                if ate == "rede":
                    print("parado antes da busca", flush=True)
                    return 0
                validations.append(item)
                elapsed = time.perf_counter() - started
                print(
                    f"{modulo} coleta {elapsed:.1f}s | cookie={item['cookie']} | "
                    f"http={item['http']} | {item['classe']} | autenticado={item['autenticado']}",
                    flush=True,
                )
                if item["autenticado"] != "sim":
                    # Sonda sem autenticação pode ser sessão caída ou SIAA fora: encerra.
                    stop_stage = f"{modulo}_copia"
                    failed = failed or "probe nao autenticado"
                    break
                with log.stage(f"{modulo}_consulta"):
                    ensure_deadline(deadline)
                    evidencia = _consulta_funcional(modulo, header)
                consultas.append(f"{modulo} {evidencia}")
                print(f"{modulo} {evidencia}", flush=True)
                guardado = cookie_para_publicar(item, header)
                header = ""
                if guardado and seletiva:
                    # Publica já: se o próximo módulo falhar, este fica preservado.
                    try:
                        publicar(modulo, guardado)
                    finally:
                        guardado = ""
                elif guardado:
                    aceitos[modulo] = guardado
                guardado = ""
            except Exception as exc:  # noqa: BLE001
                primeira = (failed, stop_stage)
                if not validations or validations[-1]["modulo"] != modulo:
                    # Classe fixa: nunca texto de exceção (pode repetir valores ou quebrar o parser).
                    if isinstance(exc, SessionExpired):
                        classe = "sessao_expirada"
                    elif isinstance(exc, ModuloIndisponivel):
                        classe = "modulo_indisponivel"
                    elif isinstance(exc, requests.RequestException) or _eh_indisponibilidade_siaa(exc):
                        classe = "indisponivel_siaa"
                    else:
                        classe = "falha_coleta"
                    validations.append(_blank(modulo, classe))
                stop_stage = getattr(log, "etapa_da_falha", None) or (log.stages[-1][0] if log.stages else modulo)
                if isinstance(exc, SessionExpired):
                    failed = "sessao expirada"
                elif isinstance(exc, ModuloIndisponivel):
                    failed = "modulo_indisponivel"
                elif isinstance(exc, requests.RequestException) or _eh_indisponibilidade_siaa(exc):
                    failed = "indisponivel_siaa"
                else:
                    failed = failed or _safe_failure(exc)
                # Qualquer falha encerra a coleta (sem seguir para o próximo módulo). O que já
                # foi validado e publicado na renovação seletiva fica preservado.
                if primeira[0] is not None:
                    failed, stop_stage = primeira  # a causa relatada é sempre a primeira falha
                    break
                if not (recuperar or _recuperacao.sem_login_ligado()) or ate is not None:
                    break
                if not _seguir_depois_da_falha(page, log, deadline, alvo, spec, failed, stop_stage,
                                               recuperar and seletiva):
                    break
            finally:
                header = ""
                log.held_cookie = ""
    except SessionExpired:
        failed = "sessao expirada"
        stop_stage = stop_stage or "inicio"
    except RuntimeError as exc:
        failed = _safe_failure(exc)
        stop_stage = stop_stage or "inicio"
    except Exception as exc:
        failed = "indisponivel_siaa" if _eh_indisponibilidade_siaa(exc) else _safe_failure(exc)
        stop_stage = stop_stage or "conexao"
    finally:
        clear_clipboard()
        if pw is not None:
            pw.stop()
    print(log.report(), flush=True)
    print("diagnostico " + ("; ".join(log.diagnostics) or "nenhum"), flush=True)
    print("intervencao_externa nenhuma", flush=True)
    if failed == "sessao expirada":
        print("diagnostico sessao expirada", flush=True)
        # 05/12/2026 (rn-dd1c339b): sem esta linha o renovador relatava `coleta:desconhecida`.
        print(f"etapa_interrompida {stop_stage} sessao_expirada", flush=True)
    elif failed == "modulo_indisponivel":
        print("diagnostico modulo_indisponivel", flush=True)
        print(f"etapa_interrompida {stop_stage} modulo_indisponivel", flush=True)
    elif failed == "indisponivel_siaa":
        print("diagnostico indisponivel_siaa", flush=True)
    elif failed is not None:
        print(f"etapa_interrompida {stop_stage} {failed}", flush=True)
    print("validacao", flush=True)
    for item in validations:
        print(
            f"  {item['modulo']} | cookie={item['cookie']} | http={item['http']} | "
            f"{item['classe']} | autenticado={item['autenticado']}",
            flush=True,
        )
    for line in consultas:
        print(f"  {line}", flush=True)
    if config.enabled and not seletiva and failed != "sessao expirada":
        # Comportamento de sempre: publica no fim o que foi validado.
        lote = candidatos_publicaveis(aceitos, failed)
        try:
            for result in publish_validated(lote, config=config):
                print(linha_publicacao(result), flush=True)
                publicados[result.module] = result.status
        finally:
            aceitos.clear()
            lote.clear()
    aceitos.clear()
    validados = {item["modulo"] for item in validations if item.get("autenticado") == "sim"}
    consultados = {line.split(" ", 1)[0] for line in consultas}
    publish_ok = (not config.enabled) or all(publicados.get(m) == "ok" for m in pedidos)
    ok = (
        failed is None
        and set(pedidos) <= validados
        and set(pedidos) <= consultados
        and publish_ok
    )
    return 0 if ok else 1


def _eh_indisponibilidade_siaa(exc: BaseException) -> bool:
    nome = type(exc).__name__
    if nome in {"RequestException", "Timeout", "ConnectionError", "ConnectTimeout", "ReadTimeout"}:
        return True
    return re.search(r"\b5\d\d\b", str(exc)) is not None


def _safe_failure(exc: BaseException) -> str:
    text = str(exc).lower()
    if any(token in text for token in ("curl", "jsession", "set-cookie", "authorization")):
        return type(exc).__name__
    return f"{type(exc).__name__} {str(exc).replace(chr(10), ' ')[:120]}"


def copy_listed(cdp_url: str, module: str, timeout: float) -> int:
    """Copia uma requisição já listada. Não navega e não clica em Buscar."""
    spec = next(item for item in _MODULES if item["modulo"] == module)
    log = RunLog()
    pw = None
    started = time.perf_counter()
    item = None
    failed = None
    try:
        pw, page = connect_avd(cdp_url)
        item = copy_request_bash(page, spec, log, started + timeout)
    except Exception as exc:
        failed = _safe_failure(exc)
    finally:
        clear_clipboard()
        if pw is not None:
            pw.stop()
    print(f"duracao {time.perf_counter() - started:.1f}s", flush=True)
    print("recuperacoes " + ("; ".join(log.recoveries) or "nenhuma"), flush=True)
    print("diagnostico " + ("; ".join(log.diagnostics) or "nenhum"), flush=True)
    if item is None:
        print(f"falha {failed}", flush=True)
        return 1
    print(
        f"cookie={item['cookie']} | http={item['http']} | {item['classe']} | autenticado={item['autenticado']}",
        flush=True,
    )
    return 0 if item["autenticado"] == "sim" else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Coleta SIAA no canvas AVD, sem RGM.")
    parser.add_argument("--cdp", default="http://127.0.0.1:9222")
    parser.add_argument("--module", choices=("academico", "financeiro"))
    parser.add_argument("--link", choices=("academico",))
    parser.add_argument("--timeout", type=float, default=90)
    args = parser.parse_args(argv)
    if args.link:
        return link_open_academic(args.cdp.rstrip("/"), args.timeout)
    if args.module:
        return copy_listed(args.cdp.rstrip("/"), args.module, args.timeout)
    try:
        return run(args.cdp.rstrip("/"))
    except RuntimeError as exc:
        print(f"etapa_interrompida {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
