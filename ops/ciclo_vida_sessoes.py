"""Ciclo de vida de cada sessão publicada (Acadêmico e Financeiro). Offline: só lê cópias.

python ops/ciclo_vida_sessoes.py PASTA [PASTA ...] [--csv saida.csv] [--ate AAAA-MM-DDTHH:MM:SSZ]
Entradas: as mesmas de indicadores_aberturas.py. Nenhum valor de cookie é lido nem gravado.

Fim de cada sessão (só o primeiro caso é expiração comprovada durante o expediente):
- queda_no_expediente: sonda boa e depois sessão expirada no mesmo dia de agenda;
- expirou_na_noite: boa até a agenda fechar e expirada na reabertura; o instante não é conhecido;
- substituida_viva: nova publicação antes de qualquer expiração;
- fim_dos_dados: ainda viva na última sonda;
- sem_confirmacao: nenhuma sonda boa depois da publicação.
Queda = ponto médio entre a última sonda boa e a primeira expirada. 5xx, rede e timeout nunca contam como expiração.
"""
import argparse, csv, math, statistics as st, sys
from bisect import bisect_right
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path
import indicadores_aberturas as ia

MODS, t = ia.MODS, ia.t
EXPIRADA, BOA = {"sessao_expirada"}, {"disponivel"}
PERIODOS = (("até 30/11", "2026-11-30"), ("01 a 15/12", "2026-12-15"), ("16 a 21/12", "2026-12-21"), ("22 a 27/12", "9999"))
periodo = lambda d: next(n for n, ate in PERIODOS if d.strftime("%Y-%m-%d") <= ate)
h = lambda a, b: (b - a).total_seconds() / 3600
def pct(x, p):
    x = sorted(x); k = (len(x) - 1) * p; i = int(k); return x[i] + (x[min(i + 1, len(x) - 1)] - x[i]) * (k - i)
def fecha(d): return d.replace(hour=23, minute=51, second=0, microsecond=0)

def sem_repeticao(s):
    """O mesmo ping aparece no histórico e nos eventos com milissegundos de diferença: conta uma vez."""
    o = []
    for x, c in s:
        if not (o and o[-1][1] == c and (x - o[-1][0]).total_seconds() < 60): o.append((x, c))
    return o

def publicacoes(ev, execs):
    """Uma linha por publicação confirmada. ``ev`` vem de ia.ler, que já inclui a própria publicação como evidência."""
    o = []
    for m in MODS:
        ok = [e for e in execs if ((e.get("modulos") or {}).get(m) or {}).get("publicacao") == "ok" and t(e.get("fim"))]
        fins = {t(e["fim"]) for e in ok}; s = sem_repeticao([(x, c) for x, c in ev[m] if x not in fins]); ts = [x for x, _ in s]
        for i, e in enumerate(ok):
            p = t(e["fim"]); prox = t(ok[i + 1]["fim"]) if i + 1 < len(ok) else None
            j = s[bisect_right(ts, p):]; j = [x for x in j if prox is None or x[0] < prox]
            r = {"modulo": m, "id": e["id"][:7], "publicada": p, "tipo": e["tipo"], "login_novo": bool(e.get("credenciais_enviadas")),
                 "outro_junto": all(((e.get("modulos") or {}).get(x) or {}).get("publicacao") == "ok" for x in MODS), "periodo": periodo(p)}
            k = next((n for n, x in enumerate(j) if x[1] in EXPIRADA), None)
            vivos = j[:k] if k is not None else j; bons = [x for x, c in vivos if c in BOA]
            r["primeira_ok"] = bons[0] if bons else None; r["ultima_ok"] = bons[-1] if bons else None
            r["expirada"] = j[k][0] if k is not None else None
            r["pings_ok"] = len(bons); d = [(b - a).total_seconds() / 60 for a, b in zip(bons, bons[1:]) if a.date() == b.date()]
            r["int_med"], r["int_max"] = (st.median(d), max(d)) if d else (None, None); r["intervalos"] = d
            r["externas"] = sum(c not in BOA | EXPIRADA for _, c in vivos)
            ult = r["ultima_ok"]; x = r["expirada"]
            if not bons: r["fim"] = "sem_confirmacao"
            elif x is None: r["fim"] = "substituida_viva" if prox else "fim_dos_dados"
            elif x.date() != ult.date(): r["fim"] = "expirou_na_noite"
            else: r["fim"] = "queda_no_expediente"
            r["queda"] = ult + (x - ult) / 2 if r["fim"] == "queda_no_expediente" else None
            r["duracao_h"] = h(p, r["queda"] or ult) if bons else 0.0
            depois = j[k + 1:] if k is not None else []
            # Boa de novo antes do fim da próxima publicação: a própria publicação (a sonda viu antes de a execução terminar),
            # uma semeadura manual (os dois módulos voltam juntos; o histórico não registra) ou a mesma sessão que voltou.
            volta = next((y for y, c in depois if c in BOA), None); por = None
            if volta and prox and (prox - volta) <= timedelta(minutes=6): volta = None
            if volta:
                outro = next(x for x in MODS if x != m); so = [c for y, c in ev[outro] if y < volta - timedelta(minutes=1) and c in BOA | EXPIRADA][-1:]
                juntos = so == ["sessao_expirada"] and any(c in BOA and abs((y - volta).total_seconds()) < 60 for y, c in ev[outro])
                por = "semeadura" if juntos else "mesma sessão"
            r["mesma_sessao"] = volta if por == "mesma sessão" else None
            r["proxima_pub"] = prox; rec = volta or prox
            r["recuperou_min"] = (rec - x).total_seconds() / 60 if x and rec else None
            r["recuperada_por"] = None if not x or not rec else por if volta else "pessoa" if ok[i + 1]["tipo"] == "manual" else "automática"
            o.append(r)
    return o

