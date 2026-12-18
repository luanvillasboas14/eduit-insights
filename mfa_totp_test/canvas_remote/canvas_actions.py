"""Ações no canvas do Windows App: uma captura, OCR da região, uma conversão."""

from __future__ import annotations

import re
import subprocess
import sys
import time
from dataclasses import dataclass, field

import cv2
import numpy as np

from canvas_remote import metricas_ocr
from canvas_remote.canvas_coords import shot_to_css
from remoteapp_ocr import OcrLine, normalize_text, ocr_region_from_bgr_crop

Box = tuple[int, int, int, int]


@dataclass
class View:
    loc: object
    css_w: float
    css_h: float
    shot_w: int
    shot_h: int
    bgr: np.ndarray
    origin_x: float
    origin_y: float
    capture_id: int = 0
    ocr_cache: dict = field(default_factory=dict)
    escolha: str = ""  # vários canvas: "canvas=N escolhido=i dentro=.. topo=.." (vazio com um só)


@dataclass(frozen=True)
class ShotTarget:
    capture_id: int
    region: Box
    shot_x: float
    shot_y: float
    text: str


_CAPTURES = 0


@dataclass
class RunLog:
    stages: list[tuple[str, float, str]] = field(default_factory=list)
    recoveries: list[str] = field(default_factory=list)
    no_effect: list[str] = field(default_factory=list)
    diagnostics: list[str] = field(default_factory=list)
    held_cookie: str = ""

    def stage(self, name: str):
        log = self
        started = time.perf_counter()
        anterior = metricas_ocr.entrar_etapa(name)

        class _Stage:
            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                note = "ok" if exc_type is None else type(exc).__name__
                log.stages.append((name, time.perf_counter() - started, note))
                metricas_ocr.sair_etapa(name, anterior, time.perf_counter() - started)
                print(f"etapa {name} {time.perf_counter() - started:.1f}s {note}", flush=True)
                return False

        return _Stage()

    def report(self) -> str:
        lines = ["etapas"]
        for name, seconds, note in self.stages:
            lines.append(f"  {name} | {seconds:.1f}s | {note}")
        lines.append("recuperacoes")
        if self.recoveries:
            lines.extend(f"  {item}" for item in self.recoveries)
        else:
            lines.append("  nenhuma")
        lines.append("cliques_sem_efeito")
        if self.no_effect:
            lines.extend(f"  {item}" for item in self.no_effect)
        else:
            lines.append("  nenhum")
        lines.append("diagnostico")
        if self.diagnostics:
            lines.extend(f"  {item}" for item in self.diagnostics)
        else:
            lines.append("  nenhum")
        return "\n".join(lines)


def _sessao_caida(page) -> bool:
    from canvas_remote.resource_connect import _desconectado

    return _desconectado(page)


def open_direct_link(cdp_url: str, target: str):
    """Abre o link direto na aba do catálogo. Não faz logout e não cria perfil."""
    from playwright.sync_api import sync_playwright

    from canvas_remote.login_actions import client_action

    pw = sync_playwright().start()
    browser = pw.chromium.connect_over_cdp(cdp_url)
    pages = [page for ctx in browser.contexts for page in ctx.pages]
    urls = [page.url or "" for page in pages]
    action = client_action(urls, target)
    if action == "ausente":
        pw.stop()
        raise RuntimeError("aba do windows app nao encontrada")
    from canvas_remote.login_gate import entry_match, page_layer

    microsoft = [
        page
        for page, url in zip(pages, urls)
        if page_layer(url) == "autenticacao_microsoft"
    ]
    if microsoft:
        microsoft[0].bring_to_front()
        return pw, microsoft[0], False

    chosen = None
    for page, url in zip(pages, urls):
        if page_layer(url) == "conexao_recurso":
            chosen = page
            break
    if chosen is None:
        for page, url in zip(pages, urls):
            if entry_match(url, target) == "reutilizada":
                chosen = page
                break
    if chosen is None:
        pw.stop()
        raise RuntimeError("aba do windows app nao encontrada")
    chosen.bring_to_front()
    if page_layer(chosen.url or "") == "sessao_avd" and _sessao_caida(chosen):
        # Sessão remota caída (aviso "Desconectado"). O botão Reconectar deixou o canvas
        # preto em 14/11/2026 (2 de 2); o catálogo seguido do link direto abriu o recurso.
        chosen.goto(
            "https://windows.cloud.microsoft/",
            wait_until="domcontentloaded",
            timeout=45000,
        )
    elif page_layer(chosen.url or "") == "sessao_avd" and canvas_ready(chosen):
        return pw, chosen, False
    elif page_layer(chosen.url or "") == "sessao_avd":
        from canvas_remote.login_gate import configured_account
        from canvas_remote.resource_connect import classify_resource, read_resource_snapshot

        if classify_resource(read_resource_snapshot(chosen, configured_account())) != "indefinida":
            return pw, chosen, False
        chosen.goto(
            "https://windows.cloud.microsoft/",
            wait_until="domcontentloaded",
            timeout=45000,
        )
    opened = entry_match(chosen.url or "", target) != "reutilizada"
    if opened:
        chosen.goto(target, wait_until="domcontentloaded", timeout=45000)
    return pw, chosen, opened


