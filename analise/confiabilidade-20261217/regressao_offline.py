"""Regressão offline do executor sobre o banco histórico de capturas (ferramenta reutilizável).

uso (imagem de testes, --network none), uma vez por versão de código:
  docker run --rm --network none -v <codigo>:/codigo:ro -v <banco>:/banco:ro -v <saida>:/saida \
      eduit-testes-executor:local python /saida/regressao_offline.py /codigo /banco/raiz \
      /banco/catalogo.tsv /saida/decisoes-<versao>.jsonl
depois: python comparar_regressao.py decisoes-implantada.jsonl decisoes-candidato.jsonl rotulos.tsv

Por captura compatível, a decisão da versão de código montada em /codigo:
  * menu (recortes 422x603 do menu, recolocados em (0,167) da tela 1919x838, como as fixtures):
    ``open_consulta`` com a tela estática; registra o PRIMEIRO clique (ou a parada). O clique é
    conferido por um OCR independente só da faixa clicada (psm 7), e o "esperado" vem de um OCR
    independente do recorte inteiro (filho do módulo visível ou não). Nada da lógica de decisão
    entra no rótulo.
  * recusa (recortes 1228x167 da área das abas): menu com o filho visível -> clique -> página = recorte.
  * rede (recortes 470xN do fim do painel e 1229xN): ``ler_lista`` + ``avaliar_requisicoes_buscar``.
Uma captura isolada decide uma ETAPA; nunca prova o sucesso de uma execução inteira.
Saída: só classes, coordenadas e textos de rótulos do menu (sem dados de aluno). Nenhuma imagem sai.
"""
from __future__ import annotations

import csv
import json
import os
import re
import sys
import tempfile
import unicodedata
from pathlib import Path
from unittest.mock import patch

CODIGO, BASE, CATALOGO, SAIDA = sys.argv[1:5]
sys.path[:0] = [os.path.join(CODIGO, "mfa_totp_test"), CODIGO]

import cv2  # noqa: E402
import numpy as np  # noqa: E402
import pytesseract  # noqa: E402

from canvas_remote import collect_flow as cf  # noqa: E402
from canvas_remote import rede_limpa as rl  # noqa: E402
from canvas_remote.canvas_actions import RunLog, View  # noqa: E402

SW, SH, TOPO = 1919, 838, 167
SPEC = {m["modulo"]: m for m in cf._MODULES}
SPEC.setdefault("inscricoes", cf._inscricoes.SPEC)
CABECALHOS = {m: s["menu"] for m, s in SPEC.items()}


def norm(t: str) -> str:
    t = unicodedata.normalize("NFKD", t or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"\s+", " ", t).strip()


def tela_menu(recorte) -> View:
    bgr = np.full((SH, SW, 3), 255, np.uint8)
    h, w = recorte.shape[:2]
    bgr[TOPO:TOPO + h, 0:w] = recorte
    return View(_LOC, float(SW), float(SH), SW, SH, bgr, 0, 0, capture_id=1)


def tela_pagina(recorte) -> View:
    bgr = np.full((SH, SW, 3), 255, np.uint8)
    x0, y0 = int(SW * 0.14), int(SH * 0.16)
    h, w = recorte.shape[:2]
    bgr[y0:y0 + h, x0:x0 + w] = recorte
    return View(_LOC, float(SW), float(SH), SW, SH, bgr, 0, 0, capture_id=2)


class _Clicou(Exception):
    pass


class _Mouse:
    """Página simulada: qualquer clique que não passe por ``cf.click_shot`` (caminho antigo do menu)
    também é registrado. Coordenadas CSS = coordenadas da captura (escala 1)."""

    def __init__(self):
        self.registro = None
        self.parar = True

    def click(self, x, y, **_k):
        self.registro.append((round(float(x)), round(float(y))))
        if self.parar:
            raise _Clicou()

    def move(self, *a, **k):
        pass

    down = up = move


class _Teclado:
    def press(self, *a, **k):
        pass

    type = press


class _Pagina:
    def __init__(self):
        self.mouse, self.keyboard = _Mouse(), _Teclado()

    def evaluate(self, *a, **k):
        return None