def contexto(R, execs):
    """Execuções perto da queda e situação do outro módulo."""
    ini = [(t(e.get("inicio") or e["criada_em"]), t(e.get("fim")) or t(e["criada_em"]), e) for e in execs if e["estado"] != "cancelada"]
    login = sorted(b for a, b, e in ini if e.get("credenciais_enviadas"))
    for r in R:
        p = r["publicada"]; q = r["queda"]; r["exec_durante"] = r["exec_60min"] = r["queda_outro"] = None
        ant = [x for x in login if x <= p]; r["login_em"] = ant[-1] if ant else None
        r["logins_na_vida"] = sum(p < x <= (q or r["ultima_ok"] or p) for x in login)
        if not q: continue
        # Execução em curso entre a última sonda boa e a expirada, fora a que publicou esta sessão.
        r["exec_durante"] = any(a <= r["expirada"] and b >= r["ultima_ok"] and b > p for a, b, e in ini)
        r["exec_60min"] = any(b > p and b <= q and h(b, q) <= 1 for a, b, e in ini)
        r["queda_outro"] = next((x["queda"] for x in R if x["modulo"] != r["modulo"] and x["queda"] and abs(h(x["queda"], q)) <= 0.25), None)
    return R

def km(pares):
    """Kaplan-Meier: [(duração, caiu?)] -> [(t, S)]. Sessões sem fim observado entram como censuradas."""
    S, o = 1.0, []
    for x in sorted({d for d, c in pares if c}):
        n = sum(d >= x for d, _ in pares); S *= 1 - sum(d == x and c for d, c in pares) / n; o.append((x, S))
    return o
def km_quantil(c, p): return next((x for x, S in c if S <= 1 - p), None)
def km_em(c, x): return next((S for y, S in reversed(c) if y <= x), 1.0)
def poisson_ic(n, e):
    """IC 95 % da taxa (aproximação de Byar)."""
    if not e: return (0, 0)
    a = n * (1 - 1 / (9 * n) - 1.96 / (3 * math.sqrt(n))) ** 3 if n else 0; k = n + 1
    return a / e, k * (1 - 1 / (9 * k) + 1.96 / (3 * math.sqrt(k))) ** 3 / e

def exposicao(R, chave):
    """Horas vivas e quedas por faixa; ``chave(r, instante)`` -> faixa. Passos de 3 min, só entre publicação e fim."""
    E, Q = defaultdict(float), Counter(); passo = timedelta(minutes=3)
    for r in R:
        if not r["ultima_ok"]: continue
        x, f = r["publicada"], r["queda"] or r["ultima_ok"]
        while x < f:
            if not (x.hour * 60 + x.minute > 23 * 60 + 51 or x.hour * 60 + x.minute < 450): E[chave(r, x)] += 0.05
            x += passo
        if r["queda"]: Q[chave(r, r["queda"])] += 1
    return {k: (E[k], Q[k]) for k in sorted(E, key=str)}