def connect_avd(cdp_url: str):
    from playwright.sync_api import sync_playwright

    pw = sync_playwright().start()
    browser = pw.chromium.connect_over_cdp(cdp_url)
    page = None
    for ctx in browser.contexts:
        for candidate in ctx.pages:
            if "/webclient/avd/" in (candidate.url or ""):
                page = candidate
                break
        if page:
            break
    if page is None:
        pw.stop()
        raise RuntimeError("aba AVD nao encontrada no CDP")
    page.bring_to_front()
    return pw, page


def ensure_deadline(deadline: float | None) -> None:
    if deadline is not None and time.perf_counter() > deadline:
        raise RuntimeError("tempo esgotado")


def bounded_seconds(timeout: float, deadline: float | None, now: float) -> float:
    if deadline is None:
        return timeout
    return max(0.0, min(timeout, deadline - now))


# Teto de cada leitura de posição do canvas. Sem ele o Playwright espera o elemento por até
# 30 s (timeout padrão): durante "conectando" o Windows App remove e recria o canvas entre a
# contagem e a leitura, e uma única observação consumia 30 s e derrubava a prova (17/11 07:30).
# A espera total continua limitada pelo prazo do chamador, que reobserva em laço.
OBSERVACAO_CANVAS_MS = 1500
# `refresh` roda também no login remoto e na coleta, com o canvas já pronto mas às vezes lento
# (CDP ocupado com o vídeo remoto): teto intermediário, ainda bem abaixo dos 30 s padrão.
CAPTURA_CANVAS_MS = 8000


def _erro_timeout_playwright():
    try:
        from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
    except ImportError:  # pragma: no cover - imagem do executor sempre tem playwright
        return ()
    return PlaywrightTimeoutError


def caixa_canvas(loc, timeout_ms: int = OBSERVACAO_CANVAS_MS):
    """Posição de um canvas, ou None se ele sumiu/foi substituído nesta observação.

    Só o timeout do Playwright vira None (elemento ausente/oculto/trocado dentro do teto
    curto). Qualquer outro erro sobe: navegação, alvo fechado e falhas reais continuam
    tratados por quem chama.
    """
    try:
        return loc.bounding_box(timeout=timeout_ms)
    except _erro_timeout_playwright():
        return None


def inventario_canvas(page, timeout_ms: int = OBSERVACAO_CANVAS_MS) -> str:
    """Todos os canvas da página local: ``i:WxH@x,y d=0/1 t=0/1`` (sem conteúdo). Só leitura."""
    locs = page.locator("canvas")
    partes = []
    for index in range(locs.count()):
        box = caixa_canvas(locs.nth(index), timeout_ms)
        if not box:
            partes.append(f"{index}:sem_caixa")
            continue
        vis = visibilidade_canvas(locs.nth(index), timeout_ms) or {}
        partes.append(f"{index}:{int(box['width'])}x{int(box['height'])}@{int(box['x'])},{int(box['y'])}"
                      f" d={int(vis.get('dentro') is True)} t={int(vis.get('topo') is True)}")
    return f"canvas_total={len(partes)} " + (" | ".join(partes) or "-")


