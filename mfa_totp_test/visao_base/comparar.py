"""Compara as estratégias A a I com a mesma regra de decisão. Só lê os JSON de ``ler_motor``.

Uso: python -m visao_base.comparar <pasta dos json> [saida.json]
Cada célula: corretas/total, f = falso (decidiu outro valor), r = recusa quando havia valor certo.
"""
from __future__ import annotations

import collections
import glob
import json
import sys
from difflib import SequenceMatcher

from canvas_remote.visao import UNICO, decidir, letras
from visao_base.construir import SAIDA
from visao_base.decisao import combinar, verdade
from visao_base.sinteticas import amostras as sint

SELECIONADAS = ("destacado", "selecionado")
CRITICOS = ("menu_item", "rede_nome", "rede_status", "rede_tipo")


def carregar(pasta):
    m = json.load(open(SAIDA, encoding="utf-8"))
    r = collections.defaultdict(dict)
    for f in sorted(glob.glob(pasta + "/*.json")):
        d = json.load(open(f, encoding="utf-8"))
        r[d["motor"]].update(d["res"])
    return m["amostras"] + sint(m["sinteticas"]), r


def aproximado(componente, textos):
    """B com o vocabulário APROXIMADO da rodada anterior (semelhança >= 0,8): medido só para mostrar o risco."""
    from canvas_remote.visao import MENU

    listas = {"menu_item": MENU, "rede_status": ("200", "302", "404", "500"), "rede_tipo": ("xhr", "fetch", "documento"),
              "rede_nome": ("consultaacademicojsf", "consultatesourariajsf", "wsvcon01jsf")}
    canon = {"consultaacademicojsf": "academico", "consultatesourariajsf": "financeiro", "wsvcon01jsf": "inscricoes"}
    for t in textos:
        x = letras(t)
        if not x:
            continue
        s, v = max((SequenceMatcher(None, x, k).ratio(), k) for k in listas[componente])
        if s >= 0.65 if len(x) <= 3 else s >= 0.8:
            return UNICO, canon.get(v, v)
    return "ilegivel", None


def estrategias(r):
    t = {"tess_atual": ("t",), "tess_otimo": ("ap", "x4"), "paddle": ("latin_ap",), "paddle_2": ("latin_ap", "latin_norm"), "easyocr": ("ap",)}

    def le(motor, i):
        return [(motor.split("_")[0], r["paddle" if motor == "paddle_2" else motor][i].get(c, "")) for c in t[motor]]

    def uma(*ms):
        return lambda c, i: combinar(c, [x for m in ms for _n, x in le(m, i)])

    def duas(*ms):
        def f(c, i):
            v = decidir(c, (x for m in ms for x in le(m, i)))
            return v.estado, v.valor
        return f

    return {
        "A Tesseract #103": uma("tess_atual"),
        "B vocabulario aproximado": lambda c, i: aproximado(c, [x for _n, x in le("tess_atual", i)]),
        "B vocabulario exato": uma("tess_atual"),
        "C Tesseract preparo novo": uma("tess_otimo"),
        "D Paddle": uma("paddle"),
        "E EasyOCR": uma("easyocr"),
        "F Tess+Paddle": uma("tess_otimo", "paddle"),
        "G Tess+Easy": uma("tess_otimo", "easyocr"),
        "H Paddle+Easy": uma("paddle", "easyocr"),
        "I tres, 2 leituras iguais": duas("tess_otimo", "paddle", "easyocr"),
        "F2 Tess+Paddle, 2 iguais": duas("tess_otimo", "paddle"),
        "C2 Tess, 2 iguais": duas("tess_otimo"),
        "D2 Paddle x2, 2 iguais": duas("paddle_2"),
        "J Paddle x2 > Tess": duas("paddle_2", "tess_otimo"),
        "K Tess > Paddle x2": duas("tess_otimo", "paddle_2"),
        "L Paddle x2 > Tess > Easy": duas("paddle_2", "tess_otimo", "easyocr"),
    }