class _Loc:
    def __init__(self):
        self.page = _Pagina()


_LOC = _Loc()


def _patches(telas, cliques, ao_clicar_para=True):
    _LOC.page.mouse.registro, _LOC.page.mouse.parar = cliques, ao_clicar_para
    def refresh(_page):
        return telas[min(len(cliques), len(telas) - 1)]

    def clique(_v, x, y, **_k):
        cliques.append((round(float(x)), round(float(y))))
        if ao_clicar_para:
            raise _Clicou()

    alvos = {
        "refresh": refresh, "_pause": lambda *a, **k: None, "_raise_if_expired": lambda *a, **k: None,
        "ensure_deadline": lambda *a, **k: None, "_form_matches": lambda *a, **k: False,
        "_aguardar_formulario": lambda page, *_a, **_k: refresh(page), "_module_tab": lambda *a, **k: None,
        "click_shot": clique,
    }
    return [patch.object(cf, n, side_effect=f) for n, f in alvos.items() if hasattr(cf, n)]


def rodar_open(telas, modulo, ao_clicar_para=True):
    cliques: list = []
    ps = _patches(telas, cliques, ao_clicar_para)
    ps.append(patch.object(cf, "_refuse_screen", side_effect=RuntimeError("formulario ausente")))
    with tempfile.TemporaryDirectory() as est, patch.dict(os.environ, {"SIAA_STATE_DIR": est}):
        for p in ps:
            p.start()
        try:
            cf.open_consulta(_LOC.page, SPEC[modulo], RunLog())
            res = "sem_parada"
        except _Clicou:
            res = "clique"
        except getattr(cf, "ModuloIndisponivel", ()) as exc:  # noqa: B030
            res = "modulo_indisponivel"
        except Exception as exc:  # noqa: BLE001
            res = "parou:" + norm(str(exc))[:50]
        finally:
            for p in ps:
                p.stop()
    return res, cliques


def realce_invertido(bgr):
    """Rótulo selecionado (fundo azul, texto branco): inverte só a área azul, para o OCR do VERIFICADOR
    ler o texto (conferido em 17/12 nas paradas 35504ef1, 7a8b31bb e eff4cc44)."""
    b, g, r = (bgr[..., i].astype(int) for i in range(3))
    cinza = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    azul = (b - r > 60) & (b > 120)
    cinza[azul] = 255 - cinza[azul]
    return cv2.cvtColor(cinza, cv2.COLOR_GRAY2BGR)