def diferenca_canvas_pagina(view: View, pagina_bgr) -> str:
    """Compara a captura do canvas (a que foi classificada) com o mesmo retângulo da página
    inteira. ``dif_media`` (0-255) e distância de dHash 64 bits. Sem conteúdo."""
    if view is None or pagina_bgr is None:
        return "comparacao=indisponivel"
    escala = view.shot_w / view.css_w if view.css_w else 1.0
    x0, y0 = int(round(view.origin_x * escala)), int(round(view.origin_y * escala))
    recorte = pagina_bgr[y0:y0 + view.shot_h, x0:x0 + view.shot_w]
    if recorte.size == 0:
        return "comparacao=fora_da_pagina"
    if recorte.shape[:2] != view.bgr.shape[:2]:
        recorte = cv2.resize(recorte, (view.shot_w, view.shot_h))
    a = cv2.cvtColor(view.bgr, cv2.COLOR_BGR2GRAY).astype(np.int16)
    b = cv2.cvtColor(recorte, cv2.COLOR_BGR2GRAY).astype(np.int16)
    return f"dif_media={float(np.abs(a - b).mean()):.1f} dhash={dhash_distancia(view.bgr, recorte)}"


def dhash(bgr) -> int:
    """dHash 64 bits (9x8, cinza): impressão da tela sem conteúdo legível."""
    cinza = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY) if bgr.ndim == 3 else bgr
    p = cv2.resize(cinza, (9, 8), interpolation=cv2.INTER_AREA)
    bits = (p[:, 1:] > p[:, :-1]).flatten()
    return int("".join("1" if b else "0" for b in bits), 2)


def dhash_distancia(a, b) -> int:
    return bin(dhash(a) ^ dhash(b)).count("1")


def canvas_size(page, timeout_ms: int = OBSERVACAO_CANVAS_MS) -> str:
    """Maior canvas visível, ou ausente. Não captura imagem."""
    locs = page.locator("canvas")
    best = None
    for index in range(locs.count()):
        box = caixa_canvas(locs.nth(index), timeout_ms)
        if not box:
            continue
        area = box["width"] * box["height"]
        if best is None or area > best[0]:
            best = (area, box)
    if best is None:
        return "ausente"
    box = best[1]
    return f"{int(box['width'])}x{int(box['height'])}"


def canvas_ready(page, timeout_ms: int = OBSERVACAO_CANVAS_MS) -> bool:
    """Canvas grande o bastante para o executor remoto. Uma observação curta, sem ação."""
    locs = page.locator("canvas")
    for index in range(locs.count()):
        box = caixa_canvas(locs.nth(index), timeout_ms)
        if box and box["width"] >= 400 and box["height"] >= 300:
            return True
    return False


# Visibilidade do canvas na página LOCAL do Windows App (não no Edge remoto, que é só pixel):
# o centro do canvas está na janela e é ele (ou um filho) que está no topo nesse ponto.
# ``modal``: algum diálogo LOCAL visível do Windows App (ex.: ``.rdp-conn-modal``, "Nas configurações
# da sessão") cobre o centro do canvas — prova direta de que o canvas não é a tela em uso, sem depender
# de ``elementFromPoint`` (que pode encontrar uma camada de entrada transparente do cliente).
# ``unused``: classe que o cliente põe nos canvas fora de uso (vista em 15/12; só diagnóstico).
_VISIBILIDADE_JS = """el => {
  const r = el.getBoundingClientRect();
  const cx = r.left + r.width / 2, cy = r.top + r.height / 2;
  const dentro = cx >= 0 && cy >= 0 && cx < window.innerWidth && cy < window.innerHeight;
  const t = dentro ? document.elementFromPoint(cx, cy) : null;
  const modal = [...document.querySelectorAll('.rdp-conn-modal,[role=dialog],[role=alertdialog],[aria-modal=true],dialog[open]')]
    .some(m => { const b = m.getBoundingClientRect(); const cs = getComputedStyle(m);
      return cs.display !== 'none' && cs.visibility !== 'hidden' && b.width > 0 && b.height > 0 &&
             cx >= b.left && cx <= b.right && cy >= b.top && cy <= b.bottom && !m.contains(el); });
  const unused = (el.className || '').toString().split(/\\s+/).includes('unused');
  return {dentro: dentro, topo: !!t && (t === el || el.contains(t)), modal: modal, unused: unused};
}"""