def placar(f, amostras):
    ok = falso = perigoso = recusa = certa = 0
    for a in amostras:
        g, (e, v) = verdade(a), f(a["componente"], a["id"])
        if e == UNICO:
            if g == (UNICO, v):
                ok += 1
            else:
                falso += 1
                perigoso += v in ("200", "xhr", "academico", "financeiro", "consultaacademica", "consultaalunoscaf")
        elif g[0] == UNICO:
            recusa += 1
        else:
            ok += 1
            certa += 1
    return dict(n=len(amostras), ok=ok, falso=falso, perigoso=perigoso, recusa=recusa, recusa_certa=certa)


def grupos(amostras):
    a = [x for x in amostras if x["componente"] in CRITICOS]
    g = collections.OrderedDict()
    for cj, rot in (("desenvolvimento", "dev"), ("validacao", "val")):
        s = [x for x in a if x["conjunto"] == cj]
        for c, n in (("menu_item", "menu"), ("rede_nome", "nome"), ("rede_status", "status"), ("rede_tipo", "tipo")):
            g[f"{rot}.{n}"] = [x for x in s if x["componente"] == c and x["condicao"] not in SELECIONADAS]
        g[f"{rot}.menu*"] = [x for x in s if x["componente"] == "menu_item" and x["condicao"] in SELECIONADAS]
        g[f"{rot}.rede*"] = [x for x in s if x["componente"] != "menu_item" and x["condicao"] in SELECIONADAS]
    g["val.ineditas"] = [x for x in a if x["conjunto"] == "validacao" and x.get("inedita")]
    s = [x for x in a if x["conjunto"] == "adversarial"]
    g["adv.alvo"] = [x for x in s if verdade(x)[0] == UNICO]
    g["adv.parecido"] = [x for x in s if verdade(x)[0] != UNICO]
    return g


def main():
    amostras, r = carregar(sys.argv[1])
    gs, es = grupos(amostras), estrategias(r)
    tab = {n: {g: placar(f, s) for g, s in gs.items()} for n, f in es.items()}
    print(" " * 27 + " ".join(g.ljust(13) for g in gs))
    for n, linha in tab.items():
        print(n.ljust(27) + " ".join(f"{p['ok']}/{p['n']} f{p['falso']} r{p['recusa']}".ljust(13) for p in linha.values()))
    # recuperados só por um motor e erros comuns
    crit = [x for x in amostras if x["componente"] in CRITICOS]
    certos = {n: {x["id"] for x in crit if es[k](x["componente"], x["id"]) == verdade(x) or
                  (es[k](x["componente"], x["id"])[0] != UNICO and verdade(x)[0] != UNICO)}
              for n, k in (("tesseract", "C Tesseract preparo novo"), ("paddle", "D Paddle"), ("easyocr", "E EasyOCR"))}
    todos = {x["id"] for x in crit}
    so = {n: sorted(s - set().union(*(o for m, o in certos.items() if m != n))) for n, s in certos.items()}
    nenhum = sorted(todos - set().union(*certos.values()))
    print("recuperadas so por um motor:", {n: len(v) for n, v in so.items()}, "| nenhum acerta:", len(nenhum), "de", len(todos))
    por = {x["id"]: x for x in crit}
    print("nenhum:", [(por[i]["componente"], por[i]["esperado"], por[i]["condicao"], por[i].get("incidente")) for i in nenhum][:12])
    for n, f in es.items():
        fs = [(x["componente"], x["esperado"], f(x["componente"], x["id"])[1], x["conjunto"][:3], x["condicao"]) for x in crit
              if f(x["componente"], x["id"])[0] == UNICO and verdade(x) != f(x["componente"], x["id"])]
        if fs:
            print("FALSOS", n, len(fs), fs[:8])
    if len(sys.argv) > 2:
        json.dump(dict(tabela=tab, so_um_motor=so, nenhum=nenhum), open(sys.argv[2], "w", encoding="utf-8"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
