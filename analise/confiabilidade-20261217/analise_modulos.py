"""F4 — Acadêmico × Financeiro e sinais antes da queda (só registros existentes, sem segredos).

uso: python analise_modulos.py <eventos_consolidados.json> > F4-resultado.md
Entrada: lista de eventos de conexao_eventos.jsonl (classe, duracao_ms, em, etapa, modo, modulo, motivo, origem,
status_http) já deduplicados por (em, modulo, etapa, classe). Nenhum valor de cookie, token ou dado de aluno.
"""
from __future__ import annotations

import json
import math
import random
import statistics
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

EV = [e for e in json.load(open(sys.argv[1], encoding="utf-8")) if e["modulo"] in ("academico", "financeiro")]
CORTE_0112 = "2026-12-01T00:00"
CORTE_TREINO = "2026-12-08T00:00"  # divisão temporal fora da amostra
BRT = timezone(timedelta(hours=-3))
rnd = random.Random(20261217)


def t(e):
    return datetime.fromisoformat(e["em"].replace("Z", "+00:00"))


def hora_local(e):
    return t(e).astimezone(BRT).hour


def q(xs, p):
    xs = sorted(xs)
    if not xs:
        return float("nan")
    k = (len(xs) - 1) * p
    i = int(k)
    return xs[i] + (xs[min(i + 1, len(xs) - 1)] - xs[i]) * (k - i)


def fmt(x, d=0):
    return "-" if x is None or (isinstance(x, float) and math.isnan(x)) else f"{x:.{d}f}"


print("# F4 — Acadêmico × Financeiro (registros existentes)\n")
print(f"Eventos: {len(EV)} (Acadêmico e Financeiro), de {EV[0]['em'][:16]} a {EV[-1]['em'][:16]} UTC.\n")

# ---- A. comparativo -----------------------------------------------------------------------------
print("## A. Estrutura das respostas e latência\n")
print("| módulo | período | pings ok | latência do ping mediana/p90/p95 ms | get_inicial 200 mediana/p90 ms | 302 (expirada) | 5xx/0 (indisponível) | expiradas por motivo |")
print("|---|---|---|---|---|---|---|---|")
for m in ("academico", "financeiro"):
    for nome, filtro in (("antes de 01/12", lambda e: e["em"] < CORTE_0112), ("depois de 01/12", lambda e: e["em"] >= CORTE_0112)):
        es = [e for e in EV if e["modulo"] == m and filtro(e)]
        ping = [e["duracao_ms"] for e in es if e["etapa"] == "ping" and e["classe"] == "disponivel" and e["duracao_ms"]]
        gi = [e["duracao_ms"] for e in es if e["etapa"] == "get_inicial" and e["status_http"] == 200 and e["duracao_ms"]]
        exp = [e for e in es if e["classe"] == "sessao_expirada"]
        ind = sum(1 for e in es if e["status_http"] in (0, 502, 503) or e["classe"] == "indisponivel_siaa")
        mot = Counter(e["motivo"] for e in exp)
        print(f"| {m} | {nome} | {len(ping)} | {fmt(q(ping,.5))}/{fmt(q(ping,.9))}/{fmt(q(ping,.95))} | {fmt(q(gi,.5))}/{fmt(q(gi,.9))} | "
              f"{len(exp)} | {ind} | " + ", ".join(f"{k} {v}" for k, v in mot.most_common(4)) + " |")

print("\n### Latência do ping por hora local (mediana ms, depois de 01/12)\n")
print("| hora | " + " | ".join(str(h) for h in range(0, 24, 2)) + " |\n|---" * 1 + "|---" * 12 + "|")
for m in ("academico", "financeiro"):
    linha = []
    for h in range(0, 24, 2):
        xs = [e["duracao_ms"] for e in EV if e["modulo"] == m and e["em"] >= CORTE_0112 and e["etapa"] == "ping"
              and e["classe"] == "disponivel" and e["duracao_ms"] and hora_local(e) in (h, h + 1)]
        linha.append(fmt(q(xs, .5)) if len(xs) >= 5 else "-")
    print(f"| {m} | " + " | ".join(linha) + " |")

# ---- B. sessões vivas: duração e simultaneidade ---------------------------------------------------
print("\n## B. Trechos vivos e quedas\n")
quedas = {m: [] for m in ("academico", "financeiro")}
trechos = {m: [] for m in ("academico", "financeiro")}
seq = {m: [e for e in EV if e["modulo"] == m and e["classe"] in ("disponivel", "sessao_expirada")] for m in quedas}
for m, es in seq.items():
    inicio = None
    for a, b in zip(es, es[1:]):
        if a["classe"] != "disponivel" and b["classe"] == "disponivel":
            inicio = b
        if a["classe"] == "disponivel" and b["classe"] == "sessao_expirada":
            quedas[m].append(b)
            if inicio is not None:
                trechos[m].append(((t(b) - t(inicio)).total_seconds() / 3600, inicio))
            inicio = None
print("| módulo | quedas (disponível → expirada) | trechos medidos | duração mediana h | p90 h | quedas 10–19 h local |")
print("|---|---|---|---|---|---|")
for m in quedas:
    ds = [d for d, _ in trechos[m]]
    print(f"| {m} | {len(quedas[m])} | {len(ds)} | {fmt(q(ds,.5),1)} | {fmt(q(ds,.9),1)} | "
          f"{sum(1 for e in quedas[m] if 10 <= hora_local(e) <= 19)}/{len(quedas[m])} |")
