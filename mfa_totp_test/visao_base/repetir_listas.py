"""Repete a decisão da LISTA INTEIRA da Rede nas capturas sanitizadas: leitura do #103 e camada nova.

A regra de aceitação é a de produção (``avaliar_requisicoes_buscar``) nos dois casos. O gabarito vem dos
rótulos manuais passados pela mesma regra. Recortes do painel (470 px) são recolocados na posição que
ocupam na captura de 1919x838; isso repete a leitura, não a tela toda.

Uso: python -m visao_base.repetir_listas [saida.json [parte/partes]]"""
from __future__ import annotations

import collections
import json
import sys
import time
from unittest.mock import patch

import cv2
import numpy as np

from canvas_remote import rede_limpa as rl
from canvas_remote import visao
from canvas_remote.canvas_actions import View
from visao_base.construir import FIX as FIXTURES, SAIDA

SPEC = {"academico": {"modulo": "academico"}, "financeiro": {"modulo": "financeiro"}}

CONFIG = {"tess": (visao.Tesseract(),), "paddle_tess": visao.MOTORES}


def vista(img, n):
    h, w = img.shape[:2]
    if 400 < w < 1000:
        tela = np.full((838, 1919, 3), 255, np.uint8)
        y = 60 if h > 740 else 109  # posição em que o executor gravou o recorte
        tela[y:y + h, 1447:1447 + w] = img
        img, (h, w) = tela, tela.shape[:2]
    return View(None, float(w), float(h), w, h, img, 0, 0, capture_id=n)


def leitura_atual(cf, img, n, spec):
    """Leitura do #103. No recorte, o painel e o filtro são dados como confirmados, como nos testes do
    projeto (``test_rede_colunas_divisores``): sem isso a leitura atual seria prejudicada pela montagem."""
    v = vista(img, n)
    if not 400 < img.shape[1] < 1000:
        return rl._ler_lista_atual(v, spec)
    painel = (690, 60 if img.shape[0] > 740 else 109, 1917, 834)
    with patch.object(cf, "_rede", return_value=object()), patch.object(cf, "_panel_box", return_value=painel), \
            patch.object(cf, "_filter_evidence", return_value=(True, "")):
        return rl._ler_lista_atual(v, spec)


def gabarito(linhas, spec):
    ys = tuple(float(i * 21) for i in range(len(linhas)))
    return rl.avaliar_requisicoes_buscar(rl.LeituraLista(
        textos=(), modulo=ys,
        ok_200=tuple(y for y, l in zip(ys, linhas) if l["status"] == "200"),
        exato=tuple(y for y, l in zip(ys, linhas) if visao.valor("rede_nome", l["nome"]) == (visao.UNICO, spec["modulo"])),
        documento=tuple(y for y, l in zip(ys, linhas) if l["tipo"] == "xhr"),
        redirecionado=tuple(y for y, l in zip(ys, linhas) if l["status"].startswith("3"))), spec)[1]


def main():
    from canvas_remote import collect_flow as cf

    m = json.load(open(SAIDA, encoding="utf-8"))
    arqs = collections.OrderedDict()
    for a in m["amostras"]:
        if a["componente"] in ("rede_nome", "rede_status", "rede_tipo"):
            arqs.setdefault(a["arquivo"], []).append(a)
    specs = {s["modulo"]: s for s in cf._MODULES if s["modulo"] in SPEC}
    saida, n = [], 0
    parte, partes = (int(x) for x in (sys.argv[2] if len(sys.argv) > 2 else "0/1").split("/"))
    for arq, am in list(arqs.items())[parte::partes]:
        img = cv2.imread(str(FIXTURES / arq))
        if img.shape[1] < 1000 and img.shape[0] < 400:
            continue  # faixas sem painel: entram só por célula
        linhas = collections.defaultdict(dict)
        for a in am:
            linhas[a["caixa"][1]][a["componente"][5:]] = a["esperado"]
        linhas = [linhas[y] for y in sorted(linhas)]
        n += 1
        lidas = {}  # a tabela é lida uma vez por configuração; as decisões usam a mesma leitura
        for rot, motores in CONFIG.items():
            t = time.perf_counter()
            lidas[rot] = (visao.ler_rede(vista(img, n).bgr, motores=motores), round(time.perf_counter() - t, 2))
        for nome, spec in specs.items():
            r = dict(arquivo=arq, conjunto=am[0]["conjunto"], condicao=am[0]["condicao"], spec=nome, certo=gabarito(linhas, spec))
            t = time.perf_counter()
            a = leitura_atual(cf, img, n, spec)
            r["atual"], r["atual_s"] = rl.avaliar_requisicoes_buscar(a, spec)[1], round(time.perf_counter() - t, 2)
            for rot, (rede, seg) in lidas.items():
                for modo in ("apoio", "primaria"):
                    with patch.object(visao, "ler_rede", return_value=rede):
                        f = visao.ler_lista(vista(img, n), spec, lambda: a, modo_atual=modo)
                    r[f"{rot}_{modo}"], r[f"{rot}_{modo}_s"] = rl.avaliar_requisicoes_buscar(f, spec)[1], seg
            saida.append(r)
        if len(sys.argv) > 1:
            json.dump(saida, open(sys.argv[1], "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    if partes == 1:
        mostrar(saida)


def mostrar(saida):
    cols = ["atual"] + [f"{r}_{m}" for r in CONFIG for m in ("apoio", "primaria")]
    for c in cols:
        ac = [r for r in saida if r["certo"] == "ok"]
        re = [r for r in saida if r["certo"] != "ok"]
        print(c.ljust(22), "aceita certo", f"{sum(r[c] == 'ok' for r in ac)}/{len(ac)}", "| aceita errado",
              f"{sum(r[c] == 'ok' for r in re)}/{len(re)}", "| seg. mediana/max", np.median([r[c + "_s"] for r in saida]).round(1), max(r[c + "_s"] for r in saida))
    for r in saida:
        if r["certo"] == "ok" or any(r[c] == "ok" for c in cols):
            print(r["arquivo"].split("/")[-1], r["conjunto"][:3], r["condicao"][:3], r["spec"][:4], r["certo"], "|", *(r[c] for c in cols))


if __name__ == "__main__":
    main()