def visibilidade_canvas(loc, timeout_ms: int = OBSERVACAO_CANVAS_MS) -> dict | None:
    """``{"dentro": bool, "topo": bool}`` ou None (canvas sumiu, prazo ou erro). Só leitura."""
    try:
        return loc.evaluate(_VISIBILIDADE_JS, timeout=timeout_ms)
    except Exception:
        return None


class CanvasNaoConfirmado(RuntimeError):
    """Mais de um canvas e nenhum identificado sem ambiguidade (visível e no topo). Nenhuma
    captura é devolvida: quem chama trata como canvas indisponível e não interage."""


# Releitura passiva antes de recusar: só leitura do DOM local (caixas e visibilidade), sem captura,
# sem clique e sem tecla. 3 leituras em ~0,6 s cobrem a troca de canvas durante a reconexão.
RELEITURAS_CANVAS = 2
INTERVALO_RELEITURA_CANVAS_S = 0.3


def escolher_canvas(candidatos, visibilidade) -> tuple[int | None, str]:
    """``candidatos``: [(área, índice, caixa)] válidos, na ordem do DOM. Devolve (índice ou None, nota).

    Revisão do #80 (15/12/2026):
    - Mais de um candidato: a identidade só é confirmada quando EXATAMENTE UM tem o centro na janela,
      está no topo nesse ponto e não tem diálogo local por cima. Ambiguidade, nenhum visível ou falha
      na leitura de QUALQUER candidato → None.
    - Um candidato só: a visibilidade também é lida (uma avaliação no DOM local). Falha na leitura,
      centro fora da janela ou diálogo local cobrindo o centro → None. ``topo`` falso sozinho NÃO
      recusa aqui: numa sessão viva o cliente pode ter uma camada de entrada transparente sobre o
      canvas (não verificado); ele fica na nota para coletar evidência antes de virar regra."""
    info = {c[1]: visibilidade(c[1]) for c in candidatos}
    lidos = all(isinstance(info[c[1]], dict) for c in candidatos)

    def ok(c, exigir_topo):
        v = info[c[1]] or {}
        return (v.get("dentro") is True and v.get("modal") is not True
                and (v.get("topo") is True or not exigir_topo))

    if len(candidatos) == 1:
        indice = candidatos[0][1] if lidos and ok(candidatos[0], False) else None
    else:
        confirmados = [c for c in candidatos if ok(c, True)]
        indice = confirmados[0][1] if lidos and len(confirmados) == 1 else None

    def flags(chave):
        return "".join("?" if info[c[1]] is None else ("1" if info[c[1]].get(chave) is True else "0")
                       for c in candidatos)

    if len(candidatos) == 1 and indice is not None and flags("topo") == "1" and flags("unused") == "0":
        return indice, ""  # caso normal: nenhuma nota (o log continua igual ao de sempre)
    tamanhos = ",".join(f"{int(c[2]['width'])}x{int(c[2]['height'])}" for c in candidatos)
    ordem = [c[1] for c in candidatos]
    escolhido = ordem.index(indice) if indice is not None else "nenhum"
    nota = (f"canvas={len(candidatos)} tamanhos={tamanhos} dentro={flags('dentro')} topo={flags('topo')} "
            f"modal={flags('modal')} unused={flags('unused')} escolhido={escolhido}")
    return indice, nota


def _candidatos_canvas(locs) -> list:
    candidatos = []
    for index in range(locs.count()):
        box = caixa_canvas(locs.nth(index), CAPTURA_CANVAS_MS)
        if box and box["width"] >= 400 and box["height"] >= 300:
            candidatos.append((box["width"] * box["height"], index, box))
    return candidatos