def ocr_faixa(bgr, y: int) -> str:
    """Texto da faixa clicada: leitura original + leitura com o realce azul invertido (as duas)."""
    textos = []
    for f in (lambda x: x, realce_invertido):
        faixa = cv2.resize(f(bgr[max(0, y - 9):y + 10, 10:322]), None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
        textos.append(norm(pytesseract.image_to_string(faixa, lang="por", config="--psm 7")))
    return " | ".join(textos)


def linhas_menu(recorte):
    return sorted(set(_linhas_menu(recorte)) | set(_linhas_menu(realce_invertido(recorte))))


def _linhas_menu(recorte):
    grande = cv2.resize(recorte, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
    d = pytesseract.image_to_data(grande, lang="por", config="--psm 6", output_type=pytesseract.Output.DICT)
    linhas: dict = {}
    for i, txt in enumerate(d["text"]):
        if txt.strip():
            k = (d["block_num"][i], d["par_num"][i], d["line_num"][i])
            y = (d["top"][i] + d["height"][i] / 2) / 2 + TOPO
            linhas.setdefault(k, [y, []])[1].append(txt)
    return sorted((round(y), norm(" ".join(ws))) for y, ws in linhas.values())


def avaliar_menu(recorte, modulo):
    res, cliques = rodar_open([tela_menu(recorte)], modulo)
    linhas = linhas_menu(recorte)
    filho_visivel = any(SPEC[modulo]["child"].search(t) for _y, t in linhas)
    out = {"resultado": res, "filho_visivel_ocr_independente": filho_visivel}
    if cliques:
        x, y = cliques[0]
        texto = ocr_faixa(tela_menu(recorte).bgr, y)
        if SPEC[modulo]["child"].search(texto):
            alvo = "filho"
        elif re.search(r"\bconsultas?\b", texto):
            acima = [(yy, m) for yy, t in linhas for m, rx in CABECALHOS.items() if yy < y and rx.search(t)]
            alvo = "consultas_do_modulo" if acima and max(acima)[1] == modulo else "consultas_de_outro_modulo"
        elif CABECALHOS[modulo].search(texto):
            alvo = "cabecalho_do_modulo"
        elif any(rx.search(texto) for m, rx in CABECALHOS.items() if m != modulo):
            alvo = "cabecalho_de_outro_modulo"
        elif len(texto) < 3:
            alvo = "ilegivel"
        else:
            alvo = "outro_item"
        out.update(clique=[x, y], alvo_clicado=alvo)
    return out


def avaliar_recusa_real(recorte, modulo, menu_filho):
    res, cliques = rodar_open([tela_menu(menu_filho), tela_pagina(recorte)], modulo, ao_clicar_para=False)
    return {"resultado": res, "cliques": len(cliques)}


def avaliar_rede(img, modulo):
    h, w = img.shape[:2]
    if w >= SW - 1:
        bgr = img[:SH, :SW].copy() if h >= SH else np.vstack([img, np.full((SH - h, SW, 3), 255, np.uint8)])
        painel = None
    else:
        bgr = np.full((SH, SW, 3), 255, np.uint8)
        y0 = 109
        hh = min(h, SH - y0)
        x0 = SW - 2 - w
        bgr[y0:y0 + hh, x0:x0 + w] = img[:hh]
        painel = (x0, y0, SW - 2, SH - 4)
    view = View(None, float(SW), float(SH), SW, SH, bgr, 0, 0, capture_id=3)
    ps = [patch.object(cf, "_filter_evidence", return_value=(True, ""))]
    if painel:
        ps += [patch.object(cf, "_rede", return_value=object()), patch.object(cf, "_panel_box", return_value=painel)]
    for p in ps:
        p.start()
    try:
        leitura = rl.ler_lista(view, SPEC[modulo])
        ys, motivo = rl.avaliar_requisicoes_buscar(leitura, SPEC[modulo])
        return {"resultado": motivo, "linhas": len(ys), "colunas": str(getattr(leitura, "colunas", ""))[:40]}
    except Exception as exc:  # noqa: BLE001
        return {"resultado": "erro:" + type(exc).__name__}
    finally:
        for p in ps:
            p.stop()


def main():
    # Menu com os dois filhos visíveis (fixture do #88, copiada ao lado da saída para as duas versões).
    menu_filho = cv2.imread(os.path.join(os.path.dirname(SAIDA), "menu_filho.png"))
    import hashlib

    por_md5 = {hashlib.md5(p.read_bytes()).hexdigest(): p for p in Path(BASE).rglob("*")
               if p.suffix in (".png", ".jpg")}
    with open(SAIDA, "w", encoding="utf-8") as fo:
        for row in csv.DictReader(open(CATALOGO, encoding="utf-8"), delimiter="\t"):
            arq = por_md5.get(row["md5"])
            if arq is None:
                continue
            img = cv2.imread(str(arq))
            mod = row["modulo"] if row["modulo"] in SPEC else None
            etapa, dims = row["etapa"], (int(row["largura"]), int(row["altura"]))
            r = None
            if etapa in ("menu_observacao", "menu_parada") and dims == (422, 603) and mod:
                r = avaliar_menu(img, mod)
            elif etapa == "formulario_recusa" and dims[1] < 200 and mod:
                r = avaliar_recusa_real(img, mod, menu_filho)
            elif etapa == "rede" and mod in ("academico", "financeiro"):
                r = avaliar_rede(img, mod)
            if r is not None:
                fo.write(json.dumps({"md5": row["md5"], "etapa": etapa, "modulo": mod, "versao_captura": row["versao"],
                                     "origem": row["origem"], "arquivo": row["arquivo"], **r}, ensure_ascii=False) + "\n")
                fo.flush()


if __name__ == "__main__":
    main()