# simultaneidade: queda do outro módulo a até 15 min
sim = 0
for e in quedas["academico"]:
    if any(abs((t(e) - t(f)).total_seconds()) <= 900 for f in quedas["financeiro"]):
        sim += 1
print(f"\nQuedas do Acadêmico com queda do Financeiro em até 15 min: **{sim}/{len(quedas['academico'])}**.")
print("\n### Duração do trecho por origem da abertura\n\n| módulo | origem | n | mediana h |\n|---|---|---|---|")
for m in trechos:
    por = defaultdict(list)
    for d, ini in trechos[m]:
        por[ini.get("origem")].append(d)
    for o, ds in sorted(por.items(), key=lambda kv: str(kv[0])):
        print(f"| {m} | {o} | {len(ds)} | {fmt(q(ds,.5),1)} |")

# ---- C. sinais antes da queda (fora da amostra) ---------------------------------------------------
print("\n## C. Sinais antes da queda (últimos 3/5/10 pings) — teste fora da amostra\n")
print(f"Treino: antes de {CORTE_TREINO[:10]}; teste: a partir de {CORTE_TREINO[:10]}. Casos: as k latências de ping ok "
      "imediatamente antes de uma queda. Controles: k pings ok consecutivos seguidos de outro ping ok, no mesmo módulo; "
      "na versão pareada por horário, só controles na mesma faixa de 2 h local do caso.\n")


def janelas(m, k):
    es = [e for e in EV if e["modulo"] == m and (e["etapa"] == "ping" or e["classe"] == "sessao_expirada")]
    casos, ctrl = [], []
    for i in range(k, len(es)):
        prev = es[i - k:i]
        if not all(p["classe"] == "disponivel" and p["etapa"] == "ping" and p["duracao_ms"] for p in prev):
            continue
        if (t(es[i]) - t(prev[0])).total_seconds() > (k + 2) * 9 * 60:  # sem buracos (intervalo 5–8 min)
            continue
        lat = [p["duracao_ms"] for p in prev]
        reg = {"lat": lat, "em": es[i]["em"], "hora": hora_local(es[i]) // 2, "mod": m}
        if es[i]["classe"] == "sessao_expirada":
            casos.append(reg)
        elif es[i]["classe"] == "disponivel" and es[i]["etapa"] == "ping":
            ctrl.append(reg)
    return casos, ctrl


def feats(lat):
    n = len(lat)
    xs = list(range(n))
    mx, my = statistics.mean(xs), statistics.mean(lat)
    incl = sum((x - mx) * (y - my) for x, y in zip(xs, lat)) / (sum((x - mx) ** 2 for x in xs) or 1)
    return {"media": my, "ultimo": lat[-1], "max": max(lat), "dp": statistics.pstdev(lat), "inclinacao": incl,
            "ultimo_sobre_media": lat[-1] / (statistics.mean(lat[:-1]) or 1) if n > 1 else 1.0}


def auc(pos, neg):
    if not pos or not neg:
        return float("nan")
    s = 0.0
    for p in pos:
        for n_ in neg:
            s += 1.0 if p > n_ else 0.5 if p == n_ else 0.0
    return s / (len(pos) * len(neg))


def ic_auc(pos, neg, B=400):
    if len(pos) < 3 or len(neg) < 3:
        return (float("nan"), float("nan"))
    vs = sorted(auc([rnd.choice(pos) for _ in pos], [rnd.choice(neg) for _ in neg]) for _ in range(B))
    return vs[int(.025 * B)], vs[int(.975 * B)]


print("| k | feature | sentido (treino) | AUC treino | casos/controles treino | AUC teste | IC95% teste | casos/controles teste | AUC teste pareado por hora |")
print("|---|---|---|---|---|---|---|---|---|")
for k in (3, 5, 10):
    C, N = [], []
    for m in ("academico", "financeiro"):
        c, n = janelas(m, k)
        C += c
        N += n
    if len(N) > 3000:
        N = rnd.sample(N, 3000)
    trC = [c for c in C if c["em"] < CORTE_TREINO]
    teC = [c for c in C if c["em"] >= CORTE_TREINO]
    trN = [c for c in N if c["em"] < CORTE_TREINO]
    teN = [c for c in N if c["em"] >= CORTE_TREINO]
    for f in ("media", "ultimo", "max", "dp", "inclinacao", "ultimo_sobre_media"):
        a_tr = auc([feats(c["lat"])[f] for c in trC], [feats(c["lat"])[f] for c in trN])
        sinal = 1 if (math.isnan(a_tr) or a_tr >= .5) else -1  # sentido escolhido SÓ no treino
        pos = [sinal * feats(c["lat"])[f] for c in teC]
        neg = [sinal * feats(c["lat"])[f] for c in teN]
        a_te = auc(pos, neg)
        lo, hi = ic_auc(pos, neg)
        # pareado por faixa horária: média das AUC por faixa, ponderada pelo nº de casos
        num = den = 0.0
        for h in {c["hora"] for c in teC}:
            ph = [sinal * feats(c["lat"])[f] for c in teC if c["hora"] == h]
            nh = [sinal * feats(c["lat"])[f] for c in teN if c["hora"] == h]
            if ph and nh:
                num += auc(ph, nh) * len(ph)
                den += len(ph)
        print(f"| {k} | {f} | {'maior' if sinal > 0 else 'menor'} | {fmt(a_tr if sinal > 0 else 1 - a_tr, 2)} | {len(trC)}/{len(trN)} | "
              f"{fmt(a_te, 2)} | {fmt(lo, 2)}–{fmt(hi, 2)} | {len(teC)}/{len(teN)} | {fmt(num / den if den else float('nan'), 2)} |")