def refresh(page, *, dormir=time.sleep) -> View:
    locs = page.locator("canvas")
    for tentativa in range(RELEITURAS_CANVAS + 1):
        if tentativa:
            dormir(INTERVALO_RELEITURA_CANVAS_S)
        candidatos = _candidatos_canvas(locs)
        if not candidatos:
            raise RuntimeError("canvas remoto sem dimensao valida")
        index, escolha = escolher_canvas(candidatos, lambda i: visibilidade_canvas(locs.nth(i)))
        if index is not None:
            break
    else:
        raise CanvasNaoConfirmado(f"canvas nao confirmado {escolha} leituras={RELEITURAS_CANVAS + 1}")
    if escolha and tentativa:
        escolha += f" leituras={tentativa + 1}"
    box = next(c[2] for c in candidatos if c[1] == index)
    loc = locs.nth(index)
    with metricas_ocr.ponto("captura"):
        png = loc.screenshot(type="png", timeout=15000)
        bgr = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR)
    if bgr is None:
        raise RuntimeError("captura do canvas invalida")
    global _CAPTURES
    _CAPTURES += 1
    shot_h, shot_w = bgr.shape[:2]
    return View(
        loc,
        float(box["width"]),
        float(box["height"]),
        shot_w,
        shot_h,
        bgr,
        float(box["x"]),
        float(box["y"]),
        capture_id=_CAPTURES,
        escolha=escolha,
    )


def frac(view: View, x0: float, y0: float, x1: float, y1: float) -> Box:
    return (
        int(view.shot_w * x0),
        int(view.shot_h * y0),
        int(view.shot_w * x1),
        int(view.shot_h * y1),
    )


def clamp_box(view: View, box: Box) -> Box:
    x0, y0, x1, y1 = box
    x0 = max(0, min(view.shot_w - 2, x0))
    y0 = max(0, min(view.shot_h - 2, y0))
    x1 = max(x0 + 1, min(view.shot_w, x1))
    y1 = max(y0 + 1, min(view.shot_h, y1))
    return x0, y0, x1, y1


def read_ocr(view: View, box: Box, *, psm: int = 6) -> tuple[list[OcrLine], list[OcrLine]]:
    key = (clamp_box(view, box), psm)
    cached = view.ocr_cache.get(key)
    if cached is None:
        x0, y0, x1, y1 = key[0]
        cached = ocr_region_from_bgr_crop(
            view.bgr, x0, y0, x1, y1, view.shot_w, view.shot_h, psm=psm
        )
        view.ocr_cache[key] = cached
    else:
        metricas_ocr.leitura_em_cache()
    return cached


def read_region(view: View, box: Box, *, psm: int = 6) -> list[OcrLine]:
    lines, _words = read_ocr(view, box, psm=psm)
    return lines


def read_words(view: View, box: Box, *, psm: int = 6) -> list[OcrLine]:
    _lines, words = read_ocr(view, box, psm=psm)
    return words


def matching(lines: list[OcrLine], pattern: re.Pattern[str]) -> list[OcrLine]:
    found: list[OcrLine] = []
    for line in lines:
        norm = normalize_text(line.text)
        if pattern.search(norm) or pattern.search(line.text):
            found.append(line)
    found.sort(key=lambda line: (line.center_y, line.center_x))
    return found


def pick_line(lines: list[OcrLine], pattern: re.Pattern[str]) -> OcrLine | None:
    hits = matching(lines, pattern)
    if not hits:
        return None
    exact = [line for line in hits if pattern.fullmatch(normalize_text(line.text))]
    pool = exact or hits
    pool.sort(key=lambda line: (len(normalize_text(line.text)), line.center_y))
    return pool[0]


def inside(line: OcrLine, box: Box) -> bool:
    x0, y0, x1, y1 = box
    return x0 <= line.center_x <= x1 and y0 <= line.center_y <= y1


def _css_point(view: View, shot_x: float, shot_y: float):
    return shot_to_css(
        shot_x,
        shot_y,
        shot_width=view.shot_w,
        shot_height=view.shot_h,
        css_width=view.css_w,
        css_height=view.css_h,
    )


def click_shot(view: View, shot_x: float, shot_y: float, *, button: str = "left") -> None:
    point = _css_point(view, shot_x, shot_y)
    if not (0 <= point.css_x <= view.css_w and 0 <= point.css_y <= view.css_h):
        raise RuntimeError("clique fora do canvas")
    view.loc.page.mouse.click(
        view.origin_x + point.css_x,
        view.origin_y + point.css_y,
        button=button,
    )