def tabela_taxa(R, chave):
    o = ["| Faixa | Horas vivas | Quedas | Quedas/h | IC 95 % |", "|---|---|---|---|---|"]
    for k, (e, q) in exposicao(R, chave).items():
        a, b = poisson_ic(q, e); o.append(f"| {k} | {e:.1f} | {q} | {q / e:.3f} | {a:.3f} a {b:.3f} |".replace(".", ","))
    return o

def indisponibilidade(ev, execs, ini, fim, teto_h=2.2):
    """Trechos fora do ar na agenda (seg a sáb, 07:30 a 23:51). ``teto_h``: sem sonda por mais que isso, o estado é desconhecido.

    causa: abertura (já expirada às 07:30), queda (expirou no expediente) ou externa (5xx, rede, timeout).
    auto: a primeira execução automática que cobre o módulo e começa até 15 min depois; ``auto_ok`` se ela publicou.
    """
    o, total, cego = [], Counter(), Counter()
    for m in MODS:
        s = sem_repeticao(ev[m]); ts = [x for x, _ in s]; dia = ini
        while dia <= fim:
            a, b = dia.replace(hour=7, minute=30, second=0, microsecond=0), fecha(dia); dia += timedelta(days=1)
            if a.weekday() == 6: continue
            total[m] += (b - a).total_seconds() / 60; j = s[bisect_right(ts, a - timedelta(seconds=90)):bisect_right(ts, b)]
            if not j: cego[m] += (b - a).total_seconds() / 60; continue
            aberto, ant = None, a
            for k, (x, c) in enumerate(j):
                bom = c in BOA
                if (x - ant).total_seconds() > teto_h * 3600: cego[m] += (x - ant).total_seconds() / 60; aberto = None
                if not bom and aberto is None:
                    meio = ant + (x - ant) / 2 if k else a
                    aberto = {"modulo": m, "ini": meio, "visto": x, "causa": "externa" if c not in EXPIRADA else "queda" if any(q in BOA for _, q in j[:k]) else "abertura"}
                elif not bom and c in EXPIRADA and aberto["causa"] == "externa": aberto["causa"] = "queda"
                elif bom and aberto: aberto["fim"] = x; o.append(aberto); aberto = None
                ant = x
            if aberto: aberto["fim"] = b if (b - ant).total_seconds() < teto_h * 3600 else ant; o.append(aberto)
            if (b - ant).total_seconds() > teto_h * 3600: cego[m] += (b - ant).total_seconds() / 60
    for d in o:
        d["min"] = (d["fim"] - d["ini"]).total_seconds() / 60
        e = next((e for e in execs if e["tipo"] == "automatica" and e["estado"] != "cancelada" and d["modulo"] in (e.get("modulos_solicitados") or MODS)
                  and timedelta(minutes=-1) <= t(e["criada_em"]) - d["visto"] <= timedelta(minutes=15)), None)
        d["auto"] = bool(e); d["auto_ok"] = bool(e) and ((e.get("modulos") or {}).get(d["modulo"]) or {}).get("publicacao") == "ok"
    return o, total, cego

def cenarios(q, boa=4.2, espera=6.5):
    """Minutos fora do ar depois das quedas do expediente, por estratégia. ``boa``: mediana medida da recuperação automática."""
    atraso = lambda d: (d["visto"] - d["ini"]).total_seconds() / 60  # até a sonda ver a queda: nenhuma estratégia muda
    real = sum(d["min"] for d in q); o = {"atual": real}
    for p in (.6, .8, .95): o[f"primeira recuperação certa em {p:.0%}"] = sum(p * min(d["min"], atraso(d) + boa) + (1 - p) * d["min"] for d in q)
    # Segunda sonda antes de renovar: atrasa toda queda recuperada pela execução automática; as que voltam sozinhas não mudam.
    o["esperar a segunda sonda"] = sum(d["min"] + (espera if d["auto_ok"] else 0) for d in q)
    o["pings 2x mais frequentes (só detecção)"] = sum(d["min"] - min(atraso(d), d["min"]) / 2 for d in q)
    return o

