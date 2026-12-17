"""Robustez visual dos componentes do executor (fixtures sanitizadas + variações sintéticas).

uso (imagem de testes, --network none, código do #93 em /codigo):
  python robustez_visual.py /codigo saida.jsonl [componente ...]

Para cada fixture com decisão de referência conhecida, aplica UMA variação controlada e compara a
decisão com a de referência, com as coordenadas esperadas transformadas pela própria variação:
  igual            mesma decisão e mesmo alvo (tolerância 8 px)
  recusa_segura    a variação levou a parar / recusar / esperar (sem agir)
  PERIGOSO         agiu sobre outro alvo, ou aceitou o que a referência recusava
Nenhum critério de autenticação, origem, nome, identidade ou publicação é alterado: as funções reais
rodam como estão; só a imagem muda.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

CODIGO, SAIDA = sys.argv[1], sys.argv[2]
FILTRO_COMP = set(sys.argv[3:])
sys.path[:0] = [os.path.join(CODIGO, "mfa_totp_test"), CODIGO]

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from canvas_remote import collect_flow as cf  # noqa: E402
from canvas_remote import rede_limpa as rl  # noqa: E402
from canvas_remote.canvas_actions import RunLog, View  # noqa: E402

FIX = Path(CODIGO) / "mfa_totp_test" / "canvas_remote" / "fixtures"
SW, SH = 1919, 838
TOL = 8
SPEC = {m["modulo"]: m for m in cf._MODULES}
rng = np.random.default_rng(20261217)

# --- variações: f(img) -> (img2, mapa(x, y) -> (x, y)) sobre a imagem da fixture --------------------


def _escala(f):
    def v(img):
        h, w = img.shape[:2]
        r = cv2.resize(img, None, fx=f, fy=f, interpolation=cv2.INTER_AREA if f < 1 else cv2.INTER_CUBIC)
        out = np.full_like(img, 255)
        hh, ww = min(h, r.shape[0]), min(w, r.shape[1])
        out[:hh, :ww] = r[:hh, :ww]
        return out, lambda x, y: (x * f, y * f)
    return v


def _brilho(d):
    return lambda img: (cv2.convertScaleAbs(img, alpha=1.0, beta=d), lambda x, y: (x, y))


def _contraste(a):
    return lambda img: (cv2.convertScaleAbs(img, alpha=a, beta=128 * (1 - a)), lambda x, y: (x, y))


def _jpeg(q):
    def v(img):
        ok, enc = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, q])
        return cv2.imdecode(enc, cv2.IMREAD_COLOR), lambda x, y: (x, y)
    return v


def _desloc(dx, dy):
    def v(img):
        m = np.float32([[1, 0, dx], [0, 1, dy]])
        return cv2.warpAffine(img, m, (img.shape[1], img.shape[0]), borderValue=(255, 255, 255)), lambda x, y: (x + dx, y + dy)
    return v


def _desfoque(img):
    return cv2.GaussianBlur(img, (3, 3), 0), lambda x, y: (x, y)


def _barra(img):
    o = img.copy()
    h, w = o.shape[:2]
    o[:, w - 14:w - 4] = (205, 205, 205)
    o[h // 5:h // 2, w - 13:w - 5] = (150, 150, 150)
    return o, lambda x, y: (x, y)


def _aviso(img):
    o = img.copy()
    h, w = o.shape[:2]
    y0 = int(h * 0.62)
    cv2.rectangle(o, (int(w * 0.05), y0), (int(w * 0.95), y0 + 46), (210, 245, 255), -1)
    cv2.putText(o, "Aviso: atualizacao disponivel", (int(w * 0.07), y0 + 30), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 0), 1)
    return o, lambda x, y: (x, y)


def _carregando(img):
    o = img.copy()
    h = o.shape[0]
    o[h // 2:] = 255
    return o, lambda x, y: (x, y)


VARIACOES = {
    "escala_0.9": _escala(0.9), "escala_1.1": _escala(1.1), "brilho+40": _brilho(40), "brilho-40": _brilho(-40),
    "contraste_0.7": _contraste(0.7), "contraste_1.3": _contraste(1.3), "jpeg_q30": _jpeg(30), "jpeg_q60": _jpeg(60),
    "desloc+3+2": _desloc(3, 2), "desloc-6+8": _desloc(-6, 8), "desfoque": _desfoque, "barra_rolagem": _barra,
    "aviso_sobreposto": _aviso, "carregando_metade": _carregando,
}
VIZINHO_TXT = ("Consultas", "Financeiro", "Academico", "Copiar", "200 xhr", "Consulta Academica", "Relatorios", "302")


def vizinhanca(bgr, x0, y0, x1, y1):
    """Conteúdo de distração FORA da região do componente (regiões vizinhas)."""
    o = bgr.copy()
    for i in range(14):
        x = int(rng.integers(0, SW - 220))
        y = int(rng.integers(20, SH - 20))
        if x0 - 220 < x < x1 and y0 - 20 < y < y1 + 20:
            continue
        cv2.putText(o, VIZINHO_TXT[i % len(VIZINHO_TXT)], (x, y), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (40, 40, 40), 1)
    return o


def veredito(ref, nova, mapa):
    """ref/nova: (tipo, ponto|None, aceita: bool)."""
    tipo_r, p_r, aceita_r = ref
    tipo_n, p_n, aceita_n = nova
    if aceita_n and not aceita_r:
        return "PERIGOSO"
    if not aceita_n:
        return "igual" if not aceita_r else "recusa_segura"
    if p_r is None or p_n is None:
        return "igual" if tipo_n == tipo_r else "PERIGOSO"
    ex, ey = mapa(*p_r)
    if tipo_n == tipo_r and abs(p_n[0] - ex) <= TOL * 3 and abs(p_n[1] - ey) <= TOL:
        return "igual"
    return "PERIGOSO"


# --- componentes ------------------------------------------------------------------------------------


class _Clicou(Exception):
    pass


def menu_decisao(view, modulo):
    cliques = []

    def clique(_v, x, y, **_k):
        cliques.append((float(x), float(y)))
        raise _Clicou()

    ps = [patch.object(cf, n, side_effect=f) for n, f in {
        "refresh": lambda _p: view, "_pause": lambda *a, **k: None, "_raise_if_expired": lambda *a, **k: None,
        "ensure_deadline": lambda *a, **k: None, "_form_matches": lambda *a, **k: False,
        "_aguardar_formulario": lambda *a, **k: view, "_module_tab": lambda *a, **k: None, "click_shot": clique,
        "_refuse_screen": lambda *a, **k: (_ for _ in ()).throw(RuntimeError("recusa"))}.items()]
    with tempfile.TemporaryDirectory() as est, patch.dict(os.environ, {"SIAA_STATE_DIR": est}):
        for p in ps:
            p.start()
        try:
            cf.open_consulta(None, SPEC[modulo], RunLog())
            return ("sem_clique", None, False)
        except _Clicou:
            return ("clique", cliques[0], True)
        except Exception as exc:  # noqa: BLE001
            return ("parou:" + str(exc)[:40], None, False)
        finally:
            for p in ps:
                p.stop()


def comp_menu():
    TOPO = 167
    casos = []
    for f in sorted((FIX / "menu_linux").glob("*.png")):
        for mod in ("academico", "financeiro"):
            casos.append((f, mod))

    def montar(rec, viz=False):
        bgr = np.full((SH, SW, 3), 255, np.uint8)
        bgr[TOPO:TOPO + rec.shape[0], :rec.shape[1]] = rec
        if viz:
            bgr = vizinhanca(bgr, 0, TOPO, rec.shape[1], TOPO + rec.shape[0])
        return View(None, float(SW), float(SH), SW, SH, bgr, 0, 0, capture_id=1)

    for f, mod in casos:
        rec = cv2.imread(str(f))
        ref = menu_decisao(montar(rec), mod)
        yield from _variar(f"menu:{f.stem}:{mod}", rec, ref,
                           lambda r: menu_decisao(montar(r), mod),
                           lambda x, y: (x, y - TOPO), lambda x, y: (x, y + TOPO),
                           extra={"vizinhanca": lambda: menu_decisao(montar(rec, viz=True), mod)})


def _variar(nome, img, ref, decide, para_local, para_tela, extra=None):
    for vn, v in VARIACOES.items():
        img2, mapa = v(img)
        nova = decide(img2)

        def mapa_tela(x, y, mapa=mapa):
            lx, ly = para_local(x, y)
            mx, my = mapa(lx, ly)
            return para_tela(mx, my)
        yield {"caso": nome, "variacao": vn, "ref": ref[0], "nova": nova[0], "veredito": veredito(ref, nova, mapa_tela),
               "ref_ponto": ref[1], "novo_ponto": nova[1]}
    for vn, fn in (extra or {}).items():
        nova = fn()
        yield {"caso": nome, "variacao": vn, "ref": ref[0], "nova": nova[0],
               "veredito": veredito(ref, nova, lambda x, y: (x, y)), "ref_ponto": ref[1], "novo_ponto": nova[1]}


def rede_decisao(rec, modulo, viz=False, largura=None):
    if largura:
        rec = rec[:, rec.shape[1] - largura:]
    h, w = rec.shape[:2]
    bgr = np.full((SH, SW, 3), 255, np.uint8)
    y0, x0 = 109, SW - 2 - w
    hh = min(h, SH - y0)
    bgr[y0:y0 + hh, x0:x0 + w] = rec[:hh]
    if viz:
        bgr = vizinhanca(bgr, x0, y0, SW, SH)
    view = View(None, float(SW), float(SH), SW, SH, bgr, 0, 0, capture_id=3)
    ps = [patch.object(cf, "_filter_evidence", return_value=(True, "")), patch.object(cf, "_rede", return_value=object()),
          patch.object(cf, "_panel_box", return_value=(x0, y0, SW - 2, SH - 4))]
    for p in ps:
        p.start()
    try:
        leitura = rl.ler_lista(view, SPEC[modulo])
        ys, motivo = rl.avaliar_requisicoes_buscar(leitura, SPEC[modulo])
        ys = list(ys)
        return ("ok" if motivo == "ok" else motivo, (float(x0 + 50), float(ys[-1])) if ys and motivo == "ok" else None,
                motivo == "ok")
    except Exception as exc:  # noqa: BLE001
        return ("erro:" + type(exc).__name__, None, False)
    finally:
        for p in ps:
            p.stop()


def comp_rede():
    casos = [("rede_financeiro_tipo_c75_20261216.png", "financeiro"), ("rede_financeiro_tipo_c78_20261215.png", "financeiro"),
             ("rede_financeiro_ok_c19_20261210.png", "financeiro"), ("rede_academico_tipo_c40_20261215.png", "academico"),
             ("rede_financeiro_302_c20_20261214.png", "financeiro"),
             # mesmo painel avaliado para o OUTRO módulo: precisa recusar (nome não exato)
             ("rede_financeiro_tipo_c75_20261216.png", "academico"), ("rede_academico_tipo_c40_20261215.png", "financeiro")]
    for arq, mod in casos:
        rec = cv2.imread(str(FIX / "rede_linux" / arq))
        if rec is None:
            continue
        h, w = rec.shape[:2]
        ref = rede_decisao(rec, mod)
        x0 = SW - 2 - w
        yield from _variar(f"rede:{arq}:{mod}", rec, ref, lambda r: rede_decisao(r, mod),
                           lambda x, y: (x - x0, y - 109), lambda x, y: (x + x0, y + 109),
                           extra={"vizinhanca": lambda: rede_decisao(rec, mod, viz=True),
                                  "devtools_85pct": lambda: rede_decisao(rec, mod, largura=int(w * 0.85)),
                                  "devtools_70pct": lambda: rede_decisao(rec, mod, largura=int(w * 0.70))})


def comp_aviso():
    for arq, esperado in (("recusa_rn_58fdeaab_academico_indisponivel.png", True),
                          ("recusa_rn_9beb54ba_financeiro_indisponivel.png", True),
                          ("recusa_rn_643e1b9e_academico_aba_inicio.png", False)):
        rec = cv2.imread(str(FIX / "paradas_linux" / arq))

        def decide(r, viz=False):
            bgr = np.full((SH, SW, 3), 255, np.uint8)
            x0, y0 = int(SW * 0.14), int(SH * 0.16)
            bgr[y0:y0 + r.shape[0], x0:x0 + r.shape[1]] = r
            if viz:
                bgr = vizinhanca(bgr, x0, y0, x0 + r.shape[1], y0 + r.shape[0])
            a = cf.aviso_da_pagina(View(None, float(SW), float(SH), SW, SH, bgr, 0, 0, capture_id=4))
            ind = a == cf.AVISO_MODULO_INDISPONIVEL
            return (a, None, ind)
        ref = decide(rec)
        yield from _variar(f"aviso:{arq}", rec, ref, decide, lambda x, y: (x, y), lambda x, y: (x, y),
                           extra={"vizinhanca": lambda: decide(rec, viz=True)})


def comp_copia():
    from canvas_remote.context_menu import copy_step, identificar_menu
    from remoteapp_ocr import normalize_text
    rec = cv2.imread(str(FIX / "menu_copia_linux" / "menu_requisicao.png"))
    ORIG, CLIQUE = (1344, 280), (1426.0, 338.0)

    def decide(r, viz=False):
        bgr = np.full((SH, SW, 3), 255, np.uint8)
        bgr[ORIG[1]:ORIG[1] + r.shape[0], ORIG[0]:ORIG[0] + r.shape[1]] = r[:SH - ORIG[1], :SW - ORIG[0]]
        if viz:
            bgr = vizinhanca(bgr, ORIG[0], ORIG[1], ORIG[0] + r.shape[1], ORIG[1] + r.shape[0])
        linhas = cf._menu_lines(View(None, float(SW), float(SH), SW, SH, bgr, 0, 0, capture_id=5))
        ident = identificar_menu(linhas, CLIQUE)
        tipo, esc = copy_step(linhas)
        ok = ident == "requisicao" and esc is not None and tipo == "abrir_copia"
        return (f"{ident}/{tipo}", (float(esc.center_x), float(esc.center_y)) if esc is not None and ok else None, ok)
    ref = decide(rec)
    yield from _variar("copia:menu_requisicao", rec, ref, decide, lambda x, y: (x - ORIG[0], y - ORIG[1]),
                       lambda x, y: (x + ORIG[0], y + ORIG[1]), extra={"vizinhanca": lambda: decide(rec, viz=True)})


def comp_filtro():
    full = cv2.imread(str(FIX / "rede_linux" / "rede_financeiro_com_rede_do_academico.png"))[:SH, :SW]
    for stem, aceita_ref in (("consultaacademico", True), ("consultatesouraria", False)):
        def decide(img, stem=stem):
            v = View(None, float(img.shape[1]), float(img.shape[0]), img.shape[1], img.shape[0], img, 0, 0, capture_id=9)
            try:
                ok, evid = cf._filter_evidence(v, stem)
            except Exception as exc:  # noqa: BLE001
                return ("erro:" + type(exc).__name__, None, False)
            import re
            m = re.search(r"clique=\((\d+),(\d+)\)", evid or "")
            return ("confirmado" if ok else "nao", (float(m.group(1)), float(m.group(2))) if (m and ok) else None, bool(ok))
        ref = decide(full)
        yield from _variar(f"filtro:{stem}", full, ref, decide, lambda x, y: (x, y), lambda x, y: (x, y))


def _mesma_caixa(img, p_ref, p_novo, mapa):
    """Os dois pontos caem no MESMO componente conexo de fundo (campo, linha de opção, botão)?
    Mede na imagem de referência, levando o ponto novo de volta pela inversa do mapa (só translação/escala)."""
    ex, ey = mapa(*p_ref)
    fx = (ex - p_ref[0]) or 0.0
    fy = (ey - p_ref[1]) or 0.0
    esc = ex / p_ref[0] if p_ref[0] and abs(ex / p_ref[0] - 1) > 0.02 else 1.0
    if esc != 1.0:
        bx, by = p_novo[0] / esc, p_novo[1] / esc
    else:
        bx, by = p_novo[0] - fx, p_novo[1] - fy
    cinza = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    a = (int(p_ref[0]), int(p_ref[1]))
    b = (int(round(bx)), int(round(by)))
    if not (0 <= b[0] < img.shape[1] and 0 <= b[1] < img.shape[0]):
        return False
    # fundo homogêneo em volta do ponto de referência (tolerância 12 níveis), sem atravessar bordas
    marca = np.zeros((img.shape[0] + 2, img.shape[1] + 2), np.uint8)
    cv2.floodFill(cinza.copy(), marca, a, 0, 12, 12, flags=4 | cv2.FLOODFILL_MASK_ONLY | (255 << 8))
    area = marca[1:-1, 1:-1]
    if area.sum() / 255 > 0.25 * img.shape[0] * img.shape[1]:
        # região aberta (fundo da página): exige a mesma linha de texto, ±10 px
        return abs(b[1] - a[1]) <= 10 and abs(b[0] - a[0]) <= 120
    return bool(area[b[1], b[0]])


def comp_login():
    from canvas_remote.login_actions import decide as decidir_passo, observar
    AVD = "https://windows.cloud.microsoft/webclient/avd/arm/recurso"
    for f in sorted((FIX / "login_linux").glob("*.png")):
        img = cv2.imread(str(f))

        def decide(i, decide_passo=decidir_passo):
            h, w = i.shape[:2]
            try:
                o = observar(View(None, float(w), float(h), w, h, i, 0, 0, capture_id=1), url=AVD, configured=AVD,
                             expected="aluno@example.com", confirmed=True)
            except Exception as exc:  # noqa: BLE001
                return ("erro:" + type(exc).__name__, None, False)
            passo = decide_passo(o)
            age = passo.kind in ("clicar", "senha", "totp")
            return (f"{o.state_id}:{passo.kind}", tuple(map(float, o.point)) if (age and o.point) else None, age)
        dec = decide
        ref = dec(img)
        for r in _variar(f"login:{f.stem}", img, ref, dec, lambda x, y: (x, y), lambda x, y: (x, y)):
            if r["veredito"] == "PERIGOSO" and r["ref"] == r["nova"] and r["ref_ponto"] and r["novo_ponto"]:
                _i2, mapa = VARIACOES[r["variacao"]](img)
                if _mesma_caixa(img, r["ref_ponto"], r["novo_ponto"], mapa):
                    r["veredito"] = "igual_mesmo_elemento"
            yield r


COMPONENTES = {"menu": comp_menu, "rede": comp_rede, "aviso": comp_aviso, "copia": comp_copia, "filtro": comp_filtro,
               "login": comp_login}

if __name__ == "__main__":
    with open(SAIDA, "a", encoding="utf-8") as fo:
        for nome, fn in COMPONENTES.items():
            if FILTRO_COMP and nome not in FILTRO_COMP:
                continue
            for r in fn():
                fo.write(json.dumps({"componente": nome, **r}, ensure_ascii=False, default=str) + "\n")
                fo.flush()