def hover_shot(view: View, shot_x: float, shot_y: float) -> None:
    point = _css_point(view, shot_x, shot_y)
    if not (0 <= point.css_x <= view.css_w and 0 <= point.css_y <= view.css_h):
        raise RuntimeError("clique fora do canvas")
    view.loc.page.mouse.move(view.origin_x + point.css_x, view.origin_y + point.css_y)


def drag_shot(view: View, x0: float, y0: float, x1: float, y1: float) -> None:
    start = _css_point(view, x0, y0)
    end = _css_point(view, x1, y1)
    box = view.loc.bounding_box()
    if not box:
        raise RuntimeError("canvas sem caixa")
    view.loc.page.mouse.move(box["x"] + start.css_x, box["y"] + start.css_y)
    view.loc.page.mouse.down()
    view.loc.page.mouse.move(box["x"] + end.css_x, box["y"] + end.css_y, steps=12)
    view.loc.page.mouse.up()


def click_target(view: View, target: ShotTarget, *, button: str = "left") -> None:
    if target.capture_id != view.capture_id:
        raise RuntimeError("alvo de outra captura")
    x0, y0, x1, y1 = target.region
    if not (x0 <= target.shot_x <= x1 and y0 <= target.shot_y <= y1):
        raise RuntimeError("alvo fora da regiao da captura")
    click_shot(view, target.shot_x, target.shot_y, button=button)


def click_line(view: View, line: OcrLine, box: Box, *, button: str = "left") -> None:
    if not inside(line, box):
        raise RuntimeError("alvo de OCR fora da regiao lida")
    click_shot(view, line.center_x, line.center_y, button=button)


def find_in(view: View, pattern: re.Pattern[str], box: Box) -> OcrLine | None:
    return pick_line(read_region(view, box), pattern)


def blob(view: View, box: Box) -> str:
    return normalize_text(" ".join(line.text for line in read_region(view, box)))


def letterboxed(view: View) -> bool:
    top = int(view.shot_h * 0.82)
    bottom = view.bgr[top:, :, :]
    if bottom.size == 0:
        return False
    black = np.all(bottom < 12, axis=2).mean()
    return bool(black > 0.75)


def restored_window(view: View) -> tuple[int, int, int, int] | None:
    """Janela do Edge que não ocupa a largura da captura. None se já está maximizada."""
    gray = cv2.cvtColor(view.bgr, cv2.COLOR_BGR2GRAY)
    row_frac = (gray > 12).mean(axis=1)
    rows = np.where((row_frac > 0.20) & (row_frac < 0.90))[0]
    if len(rows) < 40:
        return None
    start = end = int(rows[0])
    for y in rows[1:]:
        if int(y) <= end + 8:
            end = int(y)
        else:
            break
    if end - start < 80:
        return None
    band = gray[start : end + 1]
    cols = np.where((band > 12).mean(axis=0) > 0.25)[0]
    if len(cols) < 80:
        return None
    return int(cols[0]), start, int(cols[-1]), end


def maximize_glyph(view: View, rect: tuple[int, int, int, int]) -> tuple[float, float] | None:
    """Centro do botão maximizar, o quadrado vazado entre minimizar e fechar."""
    _x0, y0, x1, _y1 = rect
    height = 36
    left = max(0, x1 - 260)
    strip = cv2.cvtColor(view.bgr[y0 : y0 + height, left:x1], cv2.COLOR_BGR2GRAY)
    if strip.size == 0 or float(strip.mean()) < 160:
        return None
    mask = strip < 90
    col = mask.sum(axis=0)
    on = np.where(col > 2)[0]
    if len(on) == 0:
        return None
    clusters: list[tuple[int, int]] = []
    a = b = int(on[0])
    for c in on[1:]:
        if int(c) <= b + 6:
            b = int(c)
        else:
            clusters.append((a, b))
            a = b = int(c)
    clusters.append((a, b))
    hollow: list[tuple[float, float]] = []
    for ca, cb in clusters:
        ys = np.where(mask[:, ca : cb + 1].any(axis=1))[0]
        if len(ys) == 0:
            continue
        glyph_top = int(ys.min())
        glyph_bottom = int(ys.max())
        if glyph_bottom - glyph_top < 8:
            continue
        cx = (ca + cb) / 2.0
        cy = (glyph_top + glyph_bottom) / 2.0
        sample = strip[int(cy), int(cx)]
        if sample > 140:
            hollow.append((left + cx, y0 + cy))
    if not hollow:
        return None
    return hollow[0]