f1 = lambda x: "–" if x is None else f"{x:.1f}".replace(".", ",")
hm = lambda x: x.strftime("%d/%m %H:%M") if x else "–"
def relatorio(R):
    o = ["# Ciclo de vida das sessões", "", "Horário de Brasília. Gerado por `ops/ciclo_vida_sessoes.py`.", ""]
    for m in MODS:
        X = [r for r in R if r["modulo"] == m]; o += [f"## {ia.NOME[m]}: {len(X)} publicações", ""]
        o += ["Fim: " + "; ".join(f"{k}: {n}" for k, n in Counter(r["fim"] for r in X).most_common()), "",
              "| Período | n | Quedas | KM p25 | KM mediana | KM p75 | Vivas às 4 h | às 8 h | às 12 h |", "|---|---|---|---|---|---|---|---|---|"]
        for nome in ["tudo"] + [p for p, _ in PERIODOS]:
            Y = [r for r in X if nome in ("tudo", r["periodo"]) and r["ultima_ok"]]
            if not Y: continue
            c = km([(r["duracao_h"], bool(r["queda"])) for r in Y])
            q = [km_quantil(c, p) for p in (.25, .5, .75)]
            o.append(f"| {nome} | {len(Y)} | {sum(bool(r['queda']) for r in Y)} | " + " | ".join(f1(v) + " h" if v is not None else "não atingida" for v in q) + " | " + " | ".join(f"{100 * km_em(c, z):.0f} %" for z in (4, 8, 12)) + " |")
        q = [r["duracao_h"] for r in X if r["queda"]]
        if q: o += ["", f"Só as {len(q)} que caíram no expediente: p10 {f1(pct(q, .1))} h, p25 {f1(pct(q, .25))}, mediana {f1(pct(q, .5))}, p75 {f1(pct(q, .75))}, p90 {f1(pct(q, .9))}, máx. {f1(max(q))}."]
        o += ["", "| # | Publicada | Tipo | Login | 1ª ok | Última ok | Expirada | Fim | Duração h | Pings | Intervalo med/máx min | Externas | Recuperação min | Por |", "|" + "---|" * 14]
        for i, r in enumerate(X, 1):
            o.append(f"| {i} | {hm(r['publicada'])} | {'manual' if r['tipo'] == 'manual' else 'auto'} | {'novo' if r['login_novo'] else 'reuso'} | {hm(r['primeira_ok'])} | {hm(r['ultima_ok'])} | {hm(r['expirada'])} | {r['fim']} | {f1(r['duracao_h'])} | {r['pings_ok']} | {f1(r['int_med'])}/{f1(r['int_max'])} | {r['externas']} | {f1(r['recuperou_min'])} | {r['recuperada_por'] or '–'} |")
        o.append("")
        for nome, ch in (("Período", lambda r, x: r["periodo"]), ("Idade desde a publicação", lambda r, x: next(n for l, n in ((1, "0 a 1 h"), (2, "1 a 2 h"), (4, "2 a 4 h"), (8, "4 a 8 h"), (99, "8 h ou mais")) if h(r["publicada"], x) < l)),
                         ("Horário do dia", lambda r, x: f"{x.hour // 3 * 3:02d} a {x.hour // 3 * 3 + 3:02d} h"), ("Login na publicação", lambda r, x: "novo" if r["login_novo"] else "reuso")):
            o += [f"**{ia.NOME[m]}, quedas por hora viva: {nome}**", "", *tabela_taxa(X, ch), ""]
    return "\n".join(o)

def carregar(pastas, ate=None):
    ev, execs, _ = ia.ler(pastas); return contexto(publicacoes(ev, execs), execs), ev, execs
def main():
    a = argparse.ArgumentParser(); a.add_argument("pastas", nargs="+"); a.add_argument("--csv"); o = a.parse_args(); R, _, _ = carregar(o.pastas)
    if o.csv:
        with open(o.csv, "w", newline="", encoding="utf-8") as f:
            c = [k for k in R[0] if k != "intervalos"]; w = csv.DictWriter(f, c, extrasaction="ignore"); w.writeheader(); w.writerows(R)
    sys.stdout.reconfigure(encoding="utf-8"); print(relatorio(R))
if __name__ == "__main__": main()