def comando_clipboard(acao: str, plataforma: str) -> list[str]:
    """PowerShell no Windows. xclip no Linux. Não há outro caminho."""
    if plataforma == "win32":
        if acao == "ler":
            return ["powershell", "-NoProfile", "-Command", "Get-Clipboard -Raw"]
        return ["powershell", "-NoProfile", "-Command", "Set-Clipboard -Value limpo"]
    if acao == "ler":
        return ["xclip", "-selection", "clipboard", "-o"]
    return ["xclip", "-selection", "clipboard", "-i"]


# Teto de cada leitura: xclip pode travar se o dono da seleção não responder; no Windows o
# PowerShell leva mais para abrir. Estourou = leitura vazia (a espera de 3 s segue limitada).
LEITURA_CLIPBOARD_S = {"win32": 8.0}
LEITURA_CLIPBOARD_PADRAO_S = 2.0


def read_clipboard() -> str:
    comando = comando_clipboard("ler", sys.platform)
    try:
        raw = subprocess.check_output(
            comando,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=LEITURA_CLIPBOARD_S.get(sys.platform, LEITURA_CLIPBOARD_PADRAO_S),
        )
    except (subprocess.CalledProcessError, FileNotFoundError, subprocess.TimeoutExpired):
        return ""
    return raw or ""


def clear_clipboard() -> None:
    comando = comando_clipboard("limpar", sys.platform)
    if sys.platform == "win32":
        subprocess.call(comando)
        return
    # O xclip -i continua em segundo plano servindo a seleção. Sem DEVNULL ele herda o
    # stdout/stderr de quem chamou e segura pipes abertos (testes ficaram presos em 15/11/2026).
    subprocess.run(
        comando,
        input="limpo",
        text=True,
        check=False,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def validate_curl(raw: str, module: str, needles: tuple[str, ...] = ()) -> dict[str, str]:
    """Probe Edge 156 só depois da URL e do nome JSESSIONID. Não executa o cURL."""
    import sys
    import types

    from canvas_remote.curl_guard import assess_curl

    verdict = assess_curl(raw or "", module)
    if not verdict.ok:
        return {
            "modulo": module,
            "cookie": "sim" if verdict.cookie_name_ok else "nao",
            "http": "-",
            "classe": verdict.reason,
            "autenticado": "nao",
        }
    if "flask" not in sys.modules:
        flask = types.ModuleType("flask")

        class _Flask:
            def __init__(self, *args, **kwargs):
                pass

            def route(self, *args, **kwargs):
                return lambda fn: fn

        flask.Flask = _Flask
        flask.jsonify = lambda *args, **kwargs: None
        flask.request = types.SimpleNamespace(headers={}, args={})
        sys.modules["flask"] = flask
    from src.session_curl_diag import probe_readonly
    from src.session_service import extract_cookie_header

    cookie = extract_cookie_header(raw or "")
    if not cookie:
        return {
            "modulo": module,
            "cookie": "sim" if cookie else "nao",
            "http": "-",
            "classe": "curl_recusado",
            "autenticado": "nao",
        }
    probed = probe_readonly(module, cookie, allow_redirects=False)
    classe = str(probed.get("classification") or "")
    status = probed.get("status")
    autenticado = "sim" if classe == "provavel_vivo_200_jsf" else "nao"
    return {
        "modulo": module,
        "cookie": "sim",
        "http": str(status),
        "classe": classe,
        "autenticado": autenticado,
    }


def wait_refresh(page, predicate, timeout: float = 8.0, deadline: float | None = None) -> View:
    end = time.perf_counter() + bounded_seconds(timeout, deadline, time.perf_counter())
    view = refresh(page)
    while time.perf_counter() < end:
        if predicate(view):
            return view
        time.sleep(min(0.7, max(0.0, end - time.perf_counter())))
        if time.perf_counter() >= end:
            break
        view = refresh(page)
    ensure_deadline(deadline)
    return view
